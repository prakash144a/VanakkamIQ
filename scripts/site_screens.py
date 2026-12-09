"""Pictures of the owner dashboard for the website's business-type pages (app/industries.py).

Renders the real dashboard templates with made-up businesses, customers and calls (the example calls'
transcripts come from static/site/calls.json), screenshots them with headless Chrome at 1280×800 and saves
WebP files to app/admin/static/site/screens/<slug>-<screen>.webp. Re-run it after changing the dashboard's
look so the website keeps showing the real thing.

Needs a Python with jinja2 and Pillow, and Google Chrome. Run from the repo root:

    python scripts/site_screens.py              # every page
    python scripts/site_screens.py restaurants  # one page
"""

import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace as NS

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from jinja2 import Environment, FileSystemLoader  # noqa: E402
from PIL import Image  # noqa: E402

from app.business_types import get_type, status_label  # noqa: E402
from app.core.scope import order_badge  # noqa: E402
from app.industries import INDUSTRIES  # noqa: E402
from app.money import format_money  # noqa: E402

TEMPLATES = ROOT / "app/admin/templates"
STATIC = ROOT / "app/admin/static"
OUT = STATIC / "site/screens"
CHROME = next((p for p in (
    os.environ.get("CHROME", ""),
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
) if p and Path(p).exists()), None)
WIDTH, HEIGHT = 1280, 800
NOW = datetime(2026, 12, 4, 19, 12)  # a Friday evening
CALLS = json.loads((STATIC / "site/calls.json").read_text(encoding="utf-8"))

env = Environment(loader=FileSystemLoader(TEMPLATES), autoescape=True)
env.globals.update(asset=lambda path: path, format_money=format_money, order_badge=order_badge, get_type=get_type, status_label=status_label,
                   DAYS=(), DAY_NAMES={})


# ---- made-up data ---------------------------------------------------------------------------

def business(name, business_type, takes_orders, **kw):
    b = NS(name=name, business_type=business_type, takes_orders=takes_orders, listed=False, is_active=True,
           timezone="America/Los_Angeles", currency="USD", transfers_enabled=False, phone_line="active",
           prep_minutes=20, id=1)
    b.__dict__.update(kw)
    return b


def item(qty, name, cents, mods=(), note=None):
    return NS(quantity=qty, name=name, modifiers=[NS(name=m) for m in mods], special_instructions=note,
              line_total_cents=qty * cents)


def order(oid, number, name, phone, items, *, status="confirmed", fulfillment="pickup", at="7:15 PM", tax_bps=0,
          address=None, notes=None, minutes_ago=5):
    subtotal = sum(i.line_total_cents for i in items)
    tax = round(subtotal * tax_bps / 10_000)
    return NS(id=oid, number=number, customer_name=name, customer_phone=phone, items=items, status=status,
              fulfillment=fulfillment, requested_time=at, delivery_address=address, notes=notes, source="restaurant_line",
              channel="call", subtotal_cents=subtotal, tax_cents=tax, total_cents=subtotal + tax,
              placed=NOW - timedelta(minutes=minutes_ago))


def handoff(hid, name, phone, message, minutes, convo=1):
    return NS(id=hid, callback_name=name, callback_phone=phone, message=message, reason=message, kind="callback",
              outcome="callback_requested", conversation_id=convo, resolved_at=None, resolved_by=None, minutes=minutes)


def waiting(minutes):
    return f"{minutes} min" if minutes < 60 else f"{minutes // 60} h {minutes % 60} min"


def call_row(cid, phone, minutes_ago, length, status, summary, o=None):
    return {"c": NS(id=cid, caller_phone=phone, status=status, summary=summary), "order": o,
            "when": NOW - timedelta(minutes=minutes_ago), "duration": length}


def transcript(call_id):
    return [{"e": NS(id=n, role="agent" if who == "ai" else "caller", text=text), "when": None}
            for n, (who, _, text) in enumerate(CALLS[call_id]["lines"])]


# Each page: the business, and the data behind each of its screens.
def restaurants():
    b = business("Chennai Spice House", "restaurant", True, tax_rate_bps=800)
    dhivya = order(1, 1024, "Dhivya", "+14255550142", [item(1, "Chicken Biryani", 1599, ["Medium"]), item(1, "Mango Lassi", 499)],
                   tax_bps=800, at="7:15 PM", minutes_ago=1)
    new = [dhivya,
           order(2, 1023, "Ravi", "+14255550178", [item(2, "Masala Dosa", 1199), item(1, "Medu Vada", 699), item(2, "Filter Coffee", 349)],
                 tax_bps=800, at="7:30 PM", minutes_ago=4)]
    prep = [order(3, 1021, "Sarah", "+14255550119", [item(1, "Paneer Butter Masala", 1499), item(2, "Garlic Naan", 399, note="Extra crispy, please")],
                  tax_bps=800, fulfillment="delivery", at="7:40 PM", address="1820 154th Ave NE, Bellevue", minutes_ago=12),
            order(4, 1020, "Mohan", "+14255550163", [item(1, "Chettinad Chicken", 1699, ["Hot"]), item(1, "Parotta", 299)],
                  tax_bps=800, at="7:20 PM", minutes_ago=16)]
    ready = [order(5, 1019, "Anjali", "+14255550127", [item(3, "Idli (2 pcs)", 699), item(1, "Sambar (16 oz)", 599)],
                   tax_bps=800, at="7:10 PM", minutes_ago=24)]
    everything = new + prep + ready
    calls = [call_row(11, "+14255550142", 1, "0m 44s", "completed", "Dhivya ordered her usual chicken biryani, medium, and a mango lassi for pickup at 7:15.", dhivya),
             call_row(10, "+14255550178", 4, "1m 12s", "completed", "Ravi ordered two masala dosas, medu vada and two filter coffees for pickup at 7:30.", new[1]),
             call_row(9, "+14255550191", 9, "0m 38s", "completed", "Asked whether the restaurant is open on Christmas Day; told the holiday hours."),
             call_row(8, "+14255550119", 12, "1m 31s", "completed", "Sarah ordered paneer butter masala and garlic naan for delivery to Bellevue.", prep[0]),
             call_row(7, "+14255550163", 16, "0m 57s", "completed", "Mohan ordered Chettinad chicken, hot, with a parotta for pickup.", prep[1]),
             call_row(6, "+14255550135", 21, "1m 05s", "escalated", "Asked about catering for 60 people on December 19; the owner will call back."),
             call_row(5, "+14255550127", 24, "0m 49s", "completed", "Anjali ordered idli and sambar for pickup at 7:10.", ready[0])]
    return b, {
        "orders": ("dashboard/orders.html", "orders", dict(
            paused_since=None, prep_limits=(5, 240), columns=[("confirmed", new), ("in_progress", prep), ("ready", ready)],
            cancelled=[], cancelled_at={}, closed=[], late={o.id: False for o in everything},
            times={o.id: o.placed for o in everything}, ready={o.id: None for o in everything})),
        "call": conversation(b, 11, "+14255550142", "restaurant", "0m 44s", "completed",
                             "Dhivya ordered her usual chicken biryani, medium spice, and a mango lassi for pickup at 7:15.",
                             orders=[NS(**{**dhivya.__dict__, "status": "confirmed"})]),
        "calls": ("dashboard/calls.html", "calls", dict(rows=calls, show=None, live=[])),
    }, {"new_orders": 2, "live": 0, "callbacks": 1}


def stores():
    b = business("Madurai Fresh Market", "retail", True)
    karthik = order(1, 2047, "Karthik", "+14255550184", [item(2, "Curry leaves (bunch)", 149), item(1, "Sona Masoori rice, 10 lb", 1699)],
                    at="5:00 PM", minutes_ago=2)
    new = [karthik,
           order(2, 2046, "Lakshmi", "+14255550126", [item(1, "Aashirvaad atta, 20 lb", 2499), item(2, "Toor dal, 4 lb", 899), item(1, "Ghee, 32 oz", 1499)],
                 at="5:30 PM", minutes_ago=6)]
    packing = [order(3, 2044, "Fatima", "+14255550153", [item(1, "Basmati rice, 20 lb", 3299), item(3, "Paneer, 14 oz", 549), item(1, "Fresh methi (bunch)", 199)],
                     fulfillment="delivery", at="6:00 PM", address="11820 NE 128th St, Kirkland", minutes_ago=18)]
    ready = [order(4, 2043, "Suresh", "+14255550170", [item(6, "Alphonso mango pulp, 30 oz", 499), item(1, "MDH chana masala", 399)],
                   at="4:45 PM", minutes_ago=31)]
    everything = new + packing + ready
    for o in everything:
        o.placed = o.placed.replace(hour=16)
    return b, {
        "orders": ("dashboard/orders.html", "orders", dict(
            paused_since=None, prep_limits=(5, 240), columns=[("confirmed", new), ("in_progress", packing), ("ready", ready)],
            cancelled=[], cancelled_at={}, closed=[], late={o.id: False for o in everything},
            times={o.id: o.placed for o in everything}, ready={o.id: None for o in everything})),
        "call": conversation(b, 21, "+14255550184", "grocery", "0m 52s", "completed",
                             "Karthik ordered two bunches of curry leaves and a 10 lb bag of Sona Masoori rice for pickup at 5:00.",
                             orders=[karthik]),
        "callbacks": callbacks(b, [
            handoff(1, "Nandini", "+14255550111", "Wants to order 40 lb of basmati rice and 10 lb of toor dal for a temple event every month. Asked about a bulk price.", 22),
            handoff(2, "George", "+14255550196", "Bought a pressure cooker last week; the lid doesn't seal. Wants to know about an exchange.", 47),
        ]),
    }, {"new_orders": 2, "live": 0, "callbacks": 2}


def home_services():
    b = business("Evergreen Plumbing", "services", False, transfers_enabled=False)
    rows = [
        handoff(1, "David", "+14255550148", "URGENT: Water heater leaking, water all over the garage floor. 4512 Maple Lane, Bothell. Wants the on-call plumber to call back.", 3),
        handoff(2, "Maria", "+14255550172", "Kitchen sink draining slowly for a week. Wants a quote and a visit next week. 2210 228th St SE, Bothell. Mornings are best.", 38),
        handoff(3, "Ken", "+14255550105", "Building a backyard cottage in Kirkland and needs a plumber for new bathroom rough-in. Wants someone to come see it.", 95),
    ]
    calls = [call_row(31, "+14255550148", 3, "0m 47s", "escalated", "Water heater leaking in the garage at 4512 Maple Lane, Bothell. Urgent call back requested."),
             call_row(30, "+14255550172", 38, "1m 22s", "escalated", "Slow kitchen sink drain; wants a quote and a visit next week. Call back in the morning."),
             call_row(29, "+14255550187", 61, "0m 41s", "completed", "Asked whether Evergreen serves Mill Creek; told yes, with the $89 call-out fee."),
             call_row(28, "+14255550105", 95, "1m 48s", "escalated", "New bathroom rough-in for a backyard cottage in Kirkland; wants a site visit."),
             call_row(27, "+14255550159", 140, "0m 29s", "completed", "Asked about weekend hours; told the office is open Saturdays 8 to 2."),
             call_row(26, "+14255550123", 186, "0m 55s", "completed", "Asked if Evergreen installs tankless water heaters; told yes and offered a call back. Declined for now.")]
    return b, {
        "callbacks": callbacks(b, rows),
        "call": conversation(b, 31, "+14255550148", "plumber", "0m 47s", "escalated",
                             "David reported a leaking water heater with water on the garage floor at 4512 Maple Lane, Bothell. Urgent call back requested.",
                             handoffs=[rows[0]]),
        "calls": ("dashboard/calls.html", "calls", dict(rows=calls, show=None, live=[])),
    }, {"new_orders": 0, "live": 0, "callbacks": 3}


def auto():
    b = business("Lakeside Auto Care", "services", False)
    rows = [
        handoff(1, "Meera", "+14255550164", "Dropped off her Camry this morning for brakes. Wants an update on whether it's ready. Ask Raj.", 6),
        handoff(2, "Tom", "+14255550137", "Check engine light on his 2017 Civic. Wants a diagnosis appointment this week; can drop it off Thursday.", 41),
        handoff(3, "Aisha", "+14255550199", "Wants a quote for four new tires for a 2020 RAV4.", 73),
    ]
    calls = [call_row(41, "+14255550164", 6, "0m 46s", "escalated", "Asked about oil change price; wants an update on her Camry's brakes from Raj."),
             call_row(40, "+14255550182", 18, "0m 33s", "completed", "Asked for Saturday hours; told 8 to 3."),
             call_row(39, "+14255550137", 41, "1m 09s", "escalated", "Check engine light on a 2017 Civic; wants to drop it off Thursday for a diagnosis."),
             call_row(38, "+14255550199", 73, "0m 52s", "escalated", "Quote for four tires for a 2020 RAV4."),
             call_row(37, "+14255550115", 102, "0m 37s", "completed", "Asked whether the shop does state inspections; told yes, $45, no appointment."),
             call_row(36, "+14255550146", 131, "0m 44s", "completed", "Asked how long a tire rotation takes; told about 30 minutes.")]
    return b, {
        "callbacks": callbacks(b, rows),
        "call": conversation(b, 41, "+14255550164", "auto", "0m 46s", "escalated",
                             "Meera asked about an oil change ($79.99, no appointment on weekdays before 4) and wants Raj to call about her Camry's brakes.",
                             handoffs=[rows[0]]),
        "calls": ("dashboard/calls.html", "calls", dict(rows=calls, show=None, live=[])),
    }, {"new_orders": 0, "live": 0, "callbacks": 3}


def offices():
    b = business("Iyer & Associates", "services", False)
    rows = [
        handoff(1, "Arjun Mehta", "+14255550152", "For Kavya: wants her to prepare this year's personal return again. Has W-2s ready.", 9),
        handoff(2, "Linda Park", "+14255550174", "Small business owner (bakery) asking about quarterly estimated taxes and bookkeeping. Prefers a call after 3 PM.", 54),
        handoff(3, "Sanjay Rao", "+14255550108", "Received an IRS letter about his 2024 return and wants someone to look at it.", 128),
    ]
    faqs = [NS(id=1, question="What should I bring for my tax return?", answer="Your W-2s or 1099s, last year's return, and receipts for any deductions, such as charitable gifts, childcare and medical costs."),
            NS(id=2, question="How much does a tax return cost?", answer="A personal return starts at $250. Returns with a business or rental property start at $450."),
            NS(id=3, question="Is there parking?", answer="Yes, free parking in front of the building, and more behind it."),
            NS(id=4, question="Do you work with small businesses?", answer="Yes: bookkeeping, payroll and business tax returns. Kavya or Raman will call you to talk it through.")]
    return b, {
        "callbacks": callbacks(b, rows),
        "call": conversation(b, 51, "+14255550152", "office", "0m 46s", "escalated",
                             "Arjun Mehta asked what to bring for his tax return and wants Kavya to call him back today.",
                             handoffs=[rows[0]]),
        "faqs": ("dashboard/faqs.html", "faqs", dict(faqs=faqs, edit=None, error=None, v={})),
    }, {"new_orders": 0, "live": 0, "callbacks": 3}


def venues():
    b = business("Lotus Banquet Hall", "other", False)
    rows = [
        handoff(1, "Revathi", "+14255550133", "Engagement for her daughter, Saturday March 14, about 150 guests. Wants availability and pricing from Meenakshi.", 12),
        handoff(2, "Vikram", "+14255550189", "Company year-end party, Friday December 18, 80 guests, evening. Asked whether a projector is available.", 66),
        handoff(3, "Grace", "+14255550161", "Baby shower in February, about 50 guests. Wants to see the smaller hall.", 140),
    ]
    faqs = [NS(id=1, question="How many guests does the hall hold?", answer="The main hall seats up to 250 for dinner. The garden room seats up to 70."),
            NS(id=2, question="Is there parking?", answer="Yes, free parking for 120 cars, and valet for weddings on request."),
            NS(id=3, question="Can we bring our own caterer?", answer="Yes. You can bring your own caterer or choose one from our list. Outside caterers pay a $300 kitchen fee."),
            NS(id=4, question="Can we decorate the hall?", answer="Yes, from 9 AM on the day of your event. No open flames or confetti cannons.")]
    return b, {
        "callbacks": callbacks(b, rows),
        "call": conversation(b, 61, "+14255550133", "venue", "0m 51s", "escalated",
                             "Revathi is planning her daughter's engagement for about 150 guests and asked whether Saturday, March 14 is free. Meenakshi to call back.",
                             handoffs=[rows[0]]),
        "faqs": ("dashboard/faqs.html", "faqs", dict(faqs=faqs, edit=None, error=None, v={})),
    }, {"new_orders": 0, "live": 0, "callbacks": 3}


def callbacks(b, rows):
    return ("dashboard/callbacks.html", "callbacks", dict(done=False, rows=[
        {"h": h, "phone": h.callback_phone, "waiting_minutes": h.minutes, "waiting": waiting(h.minutes),
         "when": NOW - timedelta(minutes=h.minutes), "done_when": None} for h in rows]))


def conversation(b, cid, phone, call_id, length, status, summary, orders=(), handoffs=()):
    return ("dashboard/conversation.html", "calls", dict(
        c=NS(id=cid, caller_phone=phone, status=status, summary=summary, routed_by=None, dialed_number=None),
        when=NOW - timedelta(minutes=2), duration=length, events=transcript(call_id), orders=list(orders),
        handoffs=list(handoffs), back_href="/app/calls", back_label="All calls", events_url=None, show_routing=False))


PAGES = {"restaurants": restaurants, "stores": stores, "home-services": home_services, "auto": auto,
         "offices": offices, "venues": venues}


# ---- rendering --------------------------------------------------------------------------------

def render(b, template, active, context, counts) -> str:
    html = env.get_template(template).render(
        b=b, btype=get_type(b.business_type), active=active, counts=NS(**counts), csrf="x",
        staff=NS(user=NS(email="owner@example.com"), is_owner=True), **context)
    base = (STATIC.as_uri() + "/")
    html = html.replace('<script src="/static/app.js" defer></script>', "")
    return html.replace('href="/static/', f'href="{base}').replace('src="/static/', f'src="{base}')


def shoot(html: str, out: Path, work: Path) -> None:
    page, png = work / (out.stem + ".html"), work / (out.stem + ".png")
    page.write_text(html, encoding="utf-8")
    subprocess.run([CHROME, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--force-device-scale-factor=1",
                    f"--window-size={WIDTH},{HEIGHT}", "--virtual-time-budget=5000", f"--screenshot={png}",
                    page.as_uri()], check=True, capture_output=True, timeout=120)
    Image.open(png).convert("RGB").crop((0, 0, WIDTH, HEIGHT)).save(out, "WEBP", quality=84, method=6)


def main(only: list[str]) -> None:
    if not CHROME:
        sys.exit("Google Chrome not found; set CHROME to its path.")
    expected = {i.slug: {s.key for s in i.screens} for i in INDUSTRIES}
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        for slug, build in PAGES.items():
            if only and slug not in only:
                continue
            b, screens, counts = build()
            assert set(screens) == expected[slug], (slug, set(screens), expected[slug])
            for key, (template, active, context) in screens.items():
                out = OUT / f"{slug}-{key}.webp"
                shoot(render(b, template, active, context, counts), out, Path(tmp))
                print(f"{out.relative_to(ROOT)}  {out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main(sys.argv[1:])
