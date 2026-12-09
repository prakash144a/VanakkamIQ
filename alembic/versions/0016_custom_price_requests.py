"""Custom price requests from the website's pricing page, kept with the demo requests.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-08
"""
import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("demo_requests") as batch:
        batch.add_column(sa.Column("kind", sa.String(20), nullable=False, server_default="demo"))
        batch.add_column(sa.Column("monthly_calls", sa.String(40)))


def downgrade() -> None:
    with op.batch_alter_table("demo_requests") as batch:
        batch.drop_column("monthly_calls")
        batch.drop_column("kind")
