"""Referrals and credits (Phase 6, spec H1-H8). Off until REFERRALS_ENABLED (legal review first).

- A new customer who arrives with a friend's invite "(invite: CODE)" gets a sign-up credit, pending.
- When their first VanakkamIQ order above REFERRAL_MIN_ORDER_CENTS is completed, it is released, and
  the friend who invited them earns a credit, and that friend's own referrer a smaller one (levels).
- Abuse controls: one sign-up credit per phone number and per saved address; a monthly cap per earner.
- Credits are VanakkamIQ order credit, kept in a ledger. Spending them needs in-chat payment (later).
Amounts and levels are settings, so they change without a code change.
"""

import secrets
from datetime import datetime, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.core.scope import VANAKKAMIQ
from app.db.models import CreditEntry, Order, Person

ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O, 1/I/L
_settings: Settings | None = None


def configure(settings: Settings) -> None:
    global _settings
    _settings = settings


def settings() -> Settings | None:
    return _settings


def enabled() -> bool:
    return bool(_settings and _settings.referrals_enabled)


async def code_for(db: AsyncSession, person: Person) -> str:
    while not person.referral_code:
        code = "".join(secrets.choice(ALPHABET) for _ in range(8))
        if await db.scalar(select(Person.id).where(Person.referral_code == code)) is None:
            person.referral_code = code
    return person.referral_code


async def join_with_invite(db: AsyncSession, person: Person, code: str) -> bool:
    """A new customer arrived with an invite: remember who invited them; their sign-up credit waits."""
    if not enabled() or person.referred_by_id is not None:
        return False
    referrer = await db.scalar(select(Person).where(Person.referral_code == code.upper()))
    if referrer is None or referrer.id == person.id:
        return False
    ordered = await db.scalar(select(func.count()).select_from(Order).where(
        Order.customer_phone == person.phone, Order.source == VANAKKAMIQ, Order.status != "draft"))
    if ordered:
        return False  # not a new customer
    person.referred_by_id = referrer.id
    if await db.scalar(select(CreditEntry.id).where(CreditEntry.person_id == person.id, CreditEntry.kind == "signup")) is None:
        db.add(CreditEntry(person_id=person.id, amount_cents=_settings.referral_signup_cents, kind="signup",
                           status="pending", note="Sign-up credit, after the first order"))
    return True


async def _earned_this_month(db: AsyncSession, person_id: int, now: datetime) -> int:
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    total = await db.scalar(select(func.coalesce(func.sum(CreditEntry.amount_cents), 0)).where(
        CreditEntry.person_id == person_id, CreditEntry.kind.in_(("referral", "referral_2")),
        CreditEntry.status == "released", CreditEntry.released_at >= start))
    return int(total or 0)


async def on_order_completed(db: AsyncSession, order: Order) -> list[CreditEntry]:
    """A VanakkamIQ order was picked up or delivered: release the customer's sign-up credit and pay
    their referrers, once, on their first qualifying order."""
    s = _settings
    if not enabled() or order.source != VANAKKAMIQ or not order.customer_phone:
        return []
    person = await db.scalar(select(Person).where(Person.phone == order.customer_phone))
    if person is None or order.total_cents < s.referral_min_order_cents:
        return []
    now = datetime.now(timezone.utc)
    changed: list[CreditEntry] = []
    signup = await db.scalar(select(CreditEntry).where(
        CreditEntry.person_id == person.id, CreditEntry.kind == "signup", CreditEntry.status == "pending"))
    if signup is not None:
        reused = person.address and await db.scalar(
            select(CreditEntry.id).join(Person, Person.id == CreditEntry.person_id).where(
                Person.address == person.address, Person.id != person.id, CreditEntry.kind == "signup",
                CreditEntry.status == "released"))
        signup.status, signup.released_at, signup.order_id = ("void" if reused else "released"), now, order.id
        if reused:
            signup.note = "Void: this address already had a sign-up credit"
        changed.append(signup)
    already = await db.scalar(select(CreditEntry.id).where(CreditEntry.source_person_id == person.id))
    if person.referred_by_id is None or already is not None:
        return changed
    earner, levels = await db.get(Person, person.referred_by_id), [(s.referral_direct_cents, "referral")]
    if s.referral_levels >= 2:
        levels.append((s.referral_second_cents, "referral_2"))
    for amount, kind in levels:
        if earner is None:
            break
        room = max(0, s.referral_monthly_cap_cents - await _earned_this_month(db, earner.id, now))
        if min(amount, room) > 0:
            entry = CreditEntry(person_id=earner.id, amount_cents=min(amount, room), kind=kind, status="released",
                                released_at=now, order_id=order.id, source_person_id=person.id,
                                note="Friend's first order" if kind == "referral" else "Friend of a friend's first order")
            db.add(entry)
            changed.append(entry)
        earner = await db.get(Person, earner.referred_by_id) if earner.referred_by_id else None
    await db.flush()
    return changed


async def balance(db: AsyncSession, person_id: int) -> tuple[int, int]:
    """(available, pending) credit in cents."""
    rows = await db.execute(select(CreditEntry.status, func.coalesce(func.sum(CreditEntry.amount_cents), 0))
                            .where(CreditEntry.person_id == person_id).group_by(CreditEntry.status))
    totals = {status: int(total) for status, total in rows}
    return totals.get("released", 0), totals.get("pending", 0)
