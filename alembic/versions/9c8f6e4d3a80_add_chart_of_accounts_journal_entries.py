"""Add chart of accounts and journal entries tables

Revision ID: 9c8f6e4d3a80
Revises: b6c4a172d950
Create Date: 2026-11-11
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "9c8f6e4d3a80"
down_revision: Union[str, Sequence[str], None] = "b6c4a172d950"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "accounts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_code", sa.String(length=50), nullable=False),
        sa.Column("account_name", sa.String(length=200), nullable=False),
        sa.Column("account_type", sa.String(length=20), nullable=False),
        sa.Column("parent_account_id", sa.Integer(), nullable=True),
        sa.Column("normal_balance", sa.String(length=10), nullable=False),
        sa.Column(
            "opening_balance",
            sa.Numeric(precision=14, scale=2),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "is_system_account",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["parent_account_id"], ["accounts.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("account_code", name="uq_accounts_account_code"),
    )
    op.create_index(op.f("ix_accounts_account_code"), "accounts", ["account_code"], unique=True)
    op.create_index(op.f("ix_accounts_account_name"), "accounts", ["account_name"], unique=False)
    op.create_index(op.f("ix_accounts_parent_account_id"), "accounts", ["parent_account_id"], unique=False)
    op.create_check_constraint(
        "ck_accounts_account_type",
        "accounts",
        "account_type IN ('ASSET', 'LIABILITY', 'EQUITY', 'INCOME', 'EXPENSE')",
    )
    op.create_check_constraint(
        "ck_accounts_normal_balance",
        "accounts",
        "normal_balance IN ('DEBIT', 'CREDIT')",
    )

    op.create_table(
        "journal_entries",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("journal_number", sa.String(length=50), nullable=False),
        sa.Column("transaction_date", sa.Date(), nullable=False),
        sa.Column("reference_type", sa.String(length=50), nullable=True),
        sa.Column("reference_id", sa.Integer(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "status",
            sa.String(length=20),
            server_default="draft",
            nullable=False,
        ),
        sa.Column(
            "total_debit",
            sa.Numeric(precision=14, scale=2),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "total_credit",
            sa.Numeric(precision=14, scale=2),
            server_default="0",
            nullable=False,
        ),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("approved_by", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("journal_number", name="uq_journal_entries_journal_number"),
    )
    op.create_index(op.f("ix_journal_entries_journal_number"), "journal_entries", ["journal_number"], unique=True)
    op.create_index(op.f("ix_journal_entries_transaction_date"), "journal_entries", ["transaction_date"], unique=False)
    op.create_index(op.f("ix_journal_entries_reference_id"), "journal_entries", ["reference_id"], unique=False)
    op.create_index(op.f("ix_journal_entries_created_by"), "journal_entries", ["created_by"], unique=False)
    op.create_index(op.f("ix_journal_entries_approved_by"), "journal_entries", ["approved_by"], unique=False)
    op.create_check_constraint(
        "ck_journal_entries_status",
        "journal_entries",
        "status IN ('draft', 'posted', 'reversed')",
    )

    op.create_table(
        "journal_entry_lines",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("journal_entry_id", sa.Integer(), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column(
            "debit_amount",
            sa.Numeric(precision=14, scale=2),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "credit_amount",
            sa.Numeric(precision=14, scale=2),
            server_default="0",
            nullable=False,
        ),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("customer_id", sa.Integer(), nullable=True),
        sa.Column("supplier_id", sa.Integer(), nullable=True),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["journal_entry_id"], ["journal_entries.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_journal_entry_lines_journal_entry_id"), "journal_entry_lines", ["journal_entry_id"], unique=False)
    op.create_index(op.f("ix_journal_entry_lines_account_id"), "journal_entry_lines", ["account_id"], unique=False)
    op.create_index(op.f("ix_journal_entry_lines_customer_id"), "journal_entry_lines", ["customer_id"], unique=False)
    op.create_index(op.f("ix_journal_entry_lines_supplier_id"), "journal_entry_lines", ["supplier_id"], unique=False)
    op.create_check_constraint(
        "ck_journal_entry_line_single_side",
        "journal_entry_lines",
        "(debit_amount > 0 AND credit_amount = 0) OR (debit_amount = 0 AND credit_amount > 0)",
    )
    op.create_check_constraint(
        "ck_journal_entry_line_debit_nonnegative",
        "journal_entry_lines",
        "debit_amount >= 0",
    )
    op.create_check_constraint(
        "ck_journal_entry_line_credit_nonnegative",
        "journal_entry_lines",
        "credit_amount >= 0",
    )

    op.create_table(
        "financial_accounts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("account_name", sa.String(length=200), nullable=False),
        sa.Column("account_type", sa.String(length=20), nullable=False),
        sa.Column("bank_name", sa.String(length=200), nullable=True),
        sa.Column("branch_name", sa.String(length=200), nullable=True),
        sa.Column("account_number", sa.String(length=100), nullable=True),
        sa.Column(
            "current_balance",
            sa.Numeric(precision=14, scale=2),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "currency",
            sa.String(length=10),
            server_default="INR",
            nullable=False,
        ),
        sa.Column(
            "is_active",
            sa.Boolean(),
            server_default=sa.text("true"),
            nullable=False,
        ),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_financial_accounts_account_name"), "financial_accounts", ["account_name"], unique=False)
    op.create_index(op.f("ix_financial_accounts_account_type"), "financial_accounts", ["account_type"], unique=False)
    op.create_check_constraint(
        "ck_financial_accounts_type",
        "financial_accounts",
        "account_type IN ('BANK', 'UPI', 'CARD', 'CASH', 'OTHER')",
    )

    op.create_table(
        "cash_transactions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("transaction_number", sa.String(length=50), nullable=False),
        sa.Column("transaction_date", sa.Date(), nullable=False),
        sa.Column("transaction_type", sa.String(length=30), nullable=False),
        sa.Column("account_id", sa.Integer(), nullable=False),
        sa.Column("reference_type", sa.String(length=50), nullable=True),
        sa.Column("reference_id", sa.Integer(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "debit_amount",
            sa.Numeric(precision=14, scale=2),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "credit_amount",
            sa.Numeric(precision=14, scale=2),
            server_default="0",
            nullable=False,
        ),
        sa.Column(
            "balance_after",
            sa.Numeric(precision=14, scale=2),
            server_default="0",
            nullable=False,
        ),
        sa.Column("payment_method", sa.String(length=30), nullable=True),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["account_id"], ["accounts.id"], ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("transaction_number", name="uq_cash_transactions_transaction_number"),
    )
    op.create_index(op.f("ix_cash_transactions_transaction_number"), "cash_transactions", ["transaction_number"], unique=True)
    op.create_index(op.f("ix_cash_transactions_transaction_date"), "cash_transactions", ["transaction_date"], unique=False)
    op.create_index(op.f("ix_cash_transactions_account_id"), "cash_transactions", ["account_id"], unique=False)
    op.create_index(op.f("ix_cash_transactions_reference_id"), "cash_transactions", ["reference_id"], unique=False)
    op.create_index(op.f("ix_cash_transactions_created_by"), "cash_transactions", ["created_by"], unique=False)
    op.create_check_constraint(
        "ck_cash_transaction_type",
        "cash_transactions",
        "transaction_type IN ('opening', 'sale', 'receipt', 'purchase', 'payment', 'expense', 'refund', 'deposit', 'withdrawal', 'adjustment', 'journal')",
    )
    op.create_check_constraint(
        "ck_cash_transaction_debit_nonnegative",
        "cash_transactions",
        "debit_amount >= 0",
    )
    op.create_check_constraint(
        "ck_cash_transaction_credit_nonnegative",
        "cash_transactions",
        "credit_amount >= 0",
    )

    op.execute(
        """
        INSERT INTO accounts (account_code, account_name, account_type, normal_balance, opening_balance, is_system_account, is_active)
        VALUES
            ('1001', 'Cash in Hand', 'ASSET', 'DEBIT', 0, true, true),
            ('1002', 'Bank Account', 'ASSET', 'DEBIT', 0, true, true),
            ('1003', 'UPI Clearing', 'ASSET', 'DEBIT', 0, true, true),
            ('1101', 'Customer Receivables', 'ASSET', 'DEBIT', 0, true, true),
            ('1201', 'Inventory', 'ASSET', 'DEBIT', 0, true, true),
            ('2001', 'Supplier Payables', 'LIABILITY', 'CREDIT', 0, true, true),
            ('2002', 'GST Payable', 'LIABILITY', 'CREDIT', 0, true, true),
            ('2003', 'Other Liabilities', 'LIABILITY', 'CREDIT', 0, true, true),
            ('3001', 'Owner Capital', 'EQUITY', 'CREDIT', 0, true, true),
            ('3002', 'Retained Earnings', 'EQUITY', 'CREDIT', 0, true, true),
            ('4001', 'Medicine Sales', 'INCOME', 'CREDIT', 0, true, true),
            ('4002', 'Other Sales', 'INCOME', 'CREDIT', 0, true, true),
            ('4003', 'Sales Discounts', 'INCOME', 'DEBIT', 0, true, true),
            ('5001', 'Purchase Expenses', 'EXPENSE', 'DEBIT', 0, true, true),
            ('5002', 'Rent', 'EXPENSE', 'DEBIT', 0, true, true),
            ('5003', 'Electricity', 'EXPENSE', 'DEBIT', 0, true, true),
            ('5004', 'Salary', 'EXPENSE', 'DEBIT', 0, true, true),
            ('5005', 'Transport', 'EXPENSE', 'DEBIT', 0, true, true),
            ('5006', 'Internet', 'EXPENSE', 'DEBIT', 0, true, true),
            ('5007', 'Maintenance', 'EXPENSE', 'DEBIT', 0, true, true),
            ('5008', 'Other Expenses', 'EXPENSE', 'DEBIT', 0, true, true)
        ON CONFLICT (account_code) DO NOTHING
        """
    )


def downgrade() -> None:
    op.drop_table("cash_transactions")
    op.drop_table("financial_accounts")
    op.drop_table("journal_entry_lines")
    op.drop_table("journal_entries")
    op.drop_table("accounts")
