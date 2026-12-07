from datetime import date, timedelta
from decimal import Decimal
from math import ceil, sqrt


def forecast_inventory(
    *,
    product_id: int,
    product_name: str,
    current_stock: Decimal,
    daily_sales: list[float],
    active_sales_days: int,
    minimum_active_sales_days: int = 3,
    reorder_level: Decimal = Decimal("0"),
    safety_stock_days: int = 7,
    target_coverage_days: int = 30,
) -> dict:
    if active_sales_days < minimum_active_sales_days or not daily_sales:
        return {
            "product_id": product_id,
            "product_name": product_name,
            "status": "insufficient_data",
            "average_daily_sales": None,
            "forecast_7_days": None,
            "forecast_30_days": None,
            "estimated_stockout_date": None,
            "days_of_stock_remaining": None,
            "recommended_reorder_quantity": None,
            "demand_trend": "unknown",
            "confidence": None,
            "low_stock_prediction": current_stock <= reorder_level,
            "forecast_method": None,
        }

    observations = [max(float(value), 0.0) for value in daily_sales]
    moving_average = sum(observations[-28:]) / min(len(observations), 28)
    if len(observations) >= 28 and active_sales_days >= 14:
        level = observations[0]
        for value in observations[1:]:
            level = 0.3 * value + 0.7 * level
        daily_rate = (moving_average + level) / 2
        method = "exponential_smoothing"
    else:
        daily_rate = moving_average
        method = "moving_average"

    recent = observations[-14:]
    previous = observations[-28:-14]
    recent_rate = sum(recent) / len(recent) if recent else 0
    previous_rate = sum(previous) / len(previous) if previous else 0
    if previous_rate == 0:
        trend = "increasing" if recent_rate > 0 else "stable"
    elif recent_rate > previous_rate * 1.1:
        trend = "increasing"
    elif recent_rate < previous_rate * 0.9:
        trend = "decreasing"
    else:
        trend = "stable"

    variance = sum((value - moving_average) ** 2 for value in observations) / len(
        observations
    )
    coefficient = sqrt(variance) / moving_average if moving_average > 0 else 0
    confidence = max(0.1, min(0.95, 0.85 - min(coefficient, 2) * 0.25))
    confidence *= min(1.0, active_sales_days / 14)

    days_remaining = (
        float(current_stock) / daily_rate if daily_rate > 0 else None
    )
    stockout_date = (
        date.today() + timedelta(days=ceil(days_remaining))
        if days_remaining is not None
        else None
    )
    target_stock = Decimal(
        str(daily_rate * (target_coverage_days + safety_stock_days))
    )
    reorder_quantity = max(
        Decimal("0"), target_stock - current_stock
    ).quantize(Decimal("0.001"))
    low_stock = (
        current_stock <= reorder_level
        or (days_remaining is not None and days_remaining <= 7)
    )

    return {
        "product_id": product_id,
        "product_name": product_name,
        "status": "available",
        "average_daily_sales": round(daily_rate, 3),
        "forecast_7_days": round(daily_rate * 7, 3),
        "forecast_30_days": round(daily_rate * 30, 3),
        "estimated_stockout_date": stockout_date,
        "days_of_stock_remaining": (
            round(days_remaining, 1) if days_remaining is not None else None
        ),
        "recommended_reorder_quantity": reorder_quantity,
        "demand_trend": trend,
        "confidence": round(confidence, 2),
        "low_stock_prediction": low_stock,
        "forecast_method": method,
    }
