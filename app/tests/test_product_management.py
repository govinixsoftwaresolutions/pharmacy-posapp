from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.database import Base, get_db
from app.main import app


@pytest.fixture
def client(tmp_path, monkeypatch):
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

    monkeypatch.setattr(settings, "media_directory", str(tmp_path))
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as test_client:
        yield test_client
    app.dependency_overrides.clear()
    engine.dispose()


def create_taxed_product(client: TestClient) -> dict:
    category = client.post("/api/v1/categories", json={"name": "Medicines"})
    assert category.status_code == 201
    unit = client.post("/api/v1/units", json={"name": "tablet"})
    assert unit.status_code == 201
    rate = client.post("/api/v1/gst-rates", json={"rate": "12"})
    assert rate.status_code == 201
    hsn = client.post(
        "/api/v1/hsn",
        json={
            "code": "3004",
            "description": "Medicaments",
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
            "sku": "MED-001",
            "name": "Test medicine",
            "hsn_code_id": hsn.json()["id"],
            "mrp": "120",
            "selling_price": "100",
        },
    )
    assert product.status_code == 201, product.text
    assert product.json()["barcode"] is None
    assert product.json()["gst_rate_id"] == rate.json()["id"]
    assert Decimal(product.json()["gst_percentage"]) == Decimal("12.00")
    return product.json()


def test_product_create_update_and_reference_conflicts(client):
    existing = create_taxed_product(client)
    category_id = existing["category_id"]

    unchanged_sku = client.patch(
        f"/api/v1/products/{existing['id']}", json={"sku": existing["sku"]}
    )
    assert unchanged_sku.status_code == 200

    duplicate_sku = client.post(
        "/api/v1/products",
        json={
            "category_id": category_id,
            "sku": existing["sku"],
            "name": "Duplicate SKU medicine",
        },
    )
    assert duplicate_sku.status_code == 409
    assert duplicate_sku.json()["detail"] == f"SKU '{existing['sku']}' already exists."
    assert duplicate_sku.json()["error"]["field"] == "sku"

    invalid_category = client.post(
        "/api/v1/products",
        json={"category_id": 9999, "sku": "MED-CAT-INVALID", "name": "Invalid category"},
    )
    assert invalid_category.status_code == 422
    assert invalid_category.json()["detail"] == "Selected category does not exist."

    invalid_hsn = client.post(
        "/api/v1/products",
        json={
            "category_id": category_id,
            "sku": "MED-HSN-INVALID",
            "name": "Invalid HSN",
            "hsn_code_id": 9999,
        },
    )
    assert invalid_hsn.status_code == 422
    assert invalid_hsn.json()["detail"] == "Selected HSN code does not exist."

    invalid_unit = client.post(
        "/api/v1/products",
        json={
            "category_id": category_id,
            "sku": "MED-UNIT-INVALID",
            "name": "Invalid unit",
            "unit_id": 9999,
        },
    )
    assert invalid_unit.status_code == 422
    assert invalid_unit.json()["detail"] == "Selected unit does not exist."

    with_barcode = client.post(
        "/api/v1/products",
        json={
            "category_id": category_id,
            "sku": "MED-BARCODE-1",
            "name": "Barcode medicine",
            "barcode": "LOCAL-CODE-128-1",
        },
    )
    assert with_barcode.status_code == 201, with_barcode.text
    duplicate_barcode = client.post(
        "/api/v1/products",
        json={
            "category_id": category_id,
            "sku": "MED-BARCODE-2",
            "name": "Duplicate barcode medicine",
            "barcode": "LOCAL-CODE-128-1",
        },
    )
    assert duplicate_barcode.status_code == 409
    assert duplicate_barcode.json()["detail"] == "Product barcode already exists."

    duplicate_barcode_update = client.patch(
        f"/api/v1/products/{existing['id']}",
        json={"barcode": "LOCAL-CODE-128-1"},
    )
    assert duplicate_barcode_update.status_code == 409
    assert duplicate_barcode_update.json()["detail"] == "Product barcode already exists."

    updated = client.patch(
        f"/api/v1/products/{with_barcode.json()['id']}",
        json={"name": "Updated barcode medicine"},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["name"] == "Updated barcode medicine"

    duplicate_sku_update = client.put(
        f"/api/v1/products/{with_barcode.json()['id']}",
        json={"sku": existing["sku"]},
    )
    assert duplicate_sku_update.status_code == 409
    assert duplicate_sku_update.json()["detail"] == (
        f"SKU '{existing['sku']}' already exists."
    )

    invalid_hsn_update = client.patch(
        f"/api/v1/products/{with_barcode.json()['id']}",
        json={"hsn_code_id": 9999},
    )
    assert invalid_hsn_update.status_code == 422
    assert invalid_hsn_update.json()["detail"] == "Selected HSN code does not exist."

    hsn = client.get("/api/v1/hsn").json()[0]
    tax_update = client.patch(
        f"/api/v1/products/{with_barcode.json()['id']}",
        json={"hsn_code_id": hsn["id"]},
    )
    assert tax_update.status_code == 200, tax_update.text
    assert tax_update.json()["gst_rate_id"] == hsn["gst_rate_id"]
    assert Decimal(tax_update.json()["gst_percentage"]) == Decimal("12.00")

    deactivate_hsn = client.patch(
        f"/api/v1/hsn/{hsn['id']}", json={"is_active": False}
    )
    assert deactivate_hsn.status_code == 200, deactivate_hsn.text
    inactive_hsn = client.post(
        "/api/v1/products",
        json={
            "category_id": category_id,
            "sku": "MED-HSN-INACTIVE",
            "name": "Inactive HSN",
            "hsn_code_id": hsn["id"],
        },
    )
    assert inactive_hsn.status_code == 422
    assert "inactive" in inactive_hsn.json()["detail"]


def test_product_tax_barcode_image_and_billing_workflow(client):
    product = create_taxed_product(client)

    png = BytesIO()
    Image.new("RGB", (40, 30), "white").save(png, format="PNG")
    image = client.post(
        f"/api/v1/products/{product['id']}/image",
        files={"file": ("medicine.png", png.getvalue(), "image/png")},
    )
    assert image.status_code == 200, image.text
    assert client.get(image.json()["thumbnail_url"]).status_code == 200

    generated = client.post(
        "/api/v1/barcodes/generate", json={"product_id": product["id"]}
    )
    assert generated.status_code == 200, generated.text
    barcode = generated.json()["barcode"]
    assert barcode.startswith("GVN-")
    lookup = client.get(f"/api/v1/barcodes/{barcode}")
    assert lookup.status_code == 200, lookup.text
    lookup_data = lookup.json()
    assert lookup_data["product_id"] == product["id"]
    assert lookup_data["product_name"] == product["name"]
    assert lookup_data["sku"] == product["sku"]
    assert lookup_data["barcode"] == barcode
    assert lookup_data["unit_name"] == "tablet"
    assert Decimal(str(lookup_data["mrp"])) == Decimal("120.00")
    assert lookup_data["batches"] == []
    assert client.get("/api/v1/barcodes/UNKNOWN-CODE").status_code == 404
    assert client.get(f"/api/v1/barcodes/{barcode}/image").headers["content-type"] == "image/png"
    assert client.get(f"/api/v1/barcodes/{barcode}/print").headers["content-type"] == "application/pdf"
    assert client.post(
        "/api/v1/barcodes/generate", json={"product_id": product["id"]}
    ).status_code == 409
    assert client.post(
        "/api/v1/barcodes/validate",
        json={"barcode": "4006381333931", "symbology": "EAN13"},
    ).json()["valid"] is True
    assert client.post(
        "/api/v1/barcodes/validate",
        json={"barcode": "4006381333932", "symbology": "EAN13"},
    ).json()["valid"] is False

    batch = client.post(
        "/api/v1/batches",
        json={
            "product_id": product["id"],
            "batch_number": "LOT-1",
            "expiry_date": (date.today() + timedelta(days=180)).isoformat(),
            "quantity_received": "10",
            "quantity_on_hand": "10",
            "purchase_price": "60",
            "selling_price": "100",
        },
    )
    assert batch.status_code == 201, batch.text
    lookup = client.get(f"/api/v1/barcodes/{barcode}").json()
    assert Decimal(str(lookup["available_stock"])) == Decimal("10.000")
    assert len(lookup["batches"]) == 1
    assert lookup["batches"][0]["id"] == batch.json()["id"]
    assert Decimal(str(lookup["batches"][0]["available_quantity"])) == Decimal("10.000")
    assert Decimal(str(lookup["batches"][0]["purchase_price"])) == Decimal("60.00")
    assert Decimal(str(lookup["batches"][0]["selling_price"])) == Decimal("100.00")
    assert client.get(f"/api/v1/batches/{batch.json()['id']}").json()["quantity_on_hand"] == "10.000"
    request = {
        "items": [
            {
                "batch_id": batch.json()["id"],
                "quantity": "2",
                "discount_percentage": "10",
            }
        ],
        "is_interstate": False,
    }
    calculated = client.post("/api/v1/billing/calculate", json=request)
    assert calculated.status_code == 200, calculated.text
    summary = calculated.json()
    assert summary["subtotal"] == "200.00"
    assert summary["discount_amount"] == "20.00"
    assert summary["taxable_amount"] == "180.00"
    assert summary["cgst_amount"] == "10.80"
    assert summary["sgst_amount"] == "10.80"
    assert summary["igst_amount"] == "0.00"
    assert summary["total_amount"] == "202.00"
    assert summary["round_off"] == "0.40"

    sale = client.post(
        "/api/v1/billing/sales",
        json={
            **request,
            "paid_amount": "250",
            "payment_mode": "UPI",
            "patient_name": "Billing patient",
            "doctor_name": "Dr. Test",
            "prescription_number": "RX-12",
        },
    )
    assert sale.status_code == 201, sale.text
    body = sale.json()
    assert body["total_amount"] == "202.00"
    assert body["items"][0]["taxes"][0]["gst_rate"] == "12.00"
    assert body["balance_amount"] == "0.00"
    assert body["payment_mode"] == "UPI"
    assert body["payment_status"] == "PAID"
    assert body["paid_amount"] == "250.00"
    assert body["payments"][0]["payment_method"] == "upi"
    assert body["payments"][0]["payment_mode"] == "UPI"
    assert body["doctor_name"] == "Dr. Test"
    assert body["prescription_number"] == "RX-12"
    assert body["patient_name"] == "Billing patient"
    assert client.get(f"/api/v1/batches/{batch.json()['id']}").json()["quantity_on_hand"] == "8.000"
    invoice = client.get(f"/api/v1/billing/sales/{body['id']}")
    assert invoice.status_code == 200
    assert invoice.json()["payment_mode"] == "UPI"
    rate_update = client.patch(
        f"/api/v1/gst-rates/{product['gst_rate_id']}",
        json={"rate": "18"},
    )
    assert rate_update.status_code == 200, rate_update.text
    historical_sale = client.get(f"/api/v1/billing/sales/{body['id']}").json()
    assert historical_sale["items"][0]["taxes"][0]["gst_rate"] == "12.00"
    future_calculation = client.post(
        "/api/v1/billing/calculate",
        json={
            "items": [
                {
                    "batch_id": batch.json()["id"],
                    "quantity": "1",
                }
            ]
        },
    )
    assert future_calculation.status_code == 200, future_calculation.text
    assert future_calculation.json()["items"][0]["rate"] == "18.00"


def test_inclusive_interstate_calculation_applies_discount_before_igst(client):
    product = create_taxed_product(client)
    batch = client.post(
        "/api/v1/batches",
        json={
            "product_id": product["id"],
            "batch_number": "LOT-INCLUSIVE",
            "expiry_date": (date.today() + timedelta(days=180)).isoformat(),
            "quantity_received": "4",
            "quantity_on_hand": "4",
            "purchase_price": "60",
            "selling_price": "120",
        },
    )
    assert batch.status_code == 201
    response = client.post(
        "/api/v1/billing/calculate",
        json={
            "items": [{"batch_id": batch.json()["id"], "quantity": "1"}],
            "bill_discount_amount": "12",
            "prices_include_tax": True,
            "is_interstate": True,
        },
    )
    assert response.status_code == 200, response.text
    row = response.json()["items"][0]
    assert row["taxable_amount"] == "96.43"
    assert row["igst_amount"] == "11.57"
    assert row["cgst_amount"] == row["sgst_amount"] == "0.00"
    assert row["total_amount"] == "108.00"


def test_purchase_receipt_barcode_lookup_and_taxed_sale(client):
    product = create_taxed_product(client)
    supplier = client.post("/api/v1/suppliers", json={"name": "Medical supplier"})
    assert supplier.status_code == 201
    order = client.post(
        "/api/v1/purchase-orders",
        json={
            "supplier_id": supplier.json()["id"],
            "items": [
                {
                    "product_id": product["id"],
                    "batch_number": "PURCHASE-LOT",
                    "expiry_date": (date.today() + timedelta(days=180)).isoformat(),
                    "quantity": "5",
                    "unit_cost": "60",
                    "selling_price": "100",
                }
            ],
        },
    )
    assert order.status_code == 201, order.text
    received = client.post(f"/api/v1/purchase-orders/{order.json()['id']}/receive")
    assert received.status_code == 200, received.text
    batch_id = received.json()["items"][0]["batch_id"]

    barcode = client.post(
        "/api/v1/barcodes/generate", json={"product_id": product["id"]}
    )
    assert barcode.status_code == 200
    lookup = client.get(f"/api/v1/barcodes/{barcode.json()['barcode']}")
    assert lookup.status_code == 200
    assert lookup.json()["batches"][0]["id"] == batch_id

    sale = client.post(
        "/api/v1/billing/sales",
        json={"items": [{"batch_id": batch_id, "quantity": "1"}]},
    )
    assert sale.status_code == 201, sale.text
    assert sale.json()["cgst_amount"] == "6.00"
    assert sale.json()["sgst_amount"] == "6.00"
    assert sale.json()["total_amount"] == "112.00"
    assert client.get(f"/api/v1/batches/{batch_id}").json()["quantity_on_hand"] == "4.000"


def test_hsn_requires_matching_configured_tax_and_dropdowns(client):
    category = client.post("/api/v1/categories", json={"name": "General"})
    assert category.status_code == 201
    rate = client.post("/api/v1/gst-rates", json={"rate": "5"}).json()
    invalid = client.post(
        "/api/v1/hsn",
        json={
            "code": "123456789",
            "description": "Invalid HSN",
            "gst_rate_id": rate["id"],
            "cgst_percentage": "2.5",
            "sgst_percentage": "2.5",
            "igst_percentage": "5",
        },
    )
    assert invalid.status_code == 422
    assert client.get("/api/v1/gst-rates").json()[0]["rate"] == "5.00"
    assert client.get("/api/v1/manufacturers").status_code == 200
