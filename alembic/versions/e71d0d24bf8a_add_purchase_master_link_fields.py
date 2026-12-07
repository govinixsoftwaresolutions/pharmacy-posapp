"""Add purchase tax, free quantity, and batch MRP fields.

Revision ID: e71d0d24bf8a
Revises: a4c92f71b603
Create Date: 2026-07-14
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "e71d0d24bf8a"
down_revision: Union[str, Sequence[str], None] = "a4c92f71b603"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "purchases",
        sa.Column("discount_amount", sa.Numeric(12, 2), server_default="0", nullable=False),
    )
    op.add_column(
        "purchases",
        sa.Column("is_interstate", sa.Boolean(), server_default=sa.false(), nullable=False),
    )
    op.create_check_constraint(
        "ck_purchase_discount_nonnegative",
        "purchases",
        "discount_amount >= 0",
    )

    op.add_column(
        "purchase_items",
        sa.Column("free_quantity", sa.Numeric(12, 3), server_default="0", nullable=False),
    )
    op.add_column(
        "purchase_items",
        sa.Column("mrp", sa.Numeric(12, 2), nullable=True),
    )
    op.add_column(
        "purchase_items",
        sa.Column("discount_amount", sa.Numeric(12, 2), server_default="0", nullable=False),
    )
    op.add_column(
        "purchase_items",
        sa.Column("gst_rate_id", sa.Integer(), nullable=True),
    )
    op.create_foreign_key(
        "fk_purchase_items_gst_rate_id_gst_rates",
        "purchase_items",
        "gst_rates",
        ["gst_rate_id"],
        ["id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_purchase_items_gst_rate_id", "purchase_items", ["gst_rate_id"]
    )
    op.add_column(
        "purchase_items",
        sa.Column("taxable_amount", sa.Numeric(12, 2), server_default="0", nullable=False),
    )
    op.add_column(
        "purchase_items",
        sa.Column("cgst_amount", sa.Numeric(12, 2), server_default="0", nullable=False),
    )
    op.add_column(
        "purchase_items",
        sa.Column("sgst_amount", sa.Numeric(12, 2), server_default="0", nullable=False),
    )
    op.add_column(
        "purchase_items",
        sa.Column("igst_amount", sa.Numeric(12, 2), server_default="0", nullable=False),
    )
    op.create_check_constraint(
        "ck_purchase_item_free_quantity_nonnegative",
        "purchase_items",
        "free_quantity >= 0",
    )
    op.create_check_constraint(
        "ck_purchase_item_discount_nonnegative",
        "purchase_items",
        "discount_amount >= 0",
    )
    op.create_check_constraint(
        "ck_purchase_item_taxable_nonnegative",
        "purchase_items",
        "taxable_amount >= 0",
    )
    op.create_check_constraint(
        "ck_purchase_item_cgst_nonnegative", "purchase_items", "cgst_amount >= 0"
    )
    op.create_check_constraint(
        "ck_purchase_item_sgst_nonnegative", "purchase_items", "sgst_amount >= 0"
    )
    op.create_check_constraint(
        "ck_purchase_item_igst_nonnegative", "purchase_items", "igst_amount >= 0"
    )
    op.execute(
        """
        UPDATE purchase_items
        SET mrp = products.mrp,
            taxable_amount = purchase_items.line_total
        FROM products
        WHERE products.id = purchase_items.product_id
        """
    )

    op.add_column(
        "medicine_batches",
        sa.Column("mrp", sa.Numeric(12, 2), server_default="0", nullable=False),
    )
    op.create_check_constraint(
        "ck_batch_mrp_nonnegative", "medicine_batches", "mrp >= 0"
    )
    op.execute(
        """
        UPDATE medicine_batches
        SET mrp = products.mrp
        FROM products
        WHERE products.id = medicine_batches.product_id
        """
    )


def downgrade() -> None:
    op.drop_constraint("ck_batch_mrp_nonnegative", "medicine_batches", type_="check")
    op.drop_column("medicine_batches", "mrp")
    op.drop_constraint(
        "ck_purchase_item_igst_nonnegative", "purchase_items", type_="check"
    )
    op.drop_constraint(
        "ck_purchase_item_sgst_nonnegative", "purchase_items", type_="check"
    )
    op.drop_constraint(
        "ck_purchase_item_cgst_nonnegative", "purchase_items", type_="check"
    )
    op.drop_constraint(
        "ck_purchase_item_taxable_nonnegative", "purchase_items", type_="check"
    )
    op.drop_constraint(
        "ck_purchase_item_discount_nonnegative", "purchase_items", type_="check"
    )
    op.drop_constraint(
        "ck_purchase_item_free_quantity_nonnegative", "purchase_items", type_="check"
    )
    op.drop_column("purchase_items", "igst_amount")
    op.drop_column("purchase_items", "sgst_amount")
    op.drop_column("purchase_items", "cgst_amount")
    op.drop_column("purchase_items", "taxable_amount")
    op.drop_index("ix_purchase_items_gst_rate_id", table_name="purchase_items")
    op.drop_constraint(
        "fk_purchase_items_gst_rate_id_gst_rates",
        "purchase_items",
        type_="foreignkey",
    )
    op.drop_column("purchase_items", "gst_rate_id")
    op.drop_column("purchase_items", "discount_amount")
    op.drop_column("purchase_items", "mrp")
    op.drop_column("purchase_items", "free_quantity")
    op.drop_constraint(
        "ck_purchase_discount_nonnegative", "purchases", type_="check"
    )
    op.drop_column("purchases", "is_interstate")
    op.drop_column("purchases", "discount_amount")
