"""The notice said at the start of every call (AI assistant, call transcribed).

Revision ID: 0007
Revises: 0006
Create Date: 2026-11-11
"""
import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("businesses") as batch:
        batch.add_column(sa.Column("call_notice", sa.Text()))


def downgrade() -> None:
    with op.batch_alter_table("businesses") as batch:
        batch.drop_column("call_notice")
