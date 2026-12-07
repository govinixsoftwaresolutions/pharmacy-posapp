from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.core.security import create_access_token
from app.main import app
from app.models import LoyaltyTransaction
from app.models.accounts import Permission, Role, RolePermission, User


@pytest.fixture
def client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    test_session = sessionmaker(bind=engine, expire_on_commit=False)
    with test_session() as db:
        role = Role(name="loyalty-test-role")
        db.add(role)
        db.flush()
        permissions = [
            Permission(code="loyalty.view", description="View loyalty data."),
            Permission(code="loyalty.manage", description="Manage loyalty data."),
            Permission(
                code="inventory.access.manage",
                description="Manage warehouse access.",
            ),
        ]
        db.add_all(permissions)
        db.flush()
        db.add_all(
            RolePermission(role_id=role.id, permission_id=permission.id)
            for permission in permissions
        )
        user = User(
            role_id=role.id,
            username="loyalty-test-user",
            email="loyalty-test-user@example.invalid",
            full_name="Loyalty Test User",
            password_hash="unused",
        )
        db.add(user)
        read_role = Role(name="loyalty-read-test-role")
        db.add(read_role)
        db.flush()
        read_user = User(
            role_id=read_role.id,
            username="loyalty-read-test-user",
            email="loyalty-read-test-user@example.invalid",
            full_name="Loyalty Read Test User",
            password_hash="unused",
        )
        db.add(read_user)
        db.flush()
        db.add(RolePermission(role_id=read_role.id, permission_id=permissions[0].id))
        db.commit()
        user_id = user.id
        read_user_id = read_user.id

    def override_get_db():
        with test_session() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        test_client.headers["Authorization"] = f"Bearer {create_access_token(user_id)}"
        test_client.auth_user_id = user_id
        test_client.loyalty_read_token = create_access_token(read_user_id)
        yield test_client
    app.dependency_overrides.clear()
    engine.dispose()


def create_product(
    client: TestClient,
    suffix: str = "A",
    *,
    mrp: str = "10",
    selling_price: str = "4",
) -> dict:
    category = client.post("/api/v1/categories", json={"name": f"Medicines {suffix}"})
    assert category.status_code == 201, category.text
    unit = client.post("/api/v1/units", json={"name": f"unit-{suffix[:20]}"})
    assert unit.status_code == 201, unit.text
    rate = client.post("/api/v1/gst-rates", json={"rate": "5"})
    assert rate.status_code == 201, rate.text
    hsn = client.post(
        "/api/v1/hsn",
        json={
            "code": "3004",
            "description": "Medicaments",
            "gst_rate_id": rate.json()["id"],
            "cgst_percentage": "2.5",
            "sgst_percentage": "2.5",
            "igst_percentage": "5",
        },
    )
    assert hsn.status_code == 201, hsn.text
    product = client.post(
        "/api/v1/products",
        json={
            "category_id": category.json()["id"],
            "unit_id": unit.json()["id"],
            "sku": f"MED-{suffix}",
            "name": f"Medicine {suffix}",
            "manufacturer": "Example Labs",
            "hsn_code_id": hsn.json()["id"],
            "mrp": mrp,
            "selling_price": selling_price,
        },
    )
    assert product.status_code == 201, product.text
    return product.json()


def create_batch(
    client: TestClient,
    product_id: int,
    batch_number: str,
    quantity: str,
    expiry_date: date | None = None,
    *,
    selling_price: str = "4",
) -> dict:
    response = client.post(
        "/api/v1/batches",
        json={
            "product_id": product_id,
            "batch_number": batch_number,
            "expiry_date": (expiry_date or date.today() + timedelta(days=180)).isoformat(),
            "quantity_received": quantity,
            "quantity_on_hand": quantity,
            "purchase_price": "1",
            "selling_price": selling_price,
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def test_fefo_allocation_split_payments_and_idempotent_retry(client):
    product = create_product(client)
    first = create_batch(
        client,
        product["id"],
        "FEFO-FIRST",
        "100",
        date.today() + timedelta(days=60),
    )
    second = create_batch(
        client,
        product["id"],
        "FEFO-SECOND",
        "50",
        date.today() + timedelta(days=150),
    )
    request = {
        "items": [{"product_id": product["id"], "quantity": "120"}],
        "payments": [
            {"payment_method": "CASH", "amount": "300"},
            {"payment_method": "UPI", "amount": "300"},
        ],
    }

    calculated = client.post("/api/v1/billing/calculate", json=request)
    assert calculated.status_code == 200, calculated.text
    calculation = calculated.json()
    assert [item["batch_id"] for item in calculation["items"]] == [
        first["id"],
        second["id"],
    ]
    assert [item["quantity"] for item in calculation["items"]] == [
        "100.000",
        "20.000",
    ]
    assert calculation["items"][0]["gst_percentage"] == "5.00"
    assert calculation["cgst_amount"] == "12.00"
    assert calculation["sgst_amount"] == "12.00"
    assert calculation["grand_total"] == "504.00"
    assert calculation["amount_received"] == "0.00"
    assert client.get(f"/api/v1/batches/{first['id']}").json()["quantity_on_hand"] == "100.000"

    headers = {"Idempotency-Key": "checkout-fefo-001"}
    created = client.post("/api/v1/billing/sales", json=request, headers=headers)
    assert created.status_code == 201, created.text
    sale = created.json()
    assert sale["payments"] and {p["payment_method"] for p in sale["payments"]} == {
        "cash",
        "upi",
    }
    assert sale["amount_paid"] == "600.00"
    assert sale["change_due"] == "96.00"
    assert [item["batch_number"] for item in sale["items"]] == [
        "FEFO-FIRST",
        "FEFO-SECOND",
    ]
    assert client.get(f"/api/v1/batches/{first['id']}").json()["quantity_on_hand"] == "0.000"
    assert client.get(f"/api/v1/batches/{second['id']}").json()["quantity_on_hand"] == "30.000"

    retry = client.post("/api/v1/billing/sales", json=request, headers=headers)
    assert retry.status_code == 201, retry.text
    assert retry.json()["id"] == sale["id"]
    assert len(retry.json()["payments"]) == 2
    changed_request = {**request, "items": [{"product_id": product["id"], "quantity": "1"}]}
    conflict = client.post(
        "/api/v1/billing/sales", json=changed_request, headers=headers
    )
    assert conflict.status_code == 409


def test_cancel_after_partial_restocked_return_restores_only_unreturned_units(client):
    product = create_product(client, "B")
    batch = create_batch(client, product["id"], "RETURN-LOT", "10")
    sale_response = client.post(
        "/api/v1/billing/sales",
        json={
            "items": [{"batch_id": batch["id"], "quantity": "5"}],
            "amount_paid": "2",
        },
    )
    assert sale_response.status_code == 201, sale_response.text
    sale = sale_response.json()
    returned = client.post(
        "/api/v1/sales-returns",
        json={
            "sale_id": sale["id"],
            "restock": True,
            "items": [{"sale_item_id": sale["items"][0]["id"], "quantity": "2"}],
        },
    )
    assert returned.status_code == 201, returned.text
    assert client.get(f"/api/v1/batches/{batch['id']}").json()["quantity_on_hand"] == "7.000"

    cancelled = client.post(
        f"/api/v1/billing/sales/{sale['id']}/cancel",
        json={"reason": "Correction after partial return"},
    )
    assert cancelled.status_code == 200, cancelled.text
    assert cancelled.json()["status"] == "voided"
    assert cancelled.json()["cancellation_reason"] == "Correction after partial return"
    assert cancelled.json()["cancelled_at"]
    assert cancelled.json()["refund_status"] == "pending"
    assert cancelled.json()["balance_amount"] == "0.00"
    assert client.get(f"/api/v1/batches/{batch['id']}").json()["quantity_on_hand"] == "10.000"


def test_invoice_discount_customer_details_and_partial_payment_are_saved(client):
    product = create_product(client, "E")
    batch = create_batch(client, product["id"], "INVOICE-LOT", "5")
    customer = client.post(
        "/api/v1/customers",
        json={"name": "Invoice customer", "phone": "9000000000"},
    )
    assert customer.status_code == 201, customer.text

    response = client.post(
        "/api/v1/billing/sales",
        json={
            "customer_id": customer.json()["id"],
            "patient_name": "Patient Example",
            "doctor_name": "Dr. Example",
            "items": [
                {
                    "batch_id": batch["id"],
                    "quantity": "1",
                    "discount_percentage": "10",
                }
            ],
            "bill_discount_percentage": "10",
            "payment_mode": "UPI",
            "amount_paid": "1",
        },
    )
    assert response.status_code == 201, response.text
    sale = response.json()
    assert sale["bill_discount_amount"] == "0.36"
    assert sale["discount_amount"] == "0.76"
    assert sale["amount_paid"] == "1.00"
    assert sale["balance_amount"] == "2.00"
    assert sale["payment_status"] == "PARTIAL"
    assert sale["customer_name"] == "Invoice customer"
    assert sale["customer_mobile"] == "9000000000"
    assert sale["patient_name"] == "Patient Example"
    assert sale["doctor_name"] == "Dr. Example"
    assert sale["items"][0]["mrp"] == "10.00"
    assert sale["items"][0]["selling_price"] == "4.00"
    assert sale["items"][0]["gst_percentage"] == "5.00"
    retrieved = client.get(f"/api/v1/billing/sales/{sale['id']}")
    assert retrieved.status_code == 200
    assert retrieved.json()["invoice_number"] == sale["sale_number"]
    assert retrieved.json()["invoice_date"]
    assert retrieved.json()["items"][0]["selling_price"] == "4.00"


def test_invoice_response_keeps_mrp_and_selling_price_separate(client):
    product = create_product(client, "G", mrp="250", selling_price="150")
    batch = create_batch(
        client,
        product["id"],
        "PRICE-DISTINCTION",
        "20",
        selling_price="150",
    )
    request = {
        "items": [
            {
                "batch_id": batch["id"],
                "quantity": "10",
                "discount_percentage": "10",
            }
        ],
    }

    calculation_response = client.post("/api/v1/billing/calculate", json=request)
    assert calculation_response.status_code == 200, calculation_response.text
    calculation = calculation_response.json()
    calculated_item = calculation["items"][0]
    assert calculated_item["mrp"] == "250.00"
    assert calculated_item["selling_price"] == "150.00"
    assert calculated_item["gross_amount"] == "1500.00"
    assert calculated_item["discount_amount"] == "150.00"
    assert calculation["tax_amount"] == "67.50"
    assert calculation["grand_total"] == "1418.00"

    sale_response = client.post("/api/v1/billing/sales", json=request)
    assert sale_response.status_code == 201, sale_response.text
    sale_item = sale_response.json()["items"][0]
    assert sale_item["mrp"] == "250.00"
    assert sale_item["selling_price"] == "150.00"
    assert sale_response.json()["total_amount"] == calculation["grand_total"]


def test_duplicate_invoice_number_rolls_back_stock_and_payments(client):
    product = create_product(client, "F")
    batch = create_batch(client, product["id"], "ROLLBACK-LOT", "5")
    request = {
        "sale_number": "UNIQUE-INVOICE-1",
        "items": [{"batch_id": batch["id"], "quantity": "1"}],
        "amount_paid": "2",
    }
    created = client.post("/api/v1/billing/sales", json=request)
    assert created.status_code == 201, created.text
    assert client.get(f"/api/v1/batches/{batch['id']}").json()["quantity_on_hand"] == "4.000"

    duplicate = client.post(
        "/api/v1/billing/sales",
        json={**request, "items": [{"batch_id": batch["id"], "quantity": "2"}]},
    )
    assert duplicate.status_code == 409
    assert client.get(f"/api/v1/batches/{batch['id']}").json()["quantity_on_hand"] == "4.000"
    assert len(client.get(f"/api/v1/billing/sales/{created.json()['id']}").json()["payments"]) == 1


def test_batch_listing_is_fefo_and_does_not_expose_purchase_cost(client):
    product = create_product(client, "C")
    later = create_batch(
        client, product["id"], "LATER", "5", date.today() + timedelta(days=200)
    )
    earlier = create_batch(
        client, product["id"], "EARLIER", "2", date.today() + timedelta(days=30)
    )
    response = client.get(f"/api/v1/billing/products/{product['id']}/batches")
    assert response.status_code == 200
    batches = response.json()
    assert [batch["id"] for batch in batches] == [earlier["id"], later["id"]]
    assert batches[0]["stock_status"] == "near_expiry"
    assert batches[0]["manufacturer"] == "Example Labs"
    assert "purchase_price" not in batches[0]
    assert client.get(
        f"/api/v1/billing/products/{product['id']}/batches?available_only=false"
    ).status_code == 200


def test_billing_rejects_price_above_batch_price_and_insufficient_stock(client):
    product = create_product(client, "D")
    batch = create_batch(client, product["id"], "LIMITED", "2")
    high_price = client.post(
        "/api/v1/billing/calculate",
        json={
            "items": [
                {"batch_id": batch["id"], "quantity": "1", "unit_price": "5"}
            ]
        },
    )
    assert high_price.status_code == 422
    insufficient = client.post(
        "/api/v1/billing/calculate",
        json={"items": [{"batch_id": batch["id"], "quantity": "3"}]},
    )
    assert insufficient.status_code == 409
    assert insufficient.json()["error"]["code"] == "insufficient_stock"
    assert client.get(f"/api/v1/batches/{batch['id']}").json()["quantity_on_hand"] == "2.000"


def test_loyalty_awards_only_paid_sales_and_redemption_is_backend_validated(client):
    product = create_product(client, "LOYALTY")
    batch = create_batch(client, product["id"], "LOYALTY-LOT", "10")
    customer_response = client.post(
        "/api/v1/customers",
        json={"name": "Loyal customer", "mobile_number": "9000000011"},
    )
    assert customer_response.status_code == 201, customer_response.text
    customer = customer_response.json()
    settings_response = client.put(
        "/api/v1/loyalty/settings",
        json={
            "is_enabled": True,
            "points_per_currency": "1",
            "redemption_value": "0.5",
        },
    )
    assert settings_response.status_code == 200, settings_response.text

    unpaid = client.post(
        "/api/v1/billing/sales",
        json={
            "customer_id": customer["id"],
            "items": [{"batch_id": batch["id"], "quantity": "1"}],
        },
    )
    assert unpaid.status_code == 201, unpaid.text
    assert unpaid.json()["loyalty_earned_points"] == 0

    paid = client.post(
        "/api/v1/billing/sales",
        headers={"Idempotency-Key": "loyalty-paid-1"},
        json={
            "customer_id": customer["id"],
            "items": [{"batch_id": batch["id"], "quantity": "1"}],
            "amount_paid": "4.20",
        },
    )
    assert paid.status_code == 201, paid.text
    assert paid.json()["loyalty_earned_points"] == 4
    assert paid.json()["loyalty_redeemed_points"] == 0
    retry = client.post(
        "/api/v1/billing/sales",
        headers={"Idempotency-Key": "loyalty-paid-1"},
        json={
            "customer_id": customer["id"],
            "items": [{"batch_id": batch["id"], "quantity": "1"}],
            "amount_paid": "4.20",
        },
    )
    assert retry.status_code == 201
    assert retry.json()["id"] == paid.json()["id"]

    rejected = client.post(
        "/api/v1/billing/sales",
        json={
            "customer_id": customer["id"],
            "redeem_points": 5,
            "items": [{"batch_id": batch["id"], "quantity": "1"}],
        },
    )
    assert rejected.status_code == 409
    assert rejected.json()["detail"] == "Insufficient loyalty points balance."

    calculation = client.post(
        "/api/v1/billing/calculate",
        json={
            "customer_id": customer["id"],
            "redeem_points": 2,
            "items": [{"batch_id": batch["id"], "quantity": "1"}],
        },
    )
    assert calculation.status_code == 200, calculation.text
    assert calculation.json()["redemption_amount"] == "1.00"
    assert calculation.json()["total_amount"] == "3.00"
    assert calculation.json()["bill_discount_amount"] == "1.00"
    redeemed = client.post(
        "/api/v1/billing/sales",
        json={
            "customer_id": customer["id"],
            "redeem_points": 2,
            "items": [{"batch_id": batch["id"], "quantity": "1"}],
            "amount_paid": "3.00",
        },
    )
    assert redeemed.status_code == 201, redeemed.text
    assert redeemed.json()["loyalty_redeemed_points"] == 2
    assert redeemed.json()["loyalty_earned_points"] == 3
    assert redeemed.json()["bill_discount_amount"] == "1.00"

    summary = client.get(
        f"/api/v1/loyalty/customers/{customer['id']}/summary"
    )
    assert summary.status_code == 200
    assert summary.json()["points_balance"] == 5
    assert len(summary.json()["transactions"]) == 3
    assert {row["transaction_type"] for row in summary.json()["transactions"]} == {
        "EARN",
        "REDEEM",
    }
    assert {
        row["created_by"]
        for row in summary.json()["transactions"]
        if row["transaction_type"] == "EARN"
    } == {client.auth_user_id}
    lookup = client.get(
        "/api/v1/loyalty/customers/lookup?mobile_number=900-000-0011"
    )
    assert lookup.status_code == 200
    assert lookup.json()["points_balance"] == 5
    cancelled = client.post(
        f"/api/v1/billing/sales/{redeemed.json()['id']}/cancel",
        json={"reason": "Redeemed invoice correction"},
    )
    assert cancelled.status_code == 200, cancelled.text
    summary = client.get(
        f"/api/v1/loyalty/customers/{customer['id']}/summary"
    )
    assert summary.json()["points_balance"] == 4
    report = client.get("/api/v1/loyalty/reports/summary")
    assert report.status_code == 200, report.text
    assert report.json()["points_earned"] == 7
    assert report.json()["points_redeemed"] == 2
    assert report.json()["points_reversed"] == 5
    assert report.json()["customers"] == 1
    reversal_history = client.get(
        f"/api/v1/loyalty/customers/{customer['id']}/transactions",
        params={"transaction_type": "REVERSAL"},
    )
    assert reversal_history.status_code == 200
    assert len(reversal_history.json()) == 2
    assert {row["created_by"] for row in reversal_history.json()} == {
        client.auth_user_id
    }

    pending_invoice = client.post(
        "/api/v1/billing/sales",
        json={
            "customer_id": customer["id"],
            "items": [{"batch_id": batch["id"], "quantity": "1"}],
        },
    )
    assert pending_invoice.status_code == 201, pending_invoice.text
    redemption = client.post(
        "/api/v1/loyalty/redeem",
        json={"sale_id": pending_invoice.json()["id"], "points": 2},
    )
    assert redemption.status_code == 200, redemption.text
    assert redemption.json()["success"] is True
    assert redemption.json()["previous_outstanding_balance"] == "4.00"
    assert redemption.json()["updated_outstanding_balance"] == "3.00"
    assert redemption.json()["remaining_loyalty_points"] == 2
    assert redemption.json()["redemption_amount"] == "1.00"
    assert redemption.json()["invoice_total"] == "3.00"
    assert redemption.json()["points_balance"] == 2
    assert redemption.json()["transaction"]["transaction_type"] == "REDEEM"
    assert redemption.json()["transaction"]["created_by"] == client.auth_user_id
    duplicate = client.post(
        "/api/v1/loyalty/redeem",
        json={"sale_id": pending_invoice.json()["id"], "points": 1},
    )
    assert duplicate.status_code == 409

    customer_list = client.get(
        "/api/v1/loyalty/customers", params={"search": "900-000-0011"}
    )
    assert customer_list.status_code == 200
    assert customer_list.json()[0]["points_balance"] == 2
    customer_detail = client.get(f"/api/v1/loyalty/customers/{customer['id']}")
    assert customer_detail.status_code == 200
    history = client.get(
        f"/api/v1/loyalty/customers/{customer['id']}/transactions",
        params={"transaction_type": "REDEEM", "invoice_id": pending_invoice.json()["id"]},
    )
    assert history.status_code == 200
    assert len(history.json()) == 1
    assert history.json()[0]["points"] == 2


def test_loyalty_redemption_updates_full_and_partial_customer_balances(client):
    product = create_product(client, "LOYALTY-BALANCE")
    batch = create_batch(client, product["id"], "LOYALTY-BALANCE-LOT", "3")
    settings_response = client.put(
        "/api/v1/loyalty/settings",
        json={
            "is_enabled": True,
            "points_per_currency": "1",
            "redemption_value": "0.01",
        },
    )
    assert settings_response.status_code == 200, settings_response.text

    for initial_balance, redeemed_points, expected_balance in (
        (100, 100, 0),
        (100, 50, 50),
    ):
        customer_response = client.post(
            "/api/v1/customers",
            json={
                "name": f"Loyalty balance {initial_balance}-{redeemed_points}",
                "loyalty_points": initial_balance,
            },
        )
        assert customer_response.status_code == 201, customer_response.text
        customer = customer_response.json()
        sale_response = client.post(
            "/api/v1/billing/sales",
            json={
                "customer_id": customer["id"],
                "items": [{"batch_id": batch["id"], "quantity": "1"}],
            },
        )
        assert sale_response.status_code == 201, sale_response.text

        redemption = client.post(
            "/api/v1/loyalty/redeem",
            json={
                "sale_id": sale_response.json()["id"],
                "points": redeemed_points,
            },
        )
        assert redemption.status_code == 200, redemption.text
        assert redemption.json()["points_balance"] == expected_balance
        assert redemption.json()["transaction"]["transaction_type"] == "REDEEM"
        assert redemption.json()["transaction"]["points_delta"] == -redeemed_points

        customer_profile = client.get(f"/api/v1/loyalty/customers/{customer['id']}")
        assert customer_profile.status_code == 200
        assert customer_profile.json()["points_balance"] == expected_balance
        customer_summary = client.get(
            f"/api/v1/loyalty/customers/{customer['id']}/summary"
        )
        assert customer_summary.status_code == 200
        assert customer_summary.json()["points_balance"] == expected_balance
        customer_list = client.get(
            "/api/v1/loyalty/customers", params={"search": customer["name"]}
        )
        assert customer_list.status_code == 200
        assert customer_list.json()[0]["points_balance"] == expected_balance


def test_redemption_fully_settles_invoice_without_reearning_redeemed_points(client):
    product = create_product(client, "LOYALTY-SETTLE")
    batch = create_batch(client, product["id"], "LOYALTY-SETTLE-LOT", "2")
    customer = client.post(
        "/api/v1/customers",
        json={"name": "Fully redeemed customer", "loyalty_points": 1},
    ).json()
    settings_response = client.put(
        "/api/v1/loyalty/settings",
        json={
            "is_enabled": True,
            "points_per_currency": "1",
            "redemption_value": "1",
        },
    )
    assert settings_response.status_code == 200, settings_response.text
    sale = client.post(
        "/api/v1/billing/sales",
        json={
            "customer_id": customer["id"],
            "items": [{"batch_id": batch["id"], "quantity": "1"}],
            "amount_paid": "3.00",
        },
    )
    assert sale.status_code == 201, sale.text
    assert sale.json()["unpaid_balance"] == "1.00"

    redemption = client.post(
        "/api/v1/loyalty/redeem",
        json={
            "sale_id": sale.json()["id"],
            "customer_id": customer["id"],
            "points": 1,
        },
    )
    assert redemption.status_code == 200, redemption.text
    assert redemption.json()["discount_amount"] == "1.00"
    assert redemption.json()["previous_outstanding_balance"] == "1.00"
    assert redemption.json()["updated_outstanding_balance"] == "0.00"
    assert redemption.json()["remaining_loyalty_points"] == 0
    assert redemption.json()["points_earned"] == 0
    assert client.get(
        f"/api/v1/loyalty/customers/{customer['id']}"
    ).json()["points_balance"] == 0


def test_redemption_uses_configured_currency_value_per_point(client):
    product = create_product(
        client,
        "LOYALTY-VALUE-30",
        mrp="120",
        selling_price="100",
    )
    batch = create_batch(
        client,
        product["id"],
        "LOYALTY-VALUE-30-LOT",
        "2",
        selling_price="100",
    )
    customer = client.post(
        "/api/v1/customers",
        json={"name": "Configured conversion customer", "loyalty_points": 2},
    ).json()
    settings_response = client.put(
        "/api/v1/loyalty/settings",
        json={
            "is_enabled": True,
            "points_per_currency": "1",
            "redemption_value": "30",
        },
    )
    assert settings_response.status_code == 200, settings_response.text
    sale = client.post(
        "/api/v1/billing/sales",
        json={
            "customer_id": customer["id"],
            "items": [{"batch_id": batch["id"], "quantity": "1"}],
        },
    )
    assert sale.status_code == 201, sale.text

    redemption = client.post(
        "/api/v1/loyalty/redeem",
        json={
            "sale_id": sale.json()["id"],
            "customer_id": customer["id"],
            "points": 2,
        },
    )
    assert redemption.status_code == 200, redemption.text
    assert redemption.json()["redemption_value_per_point"] == "30.0000"
    assert redemption.json()["discount_amount"] == "60.00"
    assert redemption.json()["previous_outstanding_balance"] == sale.json()["total_amount"]
    assert redemption.json()["updated_outstanding_balance"] == "45.00"
    assert redemption.json()["remaining_loyalty_points"] == 0


def test_loyalty_redemption_accepts_completed_partially_paid_invoice(client):
    product = create_product(client, "LOYALTY-PARTIAL-INVOICE")
    batch = create_batch(client, product["id"], "LOYALTY-PARTIAL-INVOICE-LOT", "5")
    customer_response = client.post(
        "/api/v1/customers",
        json={"name": "Partial invoice loyalty customer", "loyalty_points": 100},
    )
    assert customer_response.status_code == 201, customer_response.text
    customer = customer_response.json()
    settings_response = client.put(
        "/api/v1/loyalty/settings",
        json={
            "is_enabled": True,
            "points_per_currency": "1",
            "redemption_value": "0.01",
        },
    )
    assert settings_response.status_code == 200, settings_response.text
    sale_response = client.post(
        "/api/v1/billing/sales",
        json={
            "customer_id": customer["id"],
            "items": [{"batch_id": batch["id"], "quantity": "1"}],
            "amount_paid": "1.00",
        },
    )
    assert sale_response.status_code == 201, sale_response.text
    sale = sale_response.json()
    assert sale["status"] == "completed"
    assert sale["payment_status"] == "PARTIAL"
    assert Decimal(sale["balance_amount"]) > 0
    expected_unpaid = Decimal(sale["total_amount"]) - Decimal(sale["amount_paid"])
    assert Decimal(sale["unpaid_balance"]) == expected_unpaid
    loaded_invoice = client.get(f"/api/v1/billing/sales/{sale['id']}")
    assert loaded_invoice.status_code == 200, loaded_invoice.text
    assert Decimal(loaded_invoice.json()["unpaid_balance"]) == expected_unpaid

    other_customer = client.post(
        "/api/v1/customers",
        json={"name": "Different loyalty customer"},
    ).json()
    missing_invoice = client.post(
        "/api/v1/loyalty/redeem",
        json={"sale_id": sale["id"] + 9999, "points": 1},
    )
    assert missing_invoice.status_code == 404

    insufficient = client.post(
        "/api/v1/loyalty/redeem",
        json={
            "sale_id": sale["id"],
            "customer_id": customer["id"],
            "points": 101,
        },
    )
    assert insufficient.status_code == 400
    assert insufficient.json()["detail"] == "Insufficient loyalty points balance."

    redemption = client.post(
        "/api/v1/loyalty/redeem",
        json={
            "sale_id": sale["id"],
            "customer_id": other_customer["id"],
            "points": 50,
        },
    )
    assert redemption.status_code == 400
    assert redemption.json()["detail"] == (
        "Invoice customer does not match the selected customer."
    )

    wrong_branch = client.post(
        "/api/v1/loyalty/redeem",
        json={
            "sale_id": sale["id"],
            "customer_id": customer["id"],
            "warehouse_id": 999999,
            "points": 50,
        },
    )
    assert wrong_branch.status_code == 404

    client.put(
        "/api/v1/loyalty/settings",
        json={
            "is_enabled": True,
            "points_per_currency": "1",
            "redemption_value": "1",
        },
    )
    exceeds_balance = client.post(
        "/api/v1/loyalty/redeem",
        json={
            "sale_id": sale["id"],
            "customer_id": customer["id"],
            "warehouse_id": sale["warehouse_id"],
            "points": 50,
        },
    )
    assert exceeds_balance.status_code == 400
    assert exceeds_balance.json()["detail"] == (
        "Redeemed points cannot exceed the unpaid invoice balance."
    )

    client.put(
        "/api/v1/loyalty/settings",
        json={
            "is_enabled": True,
            "points_per_currency": "1",
            "redemption_value": "0.01",
        },
    )
    redemption = client.post(
        "/api/v1/loyalty/redeem",
        json={
            "sale_id": sale["id"],
            "customer_id": customer["id"],
            "warehouse_id": sale["warehouse_id"],
            "points": 50,
        },
    )
    assert redemption.status_code == 200, redemption.text
    assert Decimal(redemption.json()["invoice_total"]) == (
        Decimal(sale["total_amount"]) - Decimal("0.50")
    )
    assert Decimal(redemption.json()["invoice_total"]) - Decimal(sale["amount_paid"]) == (
        Decimal(sale["balance_amount"]) - Decimal("0.50")
    )
    assert redemption.json()["points_balance"] == 50
    assert redemption.json()["available_points"] == 50
    assert redemption.json()["discount_amount"] == "0.50"
    assert Decimal(redemption.json()["remaining_invoice_balance"]) == (
        Decimal(sale["balance_amount"]) - Decimal("0.50")
    )
    assert Decimal(redemption.json()["unpaid_balance"]) == Decimal(
        redemption.json()["remaining_invoice_balance"]
    )

    fully_paid_sale = client.post(
        "/api/v1/billing/sales",
        json={
            "customer_id": customer["id"],
            "items": [{"batch_id": batch["id"], "quantity": "1"}],
            "amount_paid": sale["total_amount"],
        },
    )
    assert fully_paid_sale.status_code == 201, fully_paid_sale.text
    assert Decimal(fully_paid_sale.json()["unpaid_balance"]) == Decimal("0.00")
    fully_paid_redemption = client.post(
        "/api/v1/loyalty/redeem",
        json={
            "sale_id": fully_paid_sale.json()["id"],
            "customer_id": customer["id"],
            "points": 1,
        },
    )
    assert fully_paid_redemption.status_code == 400
    assert "outstanding balance" in fully_paid_redemption.json()["detail"]

    unassigned_sale = client.post(
        "/api/v1/billing/sales",
        json={"items": [{"batch_id": batch["id"], "quantity": "1"}]},
    )
    assert unassigned_sale.status_code == 201, unassigned_sale.text
    unassigned_redemption = client.post(
        "/api/v1/loyalty/redeem",
        json={"sale_id": unassigned_sale.json()["id"], "points": 1},
    )
    assert unassigned_redemption.status_code == 400
    assert "without a customer" in unassigned_redemption.json()["detail"]

    cancelled_sale = client.post(
        "/api/v1/billing/sales",
        json={
            "customer_id": customer["id"],
            "items": [{"batch_id": batch["id"], "quantity": "1"}],
        },
    )
    assert cancelled_sale.status_code == 201, cancelled_sale.text
    cancelled = client.post(
        f"/api/v1/billing/sales/{cancelled_sale.json()['id']}/cancel",
        json={"reason": "Invoice correction"},
    )
    assert cancelled.status_code == 200, cancelled.text
    cancelled_redemption = client.post(
        "/api/v1/loyalty/redeem",
        json={"sale_id": cancelled_sale.json()["id"], "points": 1},
    )
    assert cancelled_redemption.status_code == 400
    assert "current status: voided" in cancelled_redemption.json()["detail"]


def test_loyalty_redemption_rolls_back_customer_invoice_and_history(client):
    product = create_product(client, "LOYALTY-ROLLBACK")
    batch = create_batch(client, product["id"], "LOYALTY-ROLLBACK-LOT", "2")
    customer = client.post(
        "/api/v1/customers",
        json={"name": "Rollback loyalty customer", "loyalty_points": 20},
    ).json()
    settings_response = client.put(
        "/api/v1/loyalty/settings",
        json={
            "is_enabled": True,
            "points_per_currency": "1",
            "redemption_value": "0.01",
        },
    )
    assert settings_response.status_code == 200, settings_response.text
    sale = client.post(
        "/api/v1/billing/sales",
        json={
            "customer_id": customer["id"],
            "items": [{"batch_id": batch["id"], "quantity": "1"}],
        },
    )
    assert sale.status_code == 201, sale.text

    db_dependency = app.dependency_overrides[get_db]()
    db = next(db_dependency)
    try:
        db.add(
            LoyaltyTransaction(
                customer_id=customer["id"],
                warehouse_id=sale.json()["warehouse_id"],
                sale_id=sale.json()["id"],
                transaction_type="ADJUSTMENT",
                points_delta=1,
                reference_key=f"sale:{sale.json()['id']}:redeem",
                description="Unique key collision to exercise rollback.",
            )
        )
        db.commit()
    finally:
        db_dependency.close()
    failed_redemption = client.post(
        "/api/v1/loyalty/redeem",
        json={
            "sale_id": sale.json()["id"],
            "customer_id": customer["id"],
            "points": 5,
        },
    )
    assert failed_redemption.status_code == 409

    customer_summary = client.get(
        f"/api/v1/loyalty/customers/{customer['id']}/summary"
    )
    persisted_invoice = client.get(
        f"/api/v1/billing/sales/{sale.json()['id']}"
    )
    redemption_history = client.get(
        f"/api/v1/loyalty/customers/{customer['id']}/transactions",
        params={"transaction_type": "REDEEM", "invoice_id": sale.json()["id"]},
    )
    assert customer_summary.json()["points_balance"] == 20
    assert persisted_invoice.json()["loyalty_redeemed_points"] == 0
    assert persisted_invoice.json()["total_amount"] == sale.json()["total_amount"]
    assert [
        row for row in redemption_history.json()
        if row["transaction_type"] == "REDEEM"
    ] == []


def test_loyalty_settings_get_defaults_branch_query_and_put_schema(client):
    product = create_product(client, "LOYALTY-SETTINGS")
    create_batch(client, product["id"], "LOYALTY-SETTINGS-LOT", "2")

    default_response = client.get("/api/v1/loyalty/settings")
    assert default_response.status_code == 200, default_response.text
    default_settings = default_response.json()
    assert default_settings["is_enabled"] is False
    assert default_settings["points_per_currency"] == "0.0100"
    assert default_settings["redemption_value"] == "1.0000"

    branch_id = default_settings["warehouse_id"]
    branch_response = client.get(
        "/api/v1/loyalty/settings", params={"warehouse_id": branch_id}
    )
    assert branch_response.status_code == 200, branch_response.text
    assert branch_response.json() == default_settings

    openapi = client.get("/api/v1/openapi.json").json()
    settings_path = openapi["paths"]["/api/v1/loyalty/settings"]
    assert {
        "is_enabled",
        "points_per_currency",
        "redemption_value",
        "warehouse_id",
        "updated_at",
    } == set(
        openapi["components"]["schemas"]["LoyaltySettingRead"]["properties"]
    )
    put_schema = openapi["components"]["schemas"]["LoyaltySettingUpdate"]["properties"]
    assert set(put_schema) == {
        "is_enabled",
        "points_per_currency",
        "redemption_value",
    }

    saved = client.put(
        "/api/v1/loyalty/settings",
        params={"warehouse_id": branch_id},
        json={
            "is_enabled": True,
            "points_per_currency": "0.25",
            "redemption_value": "2",
        },
    )
    assert saved.status_code == 200, saved.text
    assert saved.json()["is_enabled"] is True
    assert saved.json()["points_per_currency"] == "0.25"
    assert saved.json()["redemption_value"] == "2"
    assert settings_path["get"]["parameters"][0]["name"] == "warehouse_id"


def test_loyalty_endpoints_require_permissions(client):
    unauthenticated = client.get(
        "/api/v1/loyalty/customers", headers={"Authorization": ""}
    )
    assert unauthenticated.status_code == 401

    read_token = client.loyalty_read_token
    settings = client.get(
        "/api/v1/loyalty/settings",
        headers={"Authorization": f"Bearer {read_token}"},
    )
    assert settings.status_code == 200
    update = client.put(
        "/api/v1/loyalty/settings",
        headers={"Authorization": f"Bearer {read_token}"},
        json={
            "is_enabled": True,
            "points_per_currency": "1",
            "redemption_value": "1",
        },
    )
    assert update.status_code == 403


def test_loyalty_return_and_cancellation_reverse_points_without_negative_balance(client):
    product = create_product(client, "LOYALTY-RETURN")
    batch = create_batch(client, product["id"], "LOYALTY-RETURN-LOT", "10")
    customer = client.post(
        "/api/v1/customers",
        json={"name": "Returning customer", "phone": "9000000012"},
    ).json()
    configured = client.put(
        "/api/v1/loyalty/settings",
        json={
            "is_enabled": True,
            "points_per_currency": "1",
            "redemption_value": "1",
        },
    )
    assert configured.status_code == 200, configured.text
    sale = client.post(
        "/api/v1/billing/sales",
        json={
            "customer_id": customer["id"],
            "items": [{"batch_id": batch["id"], "quantity": "2"}],
            "amount_paid": "8.40",
        },
    )
    assert sale.status_code == 201, sale.text
    sale_body = sale.json()
    assert sale_body["loyalty_earned_points"] == 8

    returned = client.post(
        "/api/v1/sales-returns",
        json={
            "sale_id": sale_body["id"],
            "items": [{"sale_item_id": sale_body["items"][0]["id"], "quantity": "1"}],
        },
    )
    assert returned.status_code == 201, returned.text
    summary = client.get(f"/api/v1/loyalty/customers/{customer['id']}/summary")
    assert summary.json()["points_balance"] == 4

    cancelled = client.post(
        f"/api/v1/billing/sales/{sale_body['id']}/cancel",
        json={"reason": "Full invoice correction"},
    )
    assert cancelled.status_code == 200, cancelled.text
    summary = client.get(f"/api/v1/loyalty/customers/{customer['id']}/summary")
    assert summary.json()["points_balance"] == 0
    assert sum(
        row["points_delta"]
        for row in summary.json()["transactions"]
    ) == 0


def test_legacy_sale_endpoint_uses_the_same_paid_loyalty_award(client):
    product = create_product(client, "LOYALTY-LEGACY")
    batch = create_batch(client, product["id"], "LOYALTY-LEGACY-LOT", "3")
    customer = client.post(
        "/api/v1/customers",
        json={"name": "Legacy sale customer", "phone": "9000000013"},
    ).json()
    configured = client.put(
        "/api/v1/loyalty/settings",
        json={
            "is_enabled": True,
            "points_per_currency": "1",
            "redemption_value": "1",
        },
    )
    assert configured.status_code == 200, configured.text

    sale = client.post(
        "/api/v1/sales",
        json={
            "customer_id": customer["id"],
            "amount_paid": "4.20",
            "items": [{"batch_id": batch["id"], "quantity": "1"}],
        },
    )
    assert sale.status_code == 201, sale.text
    assert sale.json()["loyalty_earned_points"] == 4
    summary = client.get(
        f"/api/v1/loyalty/customers/{customer['id']}/summary"
    )
    assert summary.json()["points_balance"] == 4


def test_cancellation_rejects_reversing_points_already_spent(client):
    product = create_product(client, "LOYALTY-SPENT")
    batch = create_batch(client, product["id"], "LOYALTY-SPENT-LOT", "3")
    customer = client.post(
        "/api/v1/customers",
        json={"name": "Points spent customer", "phone": "9000000014"},
    ).json()
    configured = client.put(
        "/api/v1/loyalty/settings",
        json={
            "is_enabled": True,
            "points_per_currency": "1",
            "redemption_value": "1",
        },
    )
    assert configured.status_code == 200, configured.text
    earned_sale = client.post(
        "/api/v1/billing/sales",
        json={
            "customer_id": customer["id"],
            "items": [{"batch_id": batch["id"], "quantity": "1"}],
            "amount_paid": "4.20",
        },
    )
    assert earned_sale.status_code == 201, earned_sale.text
    spent_sale = client.post(
        "/api/v1/billing/sales",
        json={
            "customer_id": customer["id"],
            "redeem_points": 4,
            "items": [{"batch_id": batch["id"], "quantity": "1"}],
        },
    )
    assert spent_sale.status_code == 201, spent_sale.text
    assert spent_sale.json()["total_amount"] == "0.00"

    cancelled = client.post(
        f"/api/v1/billing/sales/{earned_sale.json()['id']}/cancel",
        json={"reason": "Attempt to reverse already spent points"},
    )
    assert cancelled.status_code == 409
    assert client.get(
        f"/api/v1/billing/sales/{earned_sale.json()['id']}"
    ).json()["status"] == "completed"
    summary = client.get(
        f"/api/v1/loyalty/customers/{customer['id']}/summary"
    )
    assert summary.json()["points_balance"] == 0


def test_billing_openapi_exposes_existing_endpoints_and_new_fields(client):
    schema = client.get("/api/v1/openapi.json").json()
    for path in (
        "/api/v1/billing/calculate",
        "/api/v1/billing/sales",
        "/api/v1/billing/sales/{sale_id}",
        "/api/v1/billing/sales/{sale_id}/cancel",
        "/api/v1/billing/products/{product_id}/batches",
        "/api/v1/loyalty/settings",
        "/api/v1/loyalty/customers/lookup",
        "/api/v1/loyalty/reports/summary",
    ):
        assert path in schema["paths"]
    sale_parameters = schema["paths"]["/api/v1/billing/sales"]["post"]["parameters"]
    assert any(parameter["name"] == "Idempotency-Key" for parameter in sale_parameters)
