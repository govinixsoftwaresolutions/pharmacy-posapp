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


def create_product(client: TestClient, *, stock: str = "5", reorder_level: str = "20"):
    category = client.post("/api/v1/categories", json={"name": "AI Test Category"})
    assert category.status_code == 201, category.text
    unit = client.post("/api/v1/units", json={"name": "tablet"})
    assert unit.status_code == 201, unit.text
    product = client.post(
        "/api/v1/products",
        json={
            "category_id": category.json()["id"],
            "unit_id": unit.json()["id"],
            "sku": "AI-TEST-1",
            "name": "AI Test Medicine",
            "reorder_level": reorder_level,
        },
    )
    assert product.status_code == 201, product.text
    batch = client.post(
        "/api/v1/batches",
        json={
            "product_id": product.json()["id"],
            "batch_number": "AI-BATCH-1",
            "expiry_date": (date.today() + timedelta(days=180)).isoformat(),
            "quantity_received": stock,
            "quantity_on_hand": stock,
            "purchase_price": "2.00",
            "selling_price": "4.00",
        },
    )
    assert batch.status_code == 201, batch.text
    return product.json(), batch.json()


def test_ai_endpoints_return_empty_database_and_valid_schemas(client):
    stock = client.get("/api/v1/ai/stock-forecast")
    sales = client.get("/api/v1/ai/sales-forecast")
    dashboard = client.get("/api/v1/ai/dashboard")
    assistant = client.post(
        "/api/v1/ai/business-assistant",
        json={"question": "Which medicines are low in stock?"},
    )

    assert stock.status_code == 200 and stock.json()["items"] == []
    assert sales.status_code == 200 and sales.json()["page"]["items"] == []
    assert dashboard.status_code == 200
    assert dashboard.json()["active_products"] == 0
    assert assistant.status_code == 200
    assert assistant.json()["data"]["medicines"] == []


def test_ai_forecast_and_recommendations_use_real_api_sales_and_pending_orders(client):
    product, batch = create_product(client)
    for day in (date.today() - timedelta(days=12), date.today() - timedelta(days=7), date.today() - timedelta(days=2)):
        sale = client.post(
            "/api/v1/sales",
            json={
                "sale_date": day.isoformat(),
                "items": [{"batch_id": batch["id"], "quantity": "1"}],
            },
        )
        assert sale.status_code == 201, sale.text

    supplier = client.post("/api/v1/suppliers", json={"name": "AI Test Supplier"})
    order = client.post(
        "/api/v1/purchase-orders",
        json={
            "supplier_id": supplier.json()["id"],
            "items": [
                {
                    "product_id": product["id"],
                    "batch_number": "PENDING-AI",
                    "expiry_date": (date.today() + timedelta(days=300)).isoformat(),
                    "quantity": "3",
                    "unit_cost": "2.00",
                    "selling_price": "4.00",
                }
            ],
        },
    )
    assert order.status_code == 201, order.text

    forecast = client.get("/api/v1/ai/stock-forecast?product_id=1").json()
    recommendations = client.get(
        "/api/v1/ai/purchase-recommendations?product_id=1"
    ).json()

    assert forecast["total"] == 1
    assert forecast["items"][0]["status"] == "available"
    assert forecast["items"][0]["average_daily_sales"] is not None
    sales_forecast = client.get(
        "/api/v1/ai/sales-forecast?product_id=1"
    )
    assert sales_forecast.status_code == 200
    assert sales_forecast.json()["page"]["items"][0]["seasonal_analysis_available"] is False
    assert recommendations["total"] == 1
    recommendation = recommendations["items"][0]
    assert Decimal(recommendation["pending_purchase_quantity"]) == Decimal("3.000")
    assert recommendation["approval_required"] is True
    assert Decimal(recommendation["suggested_purchase_quantity"]) < Decimal("20")


def test_expiry_risk_includes_expired_batches_and_rejects_bad_filters(client):
    product, _ = create_product(client)
    expired = client.post(
        "/api/v1/batches",
        json={
            "product_id": product["id"],
            "batch_number": "EXPIRED-AI",
            "expiry_date": date.today().isoformat(),
            "quantity_received": "2",
            "quantity_on_hand": "2",
            "purchase_price": "3.00",
            "selling_price": "5.00",
        },
    )
    assert expired.status_code == 201, expired.text

    response = client.get("/api/v1/ai/expiry-risk?risk=expired")
    assert response.status_code == 200
    assert response.json()["summary"]["expired_batches"] == 1
    assert response.json()["page"]["items"][0]["risk"] == "expired"
    assert client.get("/api/v1/ai/expiry-risk?risk=unknown").status_code == 422


def test_slow_moving_endpoint_marks_new_product_history_as_insufficient(client):
    product, _ = create_product(client)
    response = client.get(
        f"/api/v1/ai/slow-moving?product_id={product['id']}"
    )

    assert response.status_code == 200
    item = response.json()["items"][0]
    assert item["status"] == "insufficient_data"
    assert item["dead_stock"] is False


def test_ai_query_and_assistant_inputs_are_validated(client):
    assert client.get("/api/v1/ai/stock-forecast?limit=101").status_code == 422
    assert (
        client.post(
            "/api/v1/ai/business-assistant",
            json={"question": "?"}, 
        ).status_code
        == 422
    )


def test_ai_routes_are_included_in_swagger_openapi(client):
    schema = client.get("/api/v1/openapi.json").json()
    for path in (
        "/api/v1/ai/dashboard",
        "/api/v1/ai/stock-forecast",
        "/api/v1/ai/expiry-risk",
        "/api/v1/ai/purchase-recommendations",
        "/api/v1/ai/sales-forecast",
        "/api/v1/ai/slow-moving",
        "/api/v1/ai/business-assistant",
    ):
        assert path in schema["paths"]


def test_dashboard_and_assistant_sales_totals_use_completed_sales(client):
    _, batch = create_product(client)
    sale = client.post(
        "/api/v1/sales",
        json={"items": [{"batch_id": batch["id"], "quantity": "1"}]},
    )
    assert sale.status_code == 201

    response = client.post(
        "/api/v1/ai/business-assistant",
        json={"question": "What are today's sales?"},
    )
    dashboard = client.get("/api/v1/ai/dashboard")

    assert response.status_code == 200
    assert response.json()["data"]["completed_sale_count"] == 1
    assert Decimal(response.json()["data"]["stored_sale_total"]) == Decimal("4.00")
    assert dashboard.status_code == 200
    assert dashboard.json()["today_sales_count"] == 1
