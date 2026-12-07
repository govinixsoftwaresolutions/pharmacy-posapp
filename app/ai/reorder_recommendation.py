from datetime import date, timedelta
from decimal import Decimal


def calculate_reorder_quantity(
    *,
    average_daily_demand: float,
    current_stock: Decimal,
    pending_quantity: Decimal = Decimal("0"),
    safety_stock_days: int = 7,
    target_coverage_days: int = 30,
) -> Decimal:
    target = Decimal(str(max(average_daily_demand, 0))) * Decimal(
        target_coverage_days + safety_stock_days
    )
    available = current_stock + pending_quantity
    return max(Decimal("0"), target - available).quantize(Decimal("0.001"))


def estimate_reorder_date(
    *,
    average_daily_demand: float,
    current_stock: Decimal,
    pending_quantity: Decimal = Decimal("0"),
    safety_stock_days: int = 7,
    today: date | None = None,
) -> date | None:
    if average_daily_demand <= 0:
        return None
    coverage_days = float(current_stock + pending_quantity) / average_daily_demand
    days_until_reorder = max(0, int(coverage_days - safety_stock_days))
    return (today or date.today()) + timedelta(days=days_until_reorder)
