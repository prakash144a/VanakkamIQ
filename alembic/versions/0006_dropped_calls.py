"""Calls cut off mid-order: a per-business switch and a kind on Return calls requests.

Revision ID: 0006
Revises: 0005
Create Date: 2026-11-10
"""
import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("businesses") as batch:
        batch.add_column(sa.Column("callback_on_drop", sa.Boolean(), nullable=False, server_default=sa.true()))
    with op.batch_alter_table("handoffs") as batch:
        batch.add_column(sa.Column("kind", sa.String(20)))


def downgrade() -> None:
    with op.batch_alter_table("handoffs") as batch:
        batch.drop_column("kind")
    with op.batch_alter_table("businesses") as batch:
        batch.drop_column("callback_on_drop")
