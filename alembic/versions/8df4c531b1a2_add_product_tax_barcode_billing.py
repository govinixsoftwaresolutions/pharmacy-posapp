"""add product classification, barcode, images and invoice tax snapshots

Revision ID: 8df4c531b1a2
Revises: 6b2d6b789a89
Create Date: 2026-11-07
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "8df4c531b1a2"
down_revision: Union[str, Sequence[str], None] = "6b2d6b789a89"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "manufacturers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_manufacturers_name", "manufacturers", ["name"], unique=True)
    op.create_table(
        "brands",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_brands_name", "brands", ["name"], unique=True)
    op.create_table(
        "generic_names",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(200), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_generic_names_name", "generic_names", ["name"], unique=True)
    op.create_table(
        "units",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("name", sa.String(32), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    op.create_index("ix_units_name", "units", ["name"], unique=True)
    op.create_table(
        "gst_rates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("rate", sa.Numeric(5, 2), nullable=False, unique=True),
        sa.Column("cgst_percentage", sa.Numeric(5, 2), nullable=False),
        sa.Column("sgst_percentage", sa.Numeric(5, 2), nullable=False),
        sa.Column("igst_percentage", sa.Numeric(5, 2), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
    )
    gst_rate_seed = sa.table(
        "gst_rates",
        sa.column("rate", sa.Numeric(5, 2)),
        sa.column("cgst_percentage", sa.Numeric(5, 2)),
        sa.column("sgst_percentage", sa.Numeric(5, 2)),
        sa.column("igst_percentage", sa.Numeric(5, 2)),
        sa.column("is_active", sa.Boolean()),
    )
    op.bulk_insert(
        gst_rate_seed,
        [
            {"rate": rate, "cgst_percentage": rate / 2, "sgst_percentage": rate / 2, "igst_percentage": rate, "is_active": True}
            for rate in (0, 5, 12, 18, 28)
        ],
    )
    op.create_table(
        "hsn_codes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("code", sa.String(8), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("gst_rate_id", sa.Integer(), nullable=False),
        sa.Column("cgst_percentage", sa.Numeric(5, 2), nullable=False),
        sa.Column("sgst_percentage", sa.Numeric(5, 2), nullable=False),
        sa.Column("igst_percentage", sa.Numeric(5, 2), nullable=False),
        sa.Column("is_active", sa.Boolean(), server_default=sa.true(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["gst_rate_id"], ["gst_rates.id"], ondelete="RESTRICT"),
    )
    op.create_index("ix_hsn_codes_code", "hsn_codes", ["code"], unique=True)
    op.create_index("ix_hsn_codes_gst_rate_id", "hsn_codes", ["gst_rate_id"])

    op.add_column("products", sa.Column("brand_id", sa.Integer(), nullable=True))
    op.add_column("products", sa.Column("generic_name_id", sa.Integer(), nullable=True))
    op.add_column("products", sa.Column("manufacturer_id", sa.Integer(), nullable=True))
    op.add_column("products", sa.Column("unit_id", sa.Integer(), nullable=True))
    op.add_column("products", sa.Column("dosage_form", sa.String(80), nullable=True))
    op.add_column("products", sa.Column("strength", sa.String(80), nullable=True))
    op.add_column("products", sa.Column("hsn_code_id", sa.Integer(), nullable=True))
    op.add_column("products", sa.Column("gst_rate_id", sa.Integer(), nullable=True))
    op.add_column("products", sa.Column("gst_percentage", sa.Numeric(5, 2), server_default="0", nullable=False))
    op.add_column("products", sa.Column("mrp", sa.Numeric(12, 2), server_default="0", nullable=False))
    op.add_column("products", sa.Column("purchase_price", sa.Numeric(12, 2), server_default="0", nullable=False))
    op.add_column("products", sa.Column("selling_price", sa.Numeric(12, 2), server_default="0", nullable=False))
    op.add_column("products", sa.Column("minimum_stock", sa.Numeric(12, 3), server_default="0", nullable=False))
    op.add_column("products", sa.Column("product_image_path", sa.String(500), nullable=True))
    for column, target in (
        ("brand_id", "brands.id"),
        ("generic_name_id", "generic_names.id"),
        ("manufacturer_id", "manufacturers.id"),
        ("unit_id", "units.id"),
        ("hsn_code_id", "hsn_codes.id"),
        ("gst_rate_id", "gst_rates.id"),
    ):
        op.create_foreign_key(f"fk_products_{column}", "products", target.split(".")[0], [column], ["id"], ondelete="SET NULL")
        op.create_index(f"ix_products_{column}", "products", [column])

    op.create_table(
        "product_barcodes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("barcode", sa.String(64), nullable=False),
        sa.Column("symbology", sa.String(16), server_default="CODE128", nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_product_barcodes_product_id", "product_barcodes", ["product_id"], unique=True)
    op.create_index("ix_product_barcodes_barcode", "product_barcodes", ["barcode"], unique=True)
    op.create_table(
        "product_images",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("product_id", sa.Integer(), nullable=False),
        sa.Column("image_path", sa.String(500), nullable=False),
        sa.Column("thumbnail_path", sa.String(500), nullable=False),
        sa.Column("content_type", sa.String(100), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["product_id"], ["products.id"], ondelete="CASCADE"),
        sa.UniqueConstraint("product_id", name="uq_product_images_product_id"),
    )
    op.create_index("ix_product_images_product_id", "product_images", ["product_id"])

    for name, type_, default in (
        ("taxable_amount", sa.Numeric(12, 2), "0"),
        ("cgst_amount", sa.Numeric(12, 2), "0"),
        ("sgst_amount", sa.Numeric(12, 2), "0"),
        ("igst_amount", sa.Numeric(12, 2), "0"),
        ("round_off", sa.Numeric(12, 2), "0"),
        ("is_interstate", sa.Boolean(), "false"),
        ("prices_include_tax", sa.Boolean(), "false"),
    ):
        op.add_column("sales", sa.Column(name, type_, server_default=default, nullable=False))
    for name in ("discount_amount", "taxable_amount", "tax_amount"):
        op.add_column("sale_items", sa.Column(name, sa.Numeric(12, 2), server_default="0", nullable=False))
    op.create_table(
        "sale_item_taxes",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("sale_item_id", sa.Integer(), nullable=False),
        sa.Column("hsn_code", sa.String(8), nullable=True),
        sa.Column("gst_rate", sa.Numeric(5, 2), nullable=False),
        sa.Column("cgst_percentage", sa.Numeric(5, 2), nullable=False),
        sa.Column("sgst_percentage", sa.Numeric(5, 2), nullable=False),
        sa.Column("igst_percentage", sa.Numeric(5, 2), nullable=False),
        sa.Column("taxable_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("cgst_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("sgst_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("igst_amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["sale_item_id"], ["sale_items.id"], ondelete="CASCADE"),
    )
    op.create_index("ix_sale_item_taxes_sale_item_id", "sale_item_taxes", ["sale_item_id"])


def downgrade() -> None:
    op.drop_index("ix_sale_item_taxes_sale_item_id", table_name="sale_item_taxes")
    op.drop_table("sale_item_taxes")
    for name in ("tax_amount", "taxable_amount", "discount_amount"):
        op.drop_column("sale_items", name)
    for name in ("prices_include_tax", "is_interstate", "round_off", "igst_amount", "sgst_amount", "cgst_amount", "taxable_amount"):
        op.drop_column("sales", name)
    op.drop_index("ix_product_images_product_id", table_name="product_images")
    op.drop_table("product_images")
    op.drop_index("ix_product_barcodes_barcode", table_name="product_barcodes")
    op.drop_index("ix_product_barcodes_product_id", table_name="product_barcodes")
    op.drop_table("product_barcodes")
    for column in ("gst_rate_id", "hsn_code_id", "unit_id", "manufacturer_id", "generic_name_id", "brand_id"):
        op.drop_index(f"ix_products_{column}", table_name="products")
        op.drop_column("products", column)
    for column in ("product_image_path", "minimum_stock", "selling_price", "purchase_price", "mrp", "gst_percentage", "strength", "dosage_form"):
        op.drop_column("products", column)
    op.drop_index("ix_hsn_codes_gst_rate_id", table_name="hsn_codes")
    op.drop_index("ix_hsn_codes_code", table_name="hsn_codes")
    op.drop_table("hsn_codes")
    op.drop_table("gst_rates")
    for table in ("units", "generic_names", "brands", "manufacturers"):
        op.drop_index(f"ix_{table}_name", table_name=table)
        op.drop_table(table)
