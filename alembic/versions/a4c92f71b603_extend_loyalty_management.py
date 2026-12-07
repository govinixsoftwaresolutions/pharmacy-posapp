"""Extend loyalty transactions and permissions for loyalty management APIs.

Revision ID: a4c92f71b603
Revises: f7a21c8d4e60
Create Date: 2026-11-18
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a4c92f71b603"
down_revision: Union[str, Sequence[str], None] = "f7a21c8d4e60"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


PERMISSIONS = (
    ("loyalty.view", "View loyalty settings, customers, and transactions."),
    ("loyalty.manage", "Manage loyalty settings and redeem customer points."),
)


def upgrade() -> None:
    bind = op.get_bind()

    op.drop_constraint(
        "ck_loyalty_transaction_type", "loyalty_transactions", type_="check"
    )
    op.drop_constraint(
        "ck_loyalty_transaction_sign", "loyalty_transactions", type_="check"
    )
    op.execute(
        """
        UPDATE loyalty_transactions
        SET transaction_type = CASE
            WHEN transaction_type = 'earn' THEN 'EARN'
            WHEN transaction_type = 'redeem' THEN 'REDEEM'
            ELSE 'REVERSAL'
        END
        """
    )
    op.create_check_constraint(
        "ck_loyalty_transaction_type",
        "loyalty_transactions",
        "transaction_type IN ('EARN', 'REDEEM', 'REVERSAL', 'ADJUSTMENT')",
    )
    op.create_check_constraint(
        "ck_loyalty_transaction_sign",
        "loyalty_transactions",
        "(transaction_type = 'EARN' AND points_delta > 0) OR "
        "(transaction_type = 'REDEEM' AND points_delta < 0) OR "
        "(transaction_type IN ('REVERSAL', 'ADJUSTMENT') AND points_delta != 0)",
    )
    op.add_column(
        "loyalty_transactions",
        sa.Column(
            "created_by",
            sa.Integer(),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.create_index(
        "ix_loyalty_transactions_created_by",
        "loyalty_transactions",
        ["created_by"],
    )

    bind.execute(
        sa.text(
            """
            INSERT INTO permissions (code, description)
            VALUES (:code, :description)
            ON CONFLICT (code) DO NOTHING
            """
        ),
        [{"code": code, "description": description} for code, description in PERMISSIONS],
    )
    op.execute(
        """
        INSERT INTO role_permissions (role_id, permission_id)
        SELECT DISTINCT existing_grant.role_id, loyalty_permission.id
        FROM role_permissions AS existing_grant
        JOIN permissions AS existing_permission
          ON existing_permission.id = existing_grant.permission_id
        CROSS JOIN permissions AS loyalty_permission
        WHERE existing_permission.code = 'inventory.view'
          AND loyalty_permission.code = 'loyalty.view'
        ON CONFLICT (role_id, permission_id) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO role_permissions (role_id, permission_id)
        SELECT DISTINCT existing_grant.role_id, loyalty_permission.id
        FROM role_permissions AS existing_grant
        JOIN permissions AS existing_permission
          ON existing_permission.id = existing_grant.permission_id
        CROSS JOIN permissions AS loyalty_permission
        WHERE existing_permission.code = 'inventory.manage'
          AND loyalty_permission.code = 'loyalty.manage'
        ON CONFLICT (role_id, permission_id) DO NOTHING
        """
    )
    op.execute(
        """
        INSERT INTO role_permissions (role_id, permission_id)
        SELECT DISTINCT admin_grant.role_id, loyalty_permission.id
        FROM role_permissions AS admin_grant
        JOIN permissions AS admin_permission
          ON admin_permission.id = admin_grant.permission_id
        CROSS JOIN permissions AS loyalty_permission
        WHERE admin_permission.code = 'system.identity.manage'
          AND loyalty_permission.code IN ('loyalty.view', 'loyalty.manage')
        ON CONFLICT (role_id, permission_id) DO NOTHING
        """
    )


def downgrade() -> None:
    op.drop_index(
        "ix_loyalty_transactions_created_by", table_name="loyalty_transactions"
    )
    op.drop_column("loyalty_transactions", "created_by")
    op.drop_constraint(
        "ck_loyalty_transaction_type", "loyalty_transactions", type_="check"
    )
    op.drop_constraint(
        "ck_loyalty_transaction_sign", "loyalty_transactions", type_="check"
    )
    op.execute(
        """
        UPDATE loyalty_transactions
        SET transaction_type = CASE
            WHEN transaction_type = 'EARN' THEN 'earn'
            WHEN transaction_type = 'REDEEM' THEN 'redeem'
            WHEN transaction_type = 'REVERSAL' AND sales_return_id IS NOT NULL
                 AND reference_key LIKE '%:earn' THEN 'return_earn_reversal'
            WHEN transaction_type = 'REVERSAL' AND sales_return_id IS NOT NULL
                 AND reference_key LIKE '%:redeem' THEN 'return_redeem_reversal'
            WHEN transaction_type = 'REVERSAL' AND reference_key LIKE '%:earn'
                 THEN 'earn_reversal'
            WHEN transaction_type = 'REVERSAL' AND reference_key LIKE '%:redeem'
                 THEN 'redeem_reversal'
            WHEN points_delta < 0 THEN 'earn_reversal'
            ELSE 'redeem_reversal'
        END
        """
    )
    op.create_check_constraint(
        "ck_loyalty_transaction_type",
        "loyalty_transactions",
        "transaction_type IN ('earn', 'redeem', 'earn_reversal', "
        "'redeem_reversal', 'return_earn_reversal', 'return_redeem_reversal')",
    )
    op.create_check_constraint(
        "ck_loyalty_transaction_sign",
        "loyalty_transactions",
        "(transaction_type IN ('earn', 'redeem_reversal', "
        "'return_redeem_reversal') AND points_delta > 0) OR "
        "(transaction_type IN ('redeem', 'earn_reversal', "
        "'return_earn_reversal') AND points_delta < 0)",
    )
