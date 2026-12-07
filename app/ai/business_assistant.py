from datetime import date
from decimal import Decimal


def identify_intent(question: str) -> str:
    normalized = question.casefold()
    if "today" in normalized and "sales" in normalized:
        return "today_sales"
    if "month" in normalized and "sales" in normalized:
        return "month_sales"
    if any(word in normalized for word in ("expir", "batch")):
        return "expiry_risk"
    if any(word in normalized for word in ("purchase", "reorder", "buy")):
        return "purchase_recommendations"
    if any(word in normalized for word in ("slow", "non-moving", "non moving", "dead stock")):
        return "slow_moving"
    if any(word in normalized for word in ("top-selling", "top selling", "best-selling", "best selling")):
        return "top_selling"
    if any(word in normalized for word in ("run out", "stock-out", "stockout")):
        return "stockout"
    if any(word in normalized for word in ("low stock", "low in stock")):
        return "low_stock"
    if "sales" in normalized:
        return "sales_summary"
    return "unsupported"


def format_sales_summary(*, amount: Decimal, count: int, period: str) -> str:
    return f"{period}: {count} completed sales totaling {amount:.2f}."


def month_start(today: date) -> date:
    return today.replace(day=1)
