from datetime import date, timedelta
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base, get_db
from app.main import app
from app.models import Payment, Sale, SaleItem, SalesReturn


@pytest.fixture
def report_client():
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
    with TestClient(app) as client:
        yield client, test_session
    app.dependency_overrides.clear()
    engine.dispose()


@pytest.mark.parametrize(
    ("period", "expected_start"),
    [
        ("today", lambda today: today),
        ("last_7_days", lambda today: today - timedelta(days=6)),
        ("last_30_days", lambda today: today - timedelta(days=29)),
        ("last_90_days", lambda today: today - timedelta(days=89)),
        ("monthly", lambda today: today.replace(day=1)),
        (
            "quarterly",
            lambda today: date(today.year, ((today.month - 1) // 3) * 3 + 1, 1),
        ),
        (
            "financial_year",
            lambda today: date(today.year if today.month >= 4 else today.year - 1, 4, 1),
        ),
    ],
)
def test_sales_summary_supported_period_ranges(
    report_client, period, expected_start
):
    client, _ = report_client
    today = date.today()

    response = client.get(
        "/api/v1/reports/sales-summary",
        params={"period": period},
    )

    assert response.status_code == 200, response.text
    assert response.json()["start_date"] == expected_start(today).isoformat()
    assert response.json()["end_date"] == today.isoformat()


def test_sales_summary_custom_range_and_aggregates_without_join_duplication(
    report_client,
):
    client, test_session = report_client
    today = date.today()
    with test_session() as db:
        paid_sale = Sale(
            sale_number="REPORT-PAID",
            warehouse_id=1,
            sale_date=today,
            status="completed",
            subtotal=Decimal("100"),
            discount_amount=Decimal("10"),
            taxable_amount=Decimal("90"),
            tax_amount=Decimal("9"),
            total_amount=Decimal("99"),
            amount_paid=Decimal("60"),
            payment_mode="CASH",
        )
        credit_sale = Sale(
            sale_number="REPORT-CREDIT",
            warehouse_id=1,
            sale_date=today,
            status="completed",
            subtotal=Decimal("25"),
            discount_amount=Decimal("0"),
            taxable_amount=Decimal("25"),
            tax_amount=Decimal("0"),
            total_amount=Decimal("25"),
            amount_paid=Decimal("0"),
            payment_mode="CREDIT",
        )
        db.add_all([paid_sale, credit_sale])
        db.flush()
        db.add_all(
            [
                SaleItem(
                    sale_id=paid_sale.id,
                    product_id=1,
                    batch_id=1,
                    quantity=Decimal("2"),
                    unit_price=Decimal("20"),
                    line_total=Decimal("40"),
                ),
                SaleItem(
                    sale_id=paid_sale.id,
                    product_id=2,
                    batch_id=2,
                    quantity=Decimal("3"),
                    unit_price=Decimal("20"),
                    line_total=Decimal("60"),
                ),
                SaleItem(
                    sale_id=credit_sale.id,
                    product_id=3,
                    batch_id=3,
                    quantity=Decimal("4"),
                    unit_price=Decimal("6.25"),
                    line_total=Decimal("25"),
                ),
                Payment(
                    sale_id=paid_sale.id,
                    amount=Decimal("20"),
                    payment_method="cash",
                ),
                Payment(
                    sale_id=paid_sale.id,
                    amount=Decimal("40"),
                    payment_method="card",
                ),
                SalesReturn(
                    sale_id=paid_sale.id,
                    return_date=today,
                    total_amount=Decimal("8"),
                    restock=False,
                ),
            ]
        )
        db.commit()

    response = client.get(
        "/api/v1/reports/sales-summary",
        params={
            "period": "custom",
            "start_date": today.isoformat(),
            "end_date": today.isoformat(),
        },
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["start_date"] == today.isoformat()
    assert body["end_date"] == today.isoformat()
    assert body["total_sales"] == 124.0
    assert body["total_invoices"] == 2
    assert body["total_quantity_sold"] == 9.0
    assert body["total_discount"] == 10.0
    assert body["total_gst"] == 9.0
    assert body["total_returns"] == 8.0
    assert body["net_sales"] == 116.0
    assert body["cash_sales"] == 20.0
    assert body["card_sales"] == 40.0
    assert body["upi_sales"] == 0.0
    assert body["credit_sales"] == 64.0
    assert len(body["items"]) == 1
    assert body["items"][0]["invoices"] == 2
    assert body["items"][0]["items_sold"] == 9.0


@pytest.mark.parametrize(
    ("params", "message"),
    [
        (
            {"period": "custom", "start_date": "2026-11-01"},
            "Both start_date and end_date are required together.",
        ),
        (
            {
                "period": "custom",
                "start_date": "2026-11-20",
                "end_date": "2026-11-01",
            },
            "start_date must be on or before end_date.",
        ),
        (
            {"period": "custom"},
            "Custom period requires start_date and end_date.",
        ),
    ],
)
def test_sales_summary_rejects_invalid_custom_ranges(report_client, params, message):
    client, _ = report_client

    response = client.get("/api/v1/reports/sales-summary", params=params)

    assert response.status_code == 422
    assert response.json()["detail"] == message
