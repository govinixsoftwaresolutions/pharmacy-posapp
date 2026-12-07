from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook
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


def create_supplier_and_product(client: TestClient) -> tuple[int, dict]:
    category = client.post("/api/v1/categories", json={"name": "Import category"})
    assert category.status_code == 201
    unit = client.post("/api/v1/units", json={"name": "tablet"})
    assert unit.status_code == 201
    product = client.post(
        "/api/v1/products",
        json={
            "category_id": category.json()["id"],
            "unit_id": unit.json()["id"],
            "sku": "IMPORT-1",
            "name": "Import medicine",
        },
    )
    assert product.status_code == 201
    supplier = client.post("/api/v1/suppliers", json={"name": "Import supplier"})
    assert supplier.status_code == 201
    return supplier.json()["id"], product.json()


def csv_upload(
    product: dict | None = None, *, batch: str = "IMPORT-BATCH"
) -> tuple[str, bytes, str]:
    sku = product["sku"] if product else "UNKNOWN"
    name = product["name"] if product else "Unknown product"
    content = (
        "product_id,sku,product_name,batch_number,manufacture_date,expiry_date,"
        "quantity,purchase_price,selling_price,mrp\n"
        f",{sku},{name},{batch},2025-01-01,"
        f"{date.today() + timedelta(days=365)},5,2.50,4.00,5.00\n"
    )
    return "purchase.csv", content.encode(), "text/csv"


def test_purchase_import_preview_does_not_save_and_confirm_receives(client):
    supplier_id, product = create_supplier_and_product(client)
    upload = csv_upload(product)
    form = {"supplier_id": str(supplier_id), "purchase_date": date.today().isoformat()}

    preview = client.post(
        "/api/v1/purchase-orders/import/preview",
        data=form,
        files={"file": upload},
    )
    assert preview.status_code == 200, preview.text
    assert preview.json()["total_rows"] == 1
    assert preview.json()["valid_rows"] == 1
    assert preview.json()["items"][0]["matched_product_id"] == product["id"]
    assert preview.json()["items"][0]["validation_errors"] == []
    assert client.get("/api/v1/purchase-orders").json() == []

    confirmed = client.post(
        "/api/v1/purchase-orders/import/confirm",
        data={**form, "invoice_number": "INV-IMPORT"},
        files={"file": csv_upload(product)},
    )
    assert confirmed.status_code == 201, confirmed.text
    order = confirmed.json()
    assert order["status"] == "received"
    assert order["items"][0]["batch_id"] is not None
    assert Decimal(order["items"][0]["quantity"]) == Decimal("5")
    assert Decimal(
        client.get(f"/api/v1/batches/{order['items'][0]['batch_id']}").json()[
            "quantity_on_hand"
        ]
    ) == Decimal("5")
    assert Decimal(client.get(f"/api/v1/products/{product['id']}").json()["mrp"]) == 0
    batch = client.get(f"/api/v1/batches/{order['items'][0]['batch_id']}").json()
    assert Decimal(batch["mrp"]) == 5


def test_purchase_import_reports_unmatched_products_without_writing(client):
    supplier_id, _ = create_supplier_and_product(client)
    response = client.post(
        "/api/v1/purchase-orders/import/preview",
        data={"supplier_id": str(supplier_id), "purchase_date": date.today().isoformat()},
        files={"file": csv_upload()},
    )
    assert response.status_code == 200, response.text
    row = response.json()["items"][0]
    assert row["matched_product_id"] is None
    assert "No product matched" in row["validation_errors"][0]

    confirmed = client.post(
        "/api/v1/purchase-orders/import/confirm",
        data={"supplier_id": str(supplier_id), "purchase_date": date.today().isoformat()},
        files={"file": csv_upload()},
    )
    assert confirmed.status_code == 422
    assert client.get("/api/v1/purchase-orders").json() == []


def test_purchase_import_rejects_mime_mismatch_and_template_is_downloadable(client):
    supplier_id, product = create_supplier_and_product(client)
    response = client.post(
        "/api/v1/purchase-orders/import/preview",
        data={"supplier_id": str(supplier_id), "purchase_date": date.today().isoformat()},
        files={"file": ("purchase.csv", b"not a workbook", "application/pdf")},
    )
    assert response.status_code == 415

    template = client.get("/api/v1/purchase-orders/import/template")
    assert template.status_code == 200
    assert template.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    )
    assert template.content[:2] == b"PK"
    empty_template = client.post(
        "/api/v1/purchase-orders/import/preview",
        data={"supplier_id": str(supplier_id), "purchase_date": date.today().isoformat()},
        files={
            "file": (
                "template.xlsx",
                template.content,
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert empty_template.status_code == 400


def test_purchase_import_duplicate_batch_rows_are_invalid(client):
    supplier_id, product = create_supplier_and_product(client)
    filename, content, mime_type = csv_upload(product)
    duplicate_content = content + content.splitlines()[1] + b"\n"
    response = client.post(
        "/api/v1/purchase-orders/import/preview",
        data={"supplier_id": str(supplier_id), "purchase_date": date.today().isoformat()},
        files={"file": (filename, duplicate_content, mime_type)},
    )
    assert response.status_code == 200
    assert response.json()["valid_rows"] == 0
    assert all(item["validation_errors"] for item in response.json()["items"])


def test_purchase_import_reads_xlsx_and_matches_product_id_first(client):
    supplier_id, product = create_supplier_and_product(client)
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(
        [
            "product_id",
            "sku",
            "product_name",
            "batch_number",
            "manufacture_date",
            "expiry_date",
            "quantity",
            "purchase_price",
            "selling_price",
            "mrp",
        ]
    )
    sheet.append(
        [
            product["id"],
            "OTHER-SKU",
            "Other name",
            "XLSX-BATCH",
            date(2025, 1, 1),
            date.today() + timedelta(days=365),
            3,
            2.5,
            4,
            5,
        ]
    )
    output = BytesIO()
    workbook.save(output)
    response = client.post(
        "/api/v1/purchase-orders/import/preview",
        data={"supplier_id": str(supplier_id), "purchase_date": date.today().isoformat()},
        files={
            "file": (
                "purchase.xlsx",
                output.getvalue(),
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
        },
    )
    assert response.status_code == 200, response.text
    assert response.json()["valid_rows"] == 1
    assert response.json()["items"][0]["matched_product_id"] == product["id"]


def test_purchase_import_replaces_existing_draft_for_invoice(client):
    supplier_id, product = create_supplier_and_product(client)
    first_order = client.post(
        "/api/v1/purchase-orders",
        json={
            "supplier_id": supplier_id,
            "invoice_number": "REPLACE-IMPORT",
            "items": [
                {
                    "product_id": product["id"],
                    "batch_number": "OLD-BATCH",
                    "expiry_date": (date.today() + timedelta(days=365)).isoformat(),
                    "quantity": "1",
                    "unit_cost": "1.00",
                    "selling_price": "2.00",
                }
            ],
        },
    )
    assert first_order.status_code == 201, first_order.text

    confirmed = client.post(
        "/api/v1/purchase-orders/import/confirm",
        data={
            "supplier_id": str(supplier_id),
            "purchase_date": date.today().isoformat(),
            "invoice_number": "REPLACE-IMPORT",
        },
        files={"file": csv_upload(product, batch="REPLACEMENT-BATCH")},
    )
    assert confirmed.status_code == 201, confirmed.text
    assert confirmed.json()["id"] == first_order.json()["id"]
    assert confirmed.json()["status"] == "received"
    assert confirmed.json()["items"][0]["batch_number"] == "REPLACEMENT-BATCH"
