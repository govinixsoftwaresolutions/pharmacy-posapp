from datetime import date
from decimal import Decimal


def classify_expiry(*, expiry_date: date, today: date | None = None) -> dict:
    today = today or date.today()
    days_until_expiry = (expiry_date - today).days
    if days_until_expiry <= 0:
        risk = "expired"
        recommendation = "Remove from sale and follow applicable disposal procedures."
    elif days_until_expiry <= 30:
        risk = "high"
        recommendation = "Prioritize review and follow approved near-expiry handling policy."
    elif days_until_expiry <= 60:
        risk = "medium"
        recommendation = "Monitor closely and review demand and supplier return options."
    elif days_until_expiry <= 90:
        risk = "low"
        recommendation = "Include in routine expiry monitoring."
    else:
        risk = "none"
        recommendation = "No immediate expiry action is indicated."
    return {
        "days_until_expiry": days_until_expiry,
        "risk": risk,
        "recommendation": recommendation,
    }


def estimated_expiry_value(quantity: Decimal, unit_cost: Decimal) -> Decimal:
    return (quantity * unit_cost).quantize(Decimal("0.01"))
