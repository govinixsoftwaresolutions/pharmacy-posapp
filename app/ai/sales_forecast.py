from calendar import month_name
from datetime import date, timedelta

from app.ai.inventory_forecast import forecast_inventory


def forecast_sales(
    *,
    product_id: int,
    product_name: str,
    daily_units: list[float],
    active_sales_days: int,
    minimum_active_sales_days: int = 3,
) -> dict:
    result = forecast_inventory(
        product_id=product_id,
        product_name=product_name,
        current_stock=0,
        daily_sales=daily_units,
        active_sales_days=active_sales_days,
        minimum_active_sales_days=minimum_active_sales_days,
    )
    return {
        "product_id": result["product_id"],
        "product_name": result["product_name"],
        "status": result["status"],
        "forecast_7_days": result["forecast_7_days"],
        "forecast_30_days": result["forecast_30_days"],
        "average_daily_sales": result["average_daily_sales"],
        "demand_trend": result["demand_trend"],
        "confidence": result["confidence"],
        "forecast_method": result["forecast_method"],
    }


def analyze_seasonality(
    monthly_demand: dict[date, float], *, today: date | None = None
) -> dict:
    current = (today or date.today()).replace(day=1)
    months = [current]
    for _ in range(23):
        months.append((months[-1] - timedelta(days=1)).replace(day=1))
    months.reverse()

    values = [monthly_demand.get(month, 0.0) for month in months]
    active_months = sum(value > 0 for value in values)
    if active_months < 18 or len({month.year for month in months}) < 2:
        return {"available": False, "peak_months": None}

    overall_average = sum(values) / len(values)
    month_averages = {
        month: sum(
            value
            for value, period in zip(values, months)
            if period.month == month
        )
        / sum(period.month == month for period in months)
        for month in range(1, 13)
    }
    peaks = [
        month_name[month]
        for month, average in month_averages.items()
        if overall_average > 0 and average >= overall_average * 1.25
    ]
    return {"available": True, "peak_months": peaks}
