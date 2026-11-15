"""Phase 6, referrals and credits: invite codes, who invited whom, and the credit ledger.

Revision ID: 0013
Revises: 0012
Create Date: 2026-11-15
"""
import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("people") as batch:
        batch.add_column(sa.Column("referral_code", sa.String(12)))
        batch.add_column(sa.Column("referred_by_id", sa.Integer(),
                                   sa.ForeignKey("people.id", ondelete="SET NULL", name="fk_people_referred_by_people")))
        batch.create_unique_constraint("uq_people_referral_code", ["referral_code"])
    op.create_table(
        "credit_entries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("person_id", sa.Integer(), sa.ForeignKey("people.id", ondelete="CASCADE"), nullable=False),
        sa.Column("amount_cents", sa.Integer(), nullable=False),
        sa.Column("kind", sa.String(20), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("order_id", sa.Integer(), sa.ForeignKey("orders.id", ondelete="SET NULL")),
        sa.Column("source_person_id", sa.Integer(), sa.ForeignKey("people.id", ondelete="SET NULL")),
        sa.Column("note", sa.String(200)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("released_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_credit_entries_person_id", "credit_entries", ["person_id"])


def downgrade() -> None:
    op.drop_index("ix_credit_entries_person_id", "credit_entries")
    op.drop_table("credit_entries")
    with op.batch_alter_table("people") as batch:
        batch.drop_constraint("uq_people_referral_code", type_="unique")
        batch.drop_column("referred_by_id")
        batch.drop_column("referral_code")
