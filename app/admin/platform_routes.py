"""Platform admin (/platform): VanakkamIQ operators add and manage every business."""

import html
import logging
from datetime import datetime, timezone

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, select
from sqlalchemy.orm import lazyload

from app.admin.auth import check_csrf, current_platform_admin, find_platform_admin, log_in
from app.admin.common import conversation_view, db_session, duration, local, recent_calls, render
from app.admin.login_flow import LoginScreen, check_code, screen, send_code
from app.auth.email import EmailError
from app.business_types import DEFAULT_TYPE, TYPES, get_type
from app.core.geo import geocoder
from app.core.platform import platform_business, platform_numbers
from app.db.models import (
    Business, CatalogCategory, CatalogItem, Conversation, CreditEntry, DemoRequest, Faq, Handoff, Order, Person,
    PhoneNumber, PlatformAdmin, StaffUser,
)
from app.onboarding.service import (
    LINE_NEEDS_NUMBER, OnboardingError, business_form_values, create_business, form_options, new_form_defaults,
    parse_business_fields, parse_form, parse_phone, setup_checklist, today_for, update_business,
)
from app.usage import channel_usage, usage_since

log = logging.getLogger(__name__)
router = APIRouter(prefix="/platform")


def go(path: str) -> RedirectResponse:
    return RedirectResponse(path, status_code=303)


# --- sign in / out (emailed one-time code) ------------------------------------------------
async def _start_admin_session(request: Request, db, admin: PlatformAdmin) -> None:
    log_in(request, admin)


LOGIN = LoginScreen(audience="platform", action="/platform/login", title="Platform admin", home="/platform",
                    find=find_platform_admin, start=_start_admin_session,
                    other_link=("Business owner?", "/app/login"))


@router.get("/login")
async def login_page(request: Request):
    return screen(request, LOGIN)


@router.post("/login", dependencies=[Depends(check_csrf)])
async def login_send_code(request: Request):
    return await send_code(request, LOGIN)


@router.post("/login/verify", dependencies=[Depends(check_csrf)])
async def login_verify(request: Request):
    return await check_code(request, LOGIN)


@router.post("/logout", dependencies=[Depends(check_csrf)])
async def logout(request: Request):
    request.session.clear()
    return go("/platform/login")


# --- businesses ----------------------------------------------------------------------------
@router.get("")
async def business_list(request: Request, admin: PlatformAdmin = Depends(current_platform_admin)):
    async with db_session(request) as db:
        businesses = list(await db.scalars(select(Business).order_by(Business.created_at.desc())))
        numbers: dict[int, list[str]] = {}
        for business_id, e164 in await db.execute(select(PhoneNumber.business_id, PhoneNumber.e164)):
            numbers.setdefault(business_id, []).append(e164)
        item_counts = dict((await db.execute(
            select(CatalogItem.business_id, func.count()).group_by(CatalogItem.business_id))).all())
        faq_counts = dict((await db.execute(select(Faq.business_id, func.count()).group_by(Faq.business_id))).all())
    rows = [{"business": b, "type": get_type(b.business_type), "numbers": numbers.get(b.id, []),
             "items": item_counts.get(b.id, 0), "faqs": faq_counts.get(b.id, 0)} for b in businesses]
    return render(request, "platform/businesses.html", admin=admin, rows=rows)


def _new_form(request: Request, admin: PlatformAdmin, v: dict, errors: list[str], status_code: int = 200):
    return render(request, "platform/business_new.html", status_code=status_code, admin=admin, v=v, errors=errors,
                  **form_options())


@router.get("/businesses/new")
async def new_business(request: Request, admin: PlatformAdmin = Depends(current_platform_admin), type: str = DEFAULT_TYPE,
                       demo: int = 0):
    values = new_form_defaults(type if type in TYPES else DEFAULT_TYPE)
    if demo:  # onboarding a website demo request: start from what they told us
        async with db_session(request) as db:
            lead = await db.get(DemoRequest, demo)
        if lead is not None:
            values = new_form_defaults(lead.business_type if lead.business_type in TYPES else DEFAULT_TYPE)
            values.update({"name": lead.business_name, "owner_name": lead.name, "owner_email": lead.email or "",
                           "demo_request": str(lead.id)})
    return _new_form(request, admin, values, [])


@router.post("/businesses", dependencies=[Depends(check_csrf)])
async def create(request: Request, admin: PlatformAdmin = Depends(current_platform_admin)):
    form = await request.form()
    values = {k: str(v) for k, v in form.items() if k != "csrf"}
    data, errors = parse_form(values)
    created = None
    if data is not None:
        async with db_session(request) as db:
            try:
                created = await create_business(db, data)
            except OnboardingError as exc:
                errors = exc.errors
    if created is None:
        return _new_form(request, admin, values, errors, status_code=422)
    await _place(request, created.business.id)
    if values.get("demo_request", "").isdigit():
        async with db_session(request) as db:
            lead = await db.get(DemoRequest, int(values["demo_request"]))
            if lead is not None:
                lead.status = "onboarded"
                lead.notes = ((lead.notes or "") + f"\nOnboarded as {created.business.name}.").strip()
                await db.commit()
    return await _detail(request, admin, created.business.id, created=created)


async def _place(request: Request, business_id: int) -> None:
    """Coordinates from the address when they weren't given (needs Azure Maps)."""
    async with db_session(request) as db:
        business = await db.get(Business, business_id)
        if business is None or business.latitude is not None or not business.address:
            return
        place = await geocoder().find(business.address)
        if place is not None:
            business.latitude, business.longitude = place.latitude, place.longitude
            await db.commit()


@router.get("/businesses/{business_id}")
async def business_detail(request: Request, business_id: int, admin: PlatformAdmin = Depends(current_platform_admin)):
    return await _detail(request, admin, business_id)


async def _detail(request: Request, admin: PlatformAdmin, business_id: int, created=None):
    async with db_session(request) as db:
        business = await db.get(Business, business_id)
        if business is None:
            return render(request, "platform/not_found.html", status_code=404, admin=admin)
        checklist = await setup_checklist(db, business)
        numbers = list(await db.scalars(select(PhoneNumber.e164).where(PhoneNumber.business_id == business.id)))
        owners = list(await db.scalars(select(StaffUser).where(StaffUser.business_id == business.id)))
        categories = list(await db.scalars(
            select(CatalogCategory).where(CatalogCategory.business_id == business.id).order_by(CatalogCategory.sort_order)))
        items = list(await db.scalars(
            select(CatalogItem).where(CatalogItem.business_id == business.id).order_by(CatalogItem.sort_order)))
        faqs = list(await db.scalars(select(Faq).where(Faq.business_id == business.id)))
        recent = (select(Conversation.routed_by).where(Conversation.business_id == business.id)
                  .order_by(Conversation.started_at.desc()).limit(30).subquery())
        routing = dict((await db.execute(select(recent.c.routed_by, func.count()).group_by(recent.c.routed_by))).all())
    catalog = [(c, [i for i in items if i.category_id == c.id]) for c in categories]
    ready = all(c.done for c in checklist if c.required)
    return render(request, "platform/business_detail.html", admin=admin, b=business, btype=get_type(business.business_type),
                  checklist=checklist, ready=ready, numbers=numbers, owners=owners, catalog=catalog, faqs=faqs,
                  created=created, routing=routing, openai_project_id=request.app.state.services.settings.openai_project_id)


@router.get("/businesses/{business_id}/edit")
async def edit_business(request: Request, business_id: int, admin: PlatformAdmin = Depends(current_platform_admin)):
    async with db_session(request) as db:
        business = await db.get(Business, business_id)
        if business is None:
            return render(request, "platform/not_found.html", status_code=404, admin=admin)
        number = await db.scalar(select(PhoneNumber.e164).where(PhoneNumber.business_id == business.id))
    return render(request, "platform/business_edit.html", admin=admin, b=business,
                  v=business_form_values(business, number), errors=[], **form_options())


@router.post("/businesses/{business_id}/edit", dependencies=[Depends(check_csrf)])
async def save_business(request: Request, business_id: int, admin: PlatformAdmin = Depends(current_platform_admin)):
    form = await request.form()
    values = {k: str(v) for k, v in form.items() if k != "csrf"}
    async with db_session(request) as db:
        business = await db.get(Business, business_id)
        if business is None:
            return render(request, "platform/not_found.html", status_code=404, admin=admin)
        errors: list[str] = []
        fields = parse_business_fields(values, errors, platform=True, today=today_for(business))
        number = parse_phone(values.get("phone_number", ""), "VanakkamIQ phone number", errors,
                             required=fields.get("phone_line") in LINE_NEEDS_NUMBER)
        if not errors:
            errors = await update_business(db, business, fields, phone_number=number)
    if not errors:
        await _place(request, business_id)
    if errors:
        return render(request, "platform/business_edit.html", status_code=422, admin=admin, b=business,
                      v=values, errors=errors, **form_options())
    return go(f"/platform/businesses/{business_id}")


@router.post("/businesses/{business_id}/status", dependencies=[Depends(check_csrf)])
async def set_status(request: Request, business_id: int, admin: PlatformAdmin = Depends(current_platform_admin)):
    form = await request.form()
    async with db_session(request) as db:
        business = await db.get(Business, business_id)
        if business is not None:
            business.is_active = form.get("active") == "1"
            await db.commit()
    return go(f"/platform/businesses/{business_id}")


def _owner_sign_in_url(settings) -> str:
    if settings.owner_host:
        return f"https://{settings.owner_host}/app/login"
    return f"{settings.public_base_url.rstrip('/')}/app/login"


def welcome_email(business: Business, email: str, sign_in_url: str, contact: str) -> tuple[str, str, str]:
    subject = f"Your VanakkamIQ dashboard for {business.name} is ready"
    text = (f"Hello,\n\n{business.name} is set up on VanakkamIQ, and your dashboard is ready.\n\n"
            f"Sign in at {sign_in_url} with this email address ({email}). There's no password: each time, "
            "we email you a short sign-in code.\n\n"
            "In your dashboard you can follow orders, calls and messages, and change your hours, menu and "
            f"saved answers.\n\nQuestions? Just reply to this email or write to {contact}.\n\nThe VanakkamIQ team")
    esc = html.escape
    body = (f"<p>Hello,</p><p><strong>{esc(business.name)}</strong> is set up on VanakkamIQ, and your dashboard is "
            f"ready.</p><p><a href=\"{esc(sign_in_url)}\">Sign in to your dashboard</a> with this email address "
            f"({esc(email)}). There's no password: each time, we email you a short sign-in code.</p>"
            "<p>In your dashboard you can follow orders, calls and messages, and change your hours, menu and saved "
            f"answers.</p><p>Questions? Just reply to this email or write to {esc(contact)}.</p>"
            "<p>The VanakkamIQ team</p>")
    return subject, text, body


@router.post("/businesses/{business_id}/access", dependencies=[Depends(check_csrf)])
async def set_portal_access(request: Request, business_id: int, admin: PlatformAdmin = Depends(current_platform_admin)):
    """Give access (and email the owners that their dashboard is ready), email them again, or take access away."""
    form = await request.form()
    action = str(form.get("action") or "")
    services = request.app.state.services
    settings = services.settings
    async with db_session(request) as db:
        business = await db.get(Business, business_id)
        if business is None:
            return render(request, "platform/not_found.html", status_code=404, admin=admin)
        if action == "remove":
            business.portal_access_at = None
            await db.commit()
            return go(f"/platform/businesses/{business_id}?access=removed")
        if action not in ("give", "resend"):
            return go(f"/platform/businesses/{business_id}")
        owners = list(await db.scalars(select(StaffUser).where(
            StaffUser.business_id == business.id, StaffUser.role == "owner").order_by(StaffUser.id)))
        if not owners:
            return go(f"/platform/businesses/{business_id}?access=no-owner")
        if business.portal_access_at is None:
            business.portal_access_at = datetime.now(timezone.utc)
            await db.commit()
        url, sent = _owner_sign_in_url(settings), True
        for owner in owners:
            subject, text, body = welcome_email(business, owner.email, url, settings.demo_request_to)
            try:
                await services.otp.email.send(owner.email, subject, text, body,
                                              reply_to=(settings.demo_request_to, "VanakkamIQ"))
            except EmailError:
                log.exception("Welcome email to business %s failed", business.id)
                sent = False
    return go(f"/platform/businesses/{business_id}?access={'sent' if sent else 'email-failed'}")


@router.get("/businesses/{business_id}/calls")
async def business_calls(request: Request, business_id: int, admin: PlatformAdmin = Depends(current_platform_admin)):
    async with db_session(request) as db:
        business = await db.get(Business, business_id)
        if business is None:
            return render(request, "platform/not_found.html", status_code=404, admin=admin)
        rows = await recent_calls(db, business)
    return render(request, "platform/calls.html", admin=admin, b=business, rows=rows)


@router.get("/conversations/{conversation_id}")
async def conversation_detail(request: Request, conversation_id: int, admin: PlatformAdmin = Depends(current_platform_admin)):
    async with db_session(request) as db:
        convo = await db.get(Conversation, conversation_id)
        if convo is None:
            return render(request, "platform/not_found.html", status_code=404, admin=admin)
        if convo.business_id is None:  # the VanakkamIQ common number
            view = await conversation_view(db, convo, platform_business(request.app.state.services.settings),
                                           back_href="/platform/line", back_label="VanakkamIQ line")
        else:
            business = await db.get(Business, convo.business_id)
            view = await conversation_view(db, convo, business, back_href=f"/platform/businesses/{business.id}/calls",
                                           back_label="Recent calls")
        view["show_routing"] = True
    return render(request, "platform/conversation.html", admin=admin, **view)


@router.get("/line")
async def platform_line(request: Request, admin: PlatformAdmin = Depends(current_platform_admin), show: str = "open"):
    """Calls to the VanakkamIQ common number, and messages left for VanakkamIQ itself."""
    settings = request.app.state.services.settings
    vq = platform_business(settings)
    done = show == "done"
    async with db_session(request) as db:
        convos = list(await db.scalars(select(Conversation).options(lazyload(Conversation.events))
                                       .where(Conversation.business_id.is_(None))
                                       .order_by(Conversation.started_at.desc()).limit(50)))
        ids = [c.id for c in convos] or [0]
        orders = {o.conversation_id: o for o in await db.scalars(select(Order).where(
            Order.conversation_id.in_(ids), Order.status.not_in(("draft", "cancelled"))))}
        restaurants = {b.id: b.name for b in await db.scalars(select(Business).where(
            Business.id.in_([o.business_id for o in orders.values()] or [0])))}
        query = select(Handoff).where(Handoff.business_id.is_(None))
        query = query.where(Handoff.resolved_at.is_not(None) if done else Handoff.resolved_at.is_(None))
        messages = list(await db.scalars(query.order_by(Handoff.created_at.desc()).limit(100)))
        channels = await channel_usage(db, 30, settings.sms_cost_cents)
    rows = [{"c": c, "order": orders.get(c.id), "when": local(c.started_at, vq), "duration": duration(c),
             "restaurant": restaurants.get(orders[c.id].business_id) if c.id in orders else None} for c in convos]
    return render(request, "platform/line.html", admin=admin, b=vq, rows=rows, done=done,
                  messages=[{"h": h, "when": local(h.created_at, vq)} for h in messages],
                  numbers=sorted(platform_numbers(settings)), channels=channels)


@router.post("/line/messages/{handoff_id}/done", dependencies=[Depends(check_csrf)])
async def platform_message_done(request: Request, handoff_id: int, admin: PlatformAdmin = Depends(current_platform_admin)):
    form = await request.form()
    async with db_session(request) as db:
        handoff = await db.get(Handoff, handoff_id)
        if handoff is not None and handoff.business_id is None:
            undo = bool(form.get("undo"))
            handoff.resolved_at = None if undo else datetime.now(timezone.utc)
            handoff.resolved_by = None if undo else admin.email
            await db.commit()
    return go("/platform/line")


@router.get("/referrals")
async def referrals_report(request: Request, admin: PlatformAdmin = Depends(current_platform_admin)):
    """Credits issued, waiting and outstanding, and who invites the most (spec K2)."""
    async with db_session(request) as db:
        totals = {(kind, status): (int(n), int(cents)) for kind, status, n, cents in await db.execute(
            select(CreditEntry.kind, CreditEntry.status, func.count(), func.coalesce(func.sum(CreditEntry.amount_cents), 0))
            .group_by(CreditEntry.kind, CreditEntry.status))}
        top = list(await db.execute(
            select(Person.phone, Person.name, func.count(CreditEntry.id), func.sum(CreditEntry.amount_cents))
            .join(CreditEntry, CreditEntry.person_id == Person.id)
            .where(CreditEntry.kind.in_(("referral", "referral_2")), CreditEntry.status == "released")
            .group_by(Person.id).order_by(func.sum(CreditEntry.amount_cents).desc()).limit(20)))
        invited = await db.scalar(select(func.count()).select_from(Person).where(Person.referred_by_id.is_not(None)))
    released = sum(c for (k, s), (n, c) in totals.items() if s == "released" and k != "redeemed")
    redeemed = -sum(c for (k, s), (n, c) in totals.items() if k == "redeemed")
    pending = sum(c for (k, s), (n, c) in totals.items() if s == "pending")
    return render(request, "platform/referrals.html", admin=admin, totals=totals, top=top, invited=invited or 0,
                  released=released, redeemed=redeemed, pending=pending, outstanding=released - redeemed,
                  enabled=request.app.state.services.settings.referrals_enabled)


@router.get("/restaurants/{rest:path}")
async def old_restaurant_links(rest: str):
    """Links from before businesses of every kind were supported."""
    return go(f"/platform/businesses/{rest}")


# --- website demo requests ---------------------------------------------------------------
DEMO_STATUSES = {"new": "New", "contacted": "Contacted", "onboarded": "Onboarded", "closed": "Closed"}


@router.get("/demo-requests")
async def demo_requests(request: Request, admin: PlatformAdmin = Depends(current_platform_admin), show: str = "open"):
    query = select(DemoRequest).order_by(DemoRequest.created_at.desc()).limit(200)
    if show != "all":
        query = query.where(DemoRequest.status.in_(("new", "contacted")))
    async with db_session(request) as db:
        leads = list(await db.scalars(query))
    return render(request, "platform/demo_requests.html", admin=admin, leads=leads, show=show,
                  statuses=DEMO_STATUSES, types=TYPES)


@router.post("/demo-requests/{lead_id}", dependencies=[Depends(check_csrf)])
async def update_demo_request(request: Request, lead_id: int, admin: PlatformAdmin = Depends(current_platform_admin)):
    form = await request.form()
    async with db_session(request) as db:
        lead = await db.get(DemoRequest, lead_id)
        if lead is not None:
            status = str(form.get("status") or "")
            if status in DEMO_STATUSES:
                lead.status = status
            if "notes" in form:
                lead.notes = str(form.get("notes") or "").strip()[:2000] or None
            await db.commit()
    return go(f"/platform/demo-requests#lead-{lead_id}")


# --- platform admins -----------------------------------------------------------------------
async def _admins_page(request: Request, admin: PlatformAdmin, status_code: int = 200, **context):
    async with db_session(request) as db:
        admins = list(await db.scalars(select(PlatformAdmin).order_by(PlatformAdmin.created_at)))
    context.setdefault("error", None)
    context.setdefault("added", None)
    context.setdefault("v", {})
    return render(request, "platform/admins.html", status_code=status_code, admin=admin, admins=admins, **context)


@router.get("/admins")
async def admins_page(request: Request, admin: PlatformAdmin = Depends(current_platform_admin)):
    return await _admins_page(request, admin)


@router.post("/admins", dependencies=[Depends(check_csrf)])
async def add_admin(request: Request, admin: PlatformAdmin = Depends(current_platform_admin)):
    form = await request.form()
    email = str(form.get("email") or "").strip().lower()
    name = str(form.get("name") or "").strip() or None
    error = None
    if "@" not in email or "." not in email.split("@")[-1]:
        error = "Enter a valid email address."
    async with db_session(request) as db:
        if error is None and await db.scalar(select(PlatformAdmin).where(func.lower(PlatformAdmin.email) == email)):
            error = f"{email} is already a platform admin."
        if error is None:
            db.add(PlatformAdmin(email=email, name=name))
            await db.commit()
    if error:
        return await _admins_page(request, admin, status_code=422, error=error, v={"email": email, "name": name or ""})
    return await _admins_page(request, admin, added=email)


@router.post("/admins/{admin_id}/delete", dependencies=[Depends(check_csrf)])
async def remove_admin(request: Request, admin_id: int, admin: PlatformAdmin = Depends(current_platform_admin)):
    if admin_id == admin.id:
        return await _admins_page(request, admin, status_code=422, error="You can't remove your own login.")
    async with db_session(request) as db:
        target = await db.get(PlatformAdmin, admin_id)
        if target is not None:
            await db.delete(target)
            await db.commit()
    return go("/platform/admins")


# --- usage ---------------------------------------------------------------------------------
@router.get("/usage")
async def usage_page(request: Request, admin: PlatformAdmin = Depends(current_platform_admin), days: int = 30):
    days = days if days in (7, 30, 90) else 30
    async with db_session(request) as db:
        rows = await usage_since(db, days)
    rate = request.app.state.services.settings.ai_cost_cents_per_minute
    totals = {
        "calls": sum(r.calls for r in rows), "minutes": sum(r.minutes for r in rows),
        "orders": sum(r.orders for r in rows), "order_cents": sum(r.order_cents for r in rows),
        "messages": sum(r.messages for r in rows), "cost_cents": sum(r.ai_cost_cents(rate) for r in rows),
    }
    return render(request, "platform/usage.html", admin=admin, rows=rows, totals=totals, days=days, rate=rate)
