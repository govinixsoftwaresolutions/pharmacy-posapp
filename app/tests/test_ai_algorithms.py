from datetime import date, timedelta
from decimal import Decimal

from app.ai.business_assistant import identify_intent
from app.ai.expiry_prediction import classify_expiry
from app.ai.inventory_forecast import forecast_inventory
from app.ai.reorder_recommendation import calculate_reorder_quantity
from app.ai.slow_moving_analysis import analyze_movement
from app.ai.sales_forecast import analyze_seasonality


def test_inventory_forecast_reports_insufficient_history_without_predictions():
    result = forecast_inventory(
        product_id=1,
        product_name="Sample",
        current_stock=Decimal("10"),
        daily_sales=[1.0, 0.0, 1.0],
        active_sales_days=2,
    )

    assert result["status"] == "insufficient_data"
    assert result["forecast_7_days"] is None
    assert result["estimated_stockout_date"] is None


def test_inventory_forecast_uses_observed_sales_and_returns_stock_metrics():
    result = forecast_inventory(
        product_id=1,
        product_name="Sample",
        current_stock=Decimal("10"),
        daily_sales=[1.0] * 28,
        active_sales_days=28,
    )

    assert result["status"] == "available"
    assert result["forecast_method"] == "exponential_smoothing"
    assert result["average_daily_sales"] == 1
    assert result["forecast_7_days"] == 7
    assert result["forecast_30_days"] == 30
    assert result["days_of_stock_remaining"] == 10
    assert result["recommended_reorder_quantity"] == Decimal("27.000")
    assert result["low_stock_prediction"] is False


def test_reorder_quantity_subtracts_current_and_pending_stock():
    assert calculate_reorder_quantity(
        average_daily_demand=2,
        current_stock=Decimal("30"),
        pending_quantity=Decimal("10"),
        safety_stock_days=5,
        target_coverage_days=20,
    ) == Decimal("10.000")


def test_expiry_classifier_never_recommends_selling_expired_or_expiring_today():
    today = date.today()
    expired = classify_expiry(expiry_date=today - timedelta(days=1), today=today)
    today_expiry = classify_expiry(expiry_date=today, today=today)
    within_30 = classify_expiry(
        expiry_date=today + timedelta(days=30), today=today
    )

    assert expired["risk"] == "expired"
    assert "Remove from sale" in expired["recommendation"]
    assert today_expiry["risk"] == "expired"
    assert within_30["risk"] == "high"


def test_slow_movement_distinguishes_dead_stock_and_recent_sales():
    dead_stock = analyze_movement(
        current_stock=Decimal("5"),
        sales_quantity=Decimal("0"),
        active_sales_days=0,
        observation_days=90,
    )
    slow_stock = analyze_movement(
        current_stock=Decimal("5"),
        sales_quantity=Decimal("2"),
        active_sales_days=2,
        observation_days=90,
    )

    assert dead_stock["status"] == "non_moving"
    assert dead_stock["stock_holding_risk"] is True
    assert slow_stock["status"] == "slow_moving"
    assert slow_stock["dead_stock"] is False


def test_slow_movement_does_not_classify_new_product_as_dead_stock():
    result = analyze_movement(
        current_stock=Decimal("5"),
        sales_quantity=Decimal("0"),
        active_sales_days=0,
        observation_days=14,
    )
    assert result["status"] == "insufficient_data"
    assert result["dead_stock"] is False


def test_seasonality_requires_sufficient_observed_months():
    today = date(2026, 12, 15)
    sparse_history = {}
    seasonal_history = {}
    month = today.replace(day=1)
    for index in range(24):
        seasonal_history[month] = 30.0 if month.month == 6 else 10.0
        if index < 17:
            sparse_history[month] = 10.0
        month = (month - timedelta(days=1)).replace(day=1)
    assert analyze_seasonality(sparse_history, today=today)["available"] is False
    result = analyze_seasonality(seasonal_history, today=today)
    assert result["available"] is True
    assert "June" in result["peak_months"]


def test_business_assistant_intent_is_deterministic():
    assert identify_intent("Which batches are expiring?") == "expiry_risk"
    assert identify_intent("What were today's sales?") == "today_sales"
    assert identify_intent("Which medicines should I purchase?") == "purchase_recommendations"
