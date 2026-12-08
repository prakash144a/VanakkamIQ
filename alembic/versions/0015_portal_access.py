"""Owner portal access: a business's logins can sign in only after a platform admin gives access.

Businesses that exist already keep their access.

Revision ID: 0015
Revises: 0014
Create Date: 2026-12-07
"""
import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("businesses") as batch:
        batch.add_column(sa.Column("portal_access_at", sa.DateTime(timezone=True)))
    op.execute("UPDATE businesses SET portal_access_at = CURRENT_TIMESTAMP")


def downgrade() -> None:
    with op.batch_alter_table("businesses") as batch:
        batch.drop_column("portal_access_at")
