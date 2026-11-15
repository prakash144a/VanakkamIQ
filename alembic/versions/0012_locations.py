"""Phase 5, discovery: where restaurants are, and where customers order from.

Revision ID: 0012
Revises: 0011
Create Date: 2026-11-15
"""
import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("businesses") as batch:
        batch.add_column(sa.Column("latitude", sa.Float()))
        batch.add_column(sa.Column("longitude", sa.Float()))
    with op.batch_alter_table("people") as batch:
        batch.add_column(sa.Column("address", sa.String(300)))
        batch.add_column(sa.Column("latitude", sa.Float()))
        batch.add_column(sa.Column("longitude", sa.Float()))


def downgrade() -> None:
    with op.batch_alter_table("people") as batch:
        batch.drop_column("longitude")
        batch.drop_column("latitude")
        batch.drop_column("address")
    with op.batch_alter_table("businesses") as batch:
        batch.drop_column("longitude")
        batch.drop_column("latitude")
