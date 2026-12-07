"""Add leave approval history and role permissions

Revision ID: a7c914e2b6f0
Revises: 59f1b5444e35
Create Date: 2026-11-11
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "a7c914e2b6f0"
down_revision: Union[str, Sequence[str], None] = "59f1b5444e35"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


PERMISSIONS = (
    ("hrms.leave.view", "View leave requests and approval history."),
    ("hrms.leave.create", "Submit leave requests."),
    ("hrms.leave.approve", "Approve leave requests."),
    ("hrms.leave.reject", "Reject leave requests."),
    ("hrms.leave.cancel", "Cancel leave requests on behalf of employees."),
)


def upgrade() -> None:
    op.add_column(
        "employee_leaves",
        sa.Column("approval_remarks", sa.Text(), nullable=True),
    )
    op.add_column(
        "employee_leaves",
        sa.Column("rejection_reason", sa.Text(), nullable=True),
    )

    op.create_table(
        "permissions",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("code", sa.String(length=120), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("code", name="uq_permissions_code"),
    )
    op.create_index(op.f("ix_permissions_code"), "permissions", ["code"], unique=True)

    op.create_table(
        "role_permissions",
        sa.Column("role_id", sa.Integer(), nullable=False),
        sa.Column("permission_id", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(["permission_id"], ["permissions.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["role_id"], ["roles.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("role_id", "permission_id"),
    )
    op.create_index(
        op.f("ix_role_permissions_permission_id"),
        "role_permissions",
        ["permission_id"],
        unique=False,
    )

    op.create_table(
        "leave_approval_history",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("leave_request_id", sa.Integer(), nullable=False),
        sa.Column("acted_by", sa.Integer(), nullable=False),
        sa.Column("previous_status", sa.String(length=20), nullable=False),
        sa.Column("new_status", sa.String(length=20), nullable=False),
        sa.Column("remarks", sa.Text(), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("(CURRENT_TIMESTAMP)"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["acted_by"], ["users.id"], ondelete="RESTRICT"
        ),
        sa.ForeignKeyConstraint(
            ["leave_request_id"], ["employee_leaves.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_leave_approval_history_acted_by"),
        "leave_approval_history",
        ["acted_by"],
        unique=False,
    )
    op.create_index(
        op.f("ix_leave_approval_history_leave_request_id"),
        "leave_approval_history",
        ["leave_request_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_leave_approval_history_new_status"),
        "leave_approval_history",
        ["new_status"],
        unique=False,
    )

    permissions_table = sa.table(
        "permissions",
        sa.column("code", sa.String),
        sa.column("description", sa.Text),
    )
    op.bulk_insert(
        permissions_table,
        [{"code": code, "description": description} for code, description in PERMISSIONS],
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_leave_approval_history_new_status"),
        table_name="leave_approval_history",
    )
    op.drop_index(
        op.f("ix_leave_approval_history_leave_request_id"),
        table_name="leave_approval_history",
    )
    op.drop_index(
        op.f("ix_leave_approval_history_acted_by"),
        table_name="leave_approval_history",
    )
    op.drop_table("leave_approval_history")

    op.drop_index(
        op.f("ix_role_permissions_permission_id"), table_name="role_permissions"
    )
    op.drop_table("role_permissions")

    op.drop_index(op.f("ix_permissions_code"), table_name="permissions")
    op.drop_table("permissions")

    op.drop_column("employee_leaves", "rejection_reason")
    op.drop_column("employee_leaves", "approval_remarks")
