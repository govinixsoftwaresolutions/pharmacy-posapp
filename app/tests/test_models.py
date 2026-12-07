from datetime import date
from decimal import Decimal

from sqlalchemy import create_engine, inspect
from sqlalchemy.orm import configure_mappers

from app.models import Base
from app.models.sales import Sale


EXPECTED_TABLES = {
    "accounts",
    "auth_sessions",
    "attendance",
    "attendance_corrections",
    "attendance_logs",
    "brands",
    "cash_transactions",
    "categories",
    "company_profiles",
    "customers",
    "departments",
    "designations",
    "doctors",
    "employee_leaves",
    "employee_shifts",
    "employees",
    "financial_accounts",
    "generic_names",
    "gst_rates",
    "hsn_codes",
    "journal_entries",
    "journal_entry_lines",
    "leave_balances",
    "leave_types",
    "leave_approval_history",
    "loyalty_settings",
    "loyalty_transactions",
    "manufacturers",
    "medicine_batches",
    "opening_stocks",
    "payments",
    "permissions",
    "prescription_audit_logs",
    "prescription_dispensing_records",
    "prescription_documents",
    "prescription_items",
    "prescription_repeat_records",
    "prescription_status_history",
    "prescriptions",
    "products",
    "product_barcodes",
    "product_images",
    "purchase_items",
    "purchases",
    "roles",
    "role_permissions",
    "sale_items",
    "sale_item_taxes",
    "sales",
    "sales_return_items",
    "sales_returns",
    "shift_breaks",
    "shifts",
    "stock_transactions",
    "suppliers",
    "units",
    "users",
    "warehouses",
    "warehouse_racks",
    "warehouse_shelves",
    "warehouse_stock",
    "stock_locations",
    "warehouse_user_access",
    "stock_transfers",
    "stock_transfer_items",
    "stock_transfer_receipts",
    "stock_transfer_receipt_items",
    "stock_audits",
    "stock_audit_items",
    "damaged_stock",
    "damaged_stock_items",
    "stock_returns",
    "stock_return_items",
    "inventory_alert_settings",
    "inventory_alert_logs",
    "inventory_reorder_settings",
    "inventory_forecasts",
    "reorder_suggestions",
}


def test_all_pharmacy_tables_are_registered_and_createable():
    assert set(Base.metadata.tables) == EXPECTED_TABLES

    configure_mappers()
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)

    assert set(inspect(engine).get_table_names()) == EXPECTED_TABLES


def test_sale_unpaid_balance_treats_null_paid_amount_as_zero():
    sale = Sale(
        sale_number="NULL-PAID-AMOUNT",
        warehouse_id=1,
        sale_date=date.today(),
        status="completed",
        total_amount=Decimal("10.00"),
        amount_paid=None,
        payment_mode="CASH",
    )

    assert sale.paid_amount == Decimal("0.00")
    assert sale.balance_amount == Decimal("10.00")
    assert sale.unpaid_balance == Decimal("10.00")
    assert sale.payment_status == "UNPAID"
