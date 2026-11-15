"""Menu item photos (stored in blob storage; this table says which belongs where) and the
"accepting orders" switch.

Revision ID: 0008
Revises: 0007
Create Date: 2026-11-14
"""
import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "menu_item_photos",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("business_id", sa.Integer(), sa.ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False),
        sa.Column("item_id", sa.Integer(), sa.ForeignKey("menu_items.id", ondelete="CASCADE"), nullable=False),
        sa.Column("key", sa.String(200), nullable=False),
        sa.Column("thumb_key", sa.String(200), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_menu_item_photos_business_id", "menu_item_photos", ["business_id"])
    op.create_index("ix_menu_item_photos_item_id", "menu_item_photos", ["item_id"])
    with op.batch_alter_table("businesses") as batch:
        batch.add_column(sa.Column("orders_paused_at", sa.DateTime(timezone=True)))


def downgrade() -> None:
    with op.batch_alter_table("businesses") as batch:
        batch.drop_column("orders_paused_at")
    op.drop_index("ix_menu_item_photos_item_id", "menu_item_photos")
    op.drop_index("ix_menu_item_photos_business_id", "menu_item_photos")
    op.drop_table("menu_item_photos")
