from datetime import date
from decimal import Decimal
from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class Page(BaseModel, Generic[T]):
    items: list[T]
    total: int
    offset: int
    limit: int


class StockForecastItem(BaseModel):
    product_id: int
    product_name: str
    status: str
    current_stock: Decimal
    average_daily_sales: float | None
    forecast_7_days: float | None
    forecast_30_days: float | None
    estimated_stockout_date: date | None
    days_of_stock_remaining: float | None
    recommended_reorder_quantity: Decimal | None
    demand_trend: str
    confidence: float | None
    low_stock_prediction: bool | None
    forecast_method: str | None


class ExpiryRiskItem(BaseModel):
    product_id: int
    product_name: str
    batch_id: int
    batch_number: str
    expiry_date: date
    days_until_expiry: int
    quantity_on_hand: Decimal
    estimated_stock_value: Decimal
    risk: str
    slow_moving: bool
    recommendation: str


class ExpiryRiskSummary(BaseModel):
    expired_batches: int
    expiring_within_30_days: int
    expiring_within_60_days: int
    expiring_within_90_days: int
    estimated_expiry_stock_value: Decimal


class ExpiryRiskResponse(BaseModel):
    summary: ExpiryRiskSummary
    page: Page[ExpiryRiskItem]


class PurchaseRecommendationItem(BaseModel):
    product_id: int
    product_name: str
    current_stock: Decimal
    pending_purchase_quantity: Decimal
    average_daily_sales: float | None
    estimated_stock_coverage_days: float | None
    suggested_purchase_quantity: Decimal
    suggested_reorder_date: date | None
    supplier_id: int | None
    supplier_name: str | None
    recommendation_reason: str
    approval_required: bool = True


class SalesForecastItem(BaseModel):
    product_id: int
    product_name: str
    status: str
    forecast_7_days: float | None
    forecast_30_days: float | None
    average_daily_sales: float | None
    demand_trend: str
    confidence: float | None
    forecast_method: str | None
    seasonal_analysis_available: bool
    seasonal_peak_months: list[str] | None


class MonthlySalesTrend(BaseModel):
    month: date
    quantity: float
    sales_count: int
    growth_percent: float | None


class SalesForecastResponse(BaseModel):
    page: Page[SalesForecastItem]
    monthly_trend: list[MonthlySalesTrend]


class SlowMovingItem(BaseModel):
    product_id: int
    product_name: str
    current_stock: Decimal
    sales_quantity: Decimal
    active_sales_days: int
    observation_days: int
    stock_value_at_cost: Decimal
    status: str
    stock_holding_risk: bool
    dead_stock: bool
    potential_expiry_loss: Decimal
    recommendation_reason: str


class DashboardResponse(BaseModel):
    active_products: int
    low_stock_products: int
    predicted_stockouts_within_7_days: int
    expired_batches: int
    expiring_batches_within_30_days: int
    expiring_batches_within_60_days: int
    expiring_batches_within_90_days: int
    purchase_recommendations: int
    today_sales_count: int
    today_sales_total: Decimal
    month_sales_count: int
    month_sales_total: Decimal
    currency_note: str = "Amounts use stored sale totals; no currency conversion is applied."


class BusinessAssistantRequest(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class BusinessAssistantResponse(BaseModel):
    question: str
    intent: str
    answer: str
    data: dict[str, Any]
