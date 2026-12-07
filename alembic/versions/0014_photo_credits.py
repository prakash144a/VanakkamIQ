"""Menu photo credits (freely licensed photos need one; AI-generated images are marked).

Revision ID: 0014
Revises: 0013
Create Date: 2026-11-15
"""
import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("menu_item_photos") as batch:
        batch.add_column(sa.Column("credit", sa.String(300)))


def downgrade() -> None:
    with op.batch_alter_table("menu_item_photos") as batch:
        batch.drop_column("credit")
