"""Phase 2, the VanakkamIQ common number: calls and messages that belong to VanakkamIQ rather than
one restaurant, each conversation's source, and whether a business is listed on VanakkamIQ.

Revision ID: 0010
Revises: 0009
Create Date: 2026-11-15
"""
import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("conversations") as batch:
        batch.alter_column("business_id", existing_type=sa.Integer(), nullable=True)
        batch.add_column(sa.Column("source", sa.String(20), nullable=False, server_default="restaurant_line"))
    with op.batch_alter_table("handoffs") as batch:
        batch.alter_column("business_id", existing_type=sa.Integer(), nullable=True)
    with op.batch_alter_table("businesses") as batch:
        batch.add_column(sa.Column("listed", sa.Boolean(), nullable=False, server_default=sa.true()))


def downgrade() -> None:
    with op.batch_alter_table("businesses") as batch:
        batch.drop_column("listed")
    op.execute("DELETE FROM handoffs WHERE business_id IS NULL")
    op.execute("DELETE FROM conversations WHERE business_id IS NULL")
    with op.batch_alter_table("handoffs") as batch:
        batch.alter_column("business_id", existing_type=sa.Integer(), nullable=False)
    with op.batch_alter_table("conversations") as batch:
        batch.drop_column("source")
        batch.alter_column("business_id", existing_type=sa.Integer(), nullable=False)
