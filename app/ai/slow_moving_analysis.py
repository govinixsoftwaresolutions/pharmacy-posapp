from decimal import Decimal


def analyze_movement(
    *,
    current_stock: Decimal,
    sales_quantity: Decimal,
    active_sales_days: int,
    observation_days: int,
    non_moving_days: int = 90,
    slow_sales_days: int = 5,
) -> dict:
    if current_stock <= 0:
        status = "no_stock"
        reason = "There is no current stock to assess for holding risk."
    elif observation_days < non_moving_days:
        status = "insufficient_data"
        reason = (
            f"Only {observation_days} days of product history are available; "
            f"{non_moving_days} days are required."
        )
    elif sales_quantity <= 0 or active_sales_days == 0:
        status = "non_moving"
        reason = f"No sales were recorded in the {observation_days}-day observation period."
    elif active_sales_days <= slow_sales_days:
        status = "slow_moving"
        reason = (
            f"Sales occurred on only {active_sales_days} days in the "
            f"{observation_days}-day observation period."
        )
    else:
        status = "normal"
        reason = "Sales frequency does not meet the slow-moving threshold."
    return {
        "status": status,
        "reason": reason,
        "stock_holding_risk": status in {"non_moving", "slow_moving"},
        "dead_stock": status == "non_moving"
        and observation_days >= non_moving_days
        and current_stock > 0,
    }
