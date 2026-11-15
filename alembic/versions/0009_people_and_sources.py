"""Phase 1 foundation: VanakkamIQ people (one per phone number) linked to customers, each order's
source and channel, and the dedicated phone line add-on status. Existing customers get people.

Revision ID: 0009
Revises: 0008
Create Date: 2026-11-14
"""
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "people",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("phone", sa.String(20), nullable=False, unique=True),
        sa.Column("name", sa.String(120)),
        sa.Column("name_updated_at", sa.DateTime(timezone=True)),
        sa.Column("preferred_language", sa.String(20)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    with op.batch_alter_table("customers") as batch:
        batch.add_column(sa.Column("person_id", sa.Integer(), sa.ForeignKey("people.id", ondelete="SET NULL", name="fk_customers_person_id_people")))
        batch.create_index("ix_customers_person_id", ["person_id"])
    with op.batch_alter_table("orders") as batch:
        batch.add_column(sa.Column("source", sa.String(20), nullable=False, server_default="restaurant_line"))
        batch.add_column(sa.Column("channel", sa.String(20), nullable=False, server_default="call"))
    with op.batch_alter_table("businesses") as batch:
        batch.add_column(sa.Column("phone_line", sa.String(20), nullable=False, server_default="active"))

    # One person per phone number already known to any business; the most recent name wins.
    bind = op.get_bind()
    customers = sa.table("customers", sa.column("id"), sa.column("phone"), sa.column("name"),
                         sa.column("preferred_language"), sa.column("last_call_at"), sa.column("created_at"),
                         sa.column("person_id"))
    people = sa.table("people", sa.column("id"), sa.column("phone"), sa.column("name"),
                      sa.column("preferred_language"), sa.column("created_at"))
    rows = bind.execute(sa.select(customers.c.id, customers.c.phone, customers.c.name, customers.c.preferred_language)
                        .order_by(sa.func.coalesce(customers.c.last_call_at, customers.c.created_at), customers.c.id)).all()
    found: dict[str, dict] = {}
    for customer_id, phone, name, language in rows:
        entry = found.setdefault(phone, {"ids": [], "name": None, "language": None})
        entry["ids"].append(customer_id)
        entry["name"] = name or entry["name"]
        entry["language"] = language or entry["language"]
    now = datetime.now(timezone.utc)
    for phone, entry in found.items():
        bind.execute(sa.insert(people).values(phone=phone, name=entry["name"], preferred_language=entry["language"],
                                              created_at=now))
        person_id = bind.execute(sa.select(people.c.id).where(people.c.phone == phone)).scalar_one()
        bind.execute(sa.update(customers).where(customers.c.id.in_(entry["ids"])).values(person_id=person_id))


def downgrade() -> None:
    with op.batch_alter_table("businesses") as batch:
        batch.drop_column("phone_line")
    with op.batch_alter_table("orders") as batch:
        batch.drop_column("channel")
        batch.drop_column("source")
    with op.batch_alter_table("customers") as batch:
        batch.drop_index("ix_customers_person_id")
        batch.drop_column("person_id")
    op.drop_table("people")
