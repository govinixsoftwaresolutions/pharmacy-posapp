from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app


@pytest.fixture
def client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    test_session = sessionmaker(bind=engine, expire_on_commit=False)

    def override_get_db():
        with test_session() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    engine.dispose()


def create_purchase_order(client: TestClient) -> tuple[dict, int]:
    category = client.post("/api/v1/categories", json={"name": "Antibiotics"})
    assert category.status_code == 201
    unit = client.post("/api/v1/units", json={"name": "tablet"})
    assert unit.status_code == 201
    product = client.post(
        "/api/v1/products",
        json={
            "category_id": category.json()["id"],
            "unit_id": unit.json()["id"],
            "sku": "AMOX-500",
            "name": "Amoxicillin",
        },
    )
    assert product.status_code == 201
    supplier = client.post("/api/v1/suppliers", json={"name": "Test supplier"})
    assert supplier.status_code == 201

    order = client.post(
        "/api/v1/purchase-orders",
        json={
            "supplier_id": supplier.json()["id"],
            "items": [
                {
                    "product_id": product.json()["id"],
                    "batch_number": "AMX-2026-01",
                    "expiry_date": (date.today() + timedelta(days=365)).isoformat(),
                    "quantity": "10",
                    "unit_cost": "2.50",
                    "selling_price": "4.00",
                }
            ],
        },
    )
    assert order.status_code == 201, order.text
    return order.json(), product.json()["id"]


def test_purchase_order_receive_creates_batch_and_stock(client):
    order, _ = create_purchase_order(client)
    assert order["status"] == "draft"
    assert order["subtotal"] == "25.00"

    received = client.post(f"/api/v1/purchase-orders/{order['id']}/receive")
    assert received.status_code == 200, received.text
    assert received.json()["status"] == "received"
    assert received.json()["items"][0]["batch_id"] is not None
    assert (
        client.post(f"/api/v1/purchase-orders/{order['id']}/receive").status_code
        == 409
    )


def test_received_purchase_cancellation_reverses_stock_once(client):
    order, _ = create_purchase_order(client)
    received = client.post(f"/api/v1/purchase-orders/{order['id']}/receive")
    assert received.status_code == 200
    batch_id = received.json()["items"][0]["batch_id"]

    cancelled = client.post(f"/api/v1/purchase-orders/{order['id']}/cancel")
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "cancelled"
    assert client.post(f"/api/v1/purchase-orders/{order['id']}/cancel").status_code == 409
    assert client.post(f"/api/v1/purchase-orders/{order['id']}/receive").status_code == 409

    batch = client.get(f"/api/v1/batches/{batch_id}")
    assert batch.json()["quantity_received"] == "0.000"
    assert batch.json()["quantity_on_hand"] == "0.000"


def test_received_purchase_cancellation_rejects_already_sold_stock(client):
    order, _ = create_purchase_order(client)
    received = client.post(f"/api/v1/purchase-orders/{order['id']}/receive")
    batch_id = received.json()["items"][0]["batch_id"]
    sale = client.post(
        "/api/v1/sales",
        json={"items": [{"batch_id": batch_id, "quantity": "3"}]},
    )
    assert sale.status_code == 201, sale.text

    cancelled = client.post(f"/api/v1/purchase-orders/{order['id']}/cancel")
    assert cancelled.status_code == 409
    assert client.get(f"/api/v1/purchase-orders/{order['id']}").json()["status"] == "received"
    assert client.get(f"/api/v1/batches/{batch_id}").json()["quantity_on_hand"] == "7.000"


def test_purchase_order_links_masters_calculates_tax_and_receives_free_stock(client):
    category = client.post("/api/v1/categories", json={"name": "Taxed purchase category"})
    unit = client.post("/api/v1/units", json={"name": "pack"})
    rate = client.post("/api/v1/gst-rates", json={"rate": "12"})
    assert category.status_code == unit.status_code == rate.status_code == 201
    hsn = client.post(
        "/api/v1/hsn",
        json={
            "code": "300490",
            "description": "Taxed purchase medicine",
            "gst_rate_id": rate.json()["id"],
            "cgst_percentage": "6",
            "sgst_percentage": "6",
            "igst_percentage": "12",
        },
    )
    assert hsn.status_code == 201, hsn.text
    product = client.post(
        "/api/v1/products",
        json={
            "category_id": category.json()["id"],
            "unit_id": unit.json()["id"],
            "hsn_code_id": hsn.json()["id"],
            "sku": "TAX-PURCHASE-1",
            "name": "Taxed purchase product",
            "mrp": "150",
            "purchase_price": "100",
            "selling_price": "120",
        },
    )
    supplier = client.post("/api/v1/suppliers", json={"name": "Taxed supplier"})
    assert product.status_code == supplier.status_code == 201

    order = client.post(
        "/api/v1/purchase-orders",
        json={
            "supplier_id": supplier.json()["id"],
            "items": [
                {
                    "product_id": product.json()["id"],
                    "batch_number": "TAX-BATCH-1",
                    "expiry_date": (date.today() + timedelta(days=365)).isoformat(),
                    "quantity": "2",
                    "free_quantity": "1",
                    "unit_cost": "100",
                    "mrp": "150",
                    "selling_price": "120",
                    "discount_amount": "10",
                    "gst_rate_id": rate.json()["id"],
                }
            ],
        },
    )
    assert order.status_code == 201, order.text
    assert order.json()["subtotal"] == "190.00"
    assert order.json()["discount_amount"] == "10.00"
    assert order.json()["tax_amount"] == "22.80"
    assert order.json()["total_amount"] == "212.80"
    item = order.json()["items"][0]
    assert item["product_id"] == product.json()["id"]
    assert item["gst_rate_id"] == rate.json()["id"]
    assert Decimal(item["free_quantity"]) == Decimal("1")
    assert item["cgst_amount"] == item["sgst_amount"] == "11.40"

    received = client.post(f"/api/v1/purchase-orders/{order.json()['id']}/receive")
    assert received.status_code == 200, received.text
    batch = client.get(f"/api/v1/batches/{received.json()['items'][0]['batch_id']}")
    assert batch.status_code == 200
    assert batch.json()["quantity_received"] == "3.000"
    assert batch.json()["quantity_on_hand"] == "3.000"
    assert batch.json()["mrp"] == "150.00"


@pytest.mark.parametrize("inactive_master", ["supplier", "product"])
def test_purchase_order_rejects_inactive_supplier_or_product(client, inactive_master):
    order, product_id = create_purchase_order(client)
    if inactive_master == "supplier":
        record_id = order["supplier_id"]
        endpoint = "suppliers"
    else:
        record_id = product_id
        endpoint = "products"
    deactivated = client.patch(
        f"/api/v1/{endpoint}/{record_id}", json={"is_active": False}
    )
    assert deactivated.status_code == 200, deactivated.text

    response = client.post(
        "/api/v1/purchase-orders",
        json={
            "supplier_id": order["supplier_id"],
            "items": [
                {
                    "product_id": product_id,
                    "batch_number": f"INACTIVE-{inactive_master}",
                    "expiry_date": (date.today() + timedelta(days=365)).isoformat(),
                    "quantity": "1",
                    "unit_cost": "1",
                    "selling_price": "2",
                }
            ],
        },
    )
    assert response.status_code == 422
    assert "inactive" in response.json()["detail"].lower()


def test_purchase_order_requires_product_unit_master_link(client):
    category = client.post("/api/v1/categories", json={"name": "Unlinked unit category"})
    product = client.post(
        "/api/v1/products",
        json={
            "category_id": category.json()["id"],
            "sku": "UNIT-LINK-MISSING",
            "name": "Unlinked unit product",
        },
    )
    supplier = client.post("/api/v1/suppliers", json={"name": "Unit link supplier"})
    assert category.status_code == product.status_code == supplier.status_code == 201
    response = client.post(
        "/api/v1/purchase-orders",
        json={
            "supplier_id": supplier.json()["id"],
            "items": [
                {
                    "product_id": product.json()["id"],
                    "batch_number": "UNIT-LINK-BATCH",
                    "expiry_date": (date.today() + timedelta(days=365)).isoformat(),
                    "quantity": "1",
                    "unit_cost": "1",
                    "selling_price": "2",
                }
            ],
        },
    )
    assert response.status_code == 422
    assert "Unit Master link" in response.json()["detail"]


def test_sale_deducts_stock_and_return_respects_quantity_and_restock(client):
    order, product_id = create_purchase_order(client)
    received = client.post(f"/api/v1/purchase-orders/{order['id']}/receive")
    assert received.status_code == 200
    batch_id = received.json()["items"][0]["batch_id"]

    sale = client.post(
        "/api/v1/sales",
        json={"items": [{"batch_id": batch_id, "quantity": "3"}]},
    )
    assert sale.status_code == 201, sale.text
    assert sale.json()["items"][0]["product_id"] == product_id
    assert sale.json()["total_amount"] == "12.00"

    batch = client.get(f"/api/v1/batches/{batch_id}")
    assert Decimal(batch.json()["quantity_on_hand"]) == Decimal("7.000")

    sale_item_id = sale.json()["items"][0]["id"]
    returned = client.post(
        "/api/v1/sales-returns",
        json={
            "sale_id": sale.json()["id"],
            "items": [{"sale_item_id": sale_item_id, "quantity": "1"}],
        },
    )
    assert returned.status_code == 201, returned.text
    assert returned.json()["total_amount"] == "4.00"
    assert returned.json()["restock"] is False
    sale_history = client.get(f"/api/v1/sales/{sale.json()['id']}").json()
    assert sale_history["items"][0]["returned_quantity"] == "1.000"

    over_return = client.post(
        "/api/v1/sales-returns",
        json={
            "sale_id": sale.json()["id"],
            "items": [{"sale_item_id": sale_item_id, "quantity": "3"}],
        },
    )
    assert over_return.status_code == 409

    restocked = client.post(
        "/api/v1/sales-returns",
        json={
            "sale_id": sale.json()["id"],
            "restock": True,
            "items": [{"sale_item_id": sale_item_id, "quantity": "2"}],
        },
    )
    assert restocked.status_code == 201, restocked.text
    batch = client.get(f"/api/v1/batches/{batch_id}")
    assert Decimal(batch.json()["quantity_on_hand"]) == Decimal("9.000")


def test_sale_prescription_customer_history_and_cancellation(client):
    order, product_id = create_purchase_order(client)
    batch_id = client.post(f"/api/v1/purchase-orders/{order['id']}/receive").json()[
        "items"
    ][0]["batch_id"]
    customer = client.post(
        "/api/v1/customers",
        json={"name": "History customer", "phone": "9000000000"},
    )
    assert customer.status_code == 201

    response = client.post(
        "/api/v1/sales",
        json={
            "customer_id": customer.json()["id"],
            "patient_name": "Patient Example",
            "doctor_name": "Dr. Example",
            "prescription_number": "RX-204",
            "items": [{"batch_id": batch_id, "quantity": "2"}],
        },
    )
    assert response.status_code == 201, response.text
    sale = response.json()
    assert sale["doctor_name"] == "Dr. Example"
    assert sale["prescription_number"] == "RX-204"
    assert sale["patient_name"] == "Patient Example"
    history = client.get(f"/api/v1/customers/{customer.json()['id']}/sales")
    assert history.status_code == 200
    assert [item["id"] for item in history.json()] == [sale["id"]]

    cancelled = client.post(
        f"/api/v1/billing/sales/{sale['id']}/cancel",
        json={"reason": "Entered against the wrong customer"},
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "voided"
    assert "Cancellation reason: Entered against the wrong customer" in cancelled.json()["notes"]
    batch = client.get(f"/api/v1/batches/{batch_id}")
    assert Decimal(batch.json()["quantity_on_hand"]) == Decimal("10.000")
    repeated = client.post(
        f"/api/v1/billing/sales/{sale['id']}/cancel",
        json={"reason": "Repeated cancellation"},
    )
    assert repeated.status_code == 409


def test_sale_accepts_cash_overpayment_and_returns_change_due(client):
    order, _ = create_purchase_order(client)
    received = client.post(f"/api/v1/purchase-orders/{order['id']}/receive")
    batch_id = received.json()["items"][0]["batch_id"]

    response = client.post(
        "/api/v1/sales",
        json={
            "amount_paid": "300.00",
            "items": [{"batch_id": batch_id, "quantity": "1", "unit_price": "2.00"}],
        },
    )
    assert response.status_code == 201, response.text
    assert response.json()["total_amount"] == "2.00"
    assert response.json()["amount_paid"] == "300.00"
    assert response.json()["change_due"] == "298.00"
    batch = client.get(f"/api/v1/batches/{batch_id}")
    assert Decimal(batch.json()["quantity_on_hand"]) == Decimal("9.000")


@pytest.mark.parametrize(
    ("mode", "paid", "expected_status", "recorded_method"),
    [
        ("CASH", "4.00", "PAID", "cash"),
        ("UPI", "4.00", "PAID", "upi"),
        ("CARD", "4.00", "PAID", "card"),
        ("BANK_TRANSFER", "4.00", "PAID", "bank_transfer"),
        ("CREDIT", "0.00", "UNPAID", None),
    ],
)
def test_sale_payment_modes_persist_in_history_and_invoice(
    client, mode, paid, expected_status, recorded_method
):
    order, _ = create_purchase_order(client)
    batch_id = client.post(f"/api/v1/purchase-orders/{order['id']}/receive").json()[
        "items"
    ][0]["batch_id"]
    customer_id = None
    if mode == "CREDIT":
        customer_id = client.post(
            "/api/v1/customers", json={"name": "Credit account"}
        ).json()["id"]
    response = client.post(
        "/api/v1/sales",
        json={
            "sale_number": f"PAY-{mode}",
            "customer_id": customer_id,
            "items": [{"batch_id": batch_id, "quantity": "1"}],
            "total_amount": "4.00",
            "paid_amount": paid,
            "payment_mode": mode,
            "payment_reference_number": "REF-123",
        },
    )
    assert response.status_code == 201, response.text
    sale = response.json()
    assert sale["payment_mode"] == mode
    assert sale["total_amount"] == "4.00"
    assert sale["paid_amount"] == paid
    assert sale["payment_status"] == expected_status
    assert sale["sale_id"] == sale["id"]
    if recorded_method is None:
        assert sale["payments"] == []
        assert sale["balance_amount"] == "4.00"
    else:
        assert len(sale["payments"]) == 1
        assert sale["payments"][0]["payment_method"] == recorded_method
        assert sale["payments"][0]["payment_mode"] == mode
        assert sale["payments"][0]["payment_date"]
        assert sale["payments"][0]["amount"] == paid
        assert sale["payments"][0]["reference_number"] == "REF-123"

    history = client.get("/api/v1/sales").json()
    assert next(item for item in history if item["id"] == sale["id"])[
        "payment_mode"
    ] == mode
    invoice = client.get(f"/api/v1/sales/{sale['id']}").json()
    assert invoice["payment_mode"] == mode
    assert invoice["payment_status"] == expected_status


def test_sale_partial_payment_and_payment_mode_validation(client):
    order, _ = create_purchase_order(client)
    batch_id = client.post(f"/api/v1/purchase-orders/{order['id']}/receive").json()[
        "items"
    ][0]["batch_id"]
    partial = client.post(
        "/api/v1/sales",
        json={
            "items": [{"batch_id": batch_id, "quantity": "1"}],
            "paid_amount": "2.00",
            "payment_mode": "UPI",
        },
    )
    assert partial.status_code == 201, partial.text
    assert partial.json()["balance_amount"] == "2.00"
    assert partial.json()["payment_status"] == "PARTIAL"
    assert len(partial.json()["payments"]) == 1
    assert partial.json()["payments"][0]["amount"] == "2.00"

    invalid_mode = client.post(
        "/api/v1/sales",
        json={
            "items": [{"batch_id": batch_id, "quantity": "1"}],
            "payment_mode": "CHEQUE",
        },
    )
    assert invalid_mode.status_code == 422
    assert invalid_mode.json()["detail"][0]["loc"][-1] == "payment_mode"

    credit_with_paid_amount = client.post(
        "/api/v1/sales",
        json={
            "items": [{"batch_id": batch_id, "quantity": "1"}],
            "payment_mode": "CREDIT",
            "paid_amount": "1.00",
        },
    )
    assert credit_with_paid_amount.status_code == 422

    credit_without_customer = client.post(
        "/api/v1/sales",
        json={
            "items": [{"batch_id": batch_id, "quantity": "1"}],
            "payment_mode": "CREDIT",
        },
    )
    assert credit_without_customer.status_code == 422


def test_sale_payment_retry_with_same_sale_number_does_not_duplicate_payment(client):
    order, _ = create_purchase_order(client)
    batch_id = client.post(f"/api/v1/purchase-orders/{order['id']}/receive").json()[
        "items"
    ][0]["batch_id"]
    request = {
        "sale_number": "IDEMPOTENT-SALE-1",
        "items": [{"batch_id": batch_id, "quantity": "1"}],
        "paid_amount": "4.00",
        "payment_mode": "UPI",
    }
    created = client.post("/api/v1/sales", json=request)
    assert created.status_code == 201, created.text
    retry = client.post("/api/v1/sales", json=request)
    assert retry.status_code == 409
    assert client.get(f"/api/v1/sales/{created.json()['id']}").json()["payments"][
        0
    ]["amount"] == "4.00"


def test_sales_purchase_orders_and_returns_are_in_swagger(client):
    schema = client.get("/api/v1/openapi.json").json()
    for path in (
        "/api/v1/sales",
        "/api/v1/sales/{sale_id}",
        "/api/v1/sales-returns",
        "/api/v1/purchase-orders",
        "/api/v1/purchase-orders/{purchase_id}/receive",
    ):
        assert path in schema["paths"]
