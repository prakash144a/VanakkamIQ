"""Phases 3-4, chat on WhatsApp and SMS: conversation state between messages, opt-outs, and
de-duplication of incoming messages.

Revision ID: 0011
Revises: 0010
Create Date: 2026-11-15
"""
import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("conversations") as batch:
        batch.add_column(sa.Column("state", sa.JSON()))
        batch.add_column(sa.Column("last_message_at", sa.DateTime(timezone=True)))
    with op.batch_alter_table("people") as batch:
        batch.add_column(sa.Column("messaging_opt_out_at", sa.DateTime(timezone=True)))
    op.create_table(
        "inbound_messages",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("channel", sa.String(20), nullable=False),
        sa.Column("external_id", sa.String(200), nullable=False, unique=True),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("inbound_messages")
    with op.batch_alter_table("people") as batch:
        batch.drop_column("messaging_opt_out_at")
    with op.batch_alter_table("conversations") as batch:
        batch.drop_column("last_message_at")
        batch.drop_column("state")
