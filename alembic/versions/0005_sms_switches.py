"""Customer text switches (order confirmed / ready / cancelled), preparation time and each
order's expected ready time.

Revision ID: 0005
Revises: 0004
Create Date: 2026-11-10
"""
import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("businesses") as batch:
        batch.add_column(sa.Column("sms_order_confirmed", sa.Boolean(), nullable=False, server_default=sa.true()))
        batch.add_column(sa.Column("sms_order_ready", sa.Boolean(), nullable=False, server_default=sa.true()))
        batch.add_column(sa.Column("sms_order_cancelled", sa.Boolean(), nullable=False, server_default=sa.true()))
        batch.add_column(sa.Column("prep_minutes", sa.Integer(), nullable=False, server_default="20"))
    with op.batch_alter_table("orders") as batch:
        batch.add_column(sa.Column("ready_by", sa.DateTime(timezone=True)))


def downgrade() -> None:
    with op.batch_alter_table("orders") as batch:
        batch.drop_column("ready_by")
    with op.batch_alter_table("businesses") as batch:
        batch.drop_column("prep_minutes")
        batch.drop_column("sms_order_cancelled")
    with op.batch_alter_table("businesses") as batch:
        batch.drop_column("sms_order_ready")
        batch.drop_column("sms_order_confirmed")
