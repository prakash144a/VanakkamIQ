"""The public website and "Book a demo" (5b): saved for the platform admin and emailed to info@."""

import asyncio
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import site_routes
from app.db.models import DemoRequest
from app.hosts import redirect_for
from app.main import create_app
from tests.conftest import make_settings
from tests.fakes import FakeConnection
from tests.test_dashboard import _all
from tests.test_platform_admin import _prepare_db, csrf_from, sign_in


@pytest.fixture(autouse=True)
def fresh_rate_limit():
    site_routes.limiter.hits.clear()
    yield
    site_routes.limiter.hits.clear()


@pytest.fixture
def client(tmp_path):
    settings = make_settings(tmp_path)
    asyncio.run(_prepare_db(settings.database_url))
    with TestClient(create_app(settings, FakeConnection)) as c:
        c.db_url = settings.database_url
        c.outbox = c.app.state.services.otp.email.outbox
        yield c


def lead(**overrides) -> dict:
    data = {"name": "Lakshmi", "business_name": "Chennai Spice House", "business_type": "restaurant",
            "email": "lakshmi@example.com", "phone": "", "message": "We get 80 calls a day.",
            "website": "", "t": str(int(time.time()) - 30)}
    data.update(overrides)
    return data


def leads(client) -> list[DemoRequest]:
    return asyncio.run(_all(client.db_url, select(DemoRequest).order_by(DemoRequest.id)))


def test_home_page_and_its_files(client):
    page = client.get("/")
    assert page.status_code == 200
    for text in ("Your business phone,", "answered.", "in any language.", "Hear the call", 'action="/demo"',
                 'name="website"', "/static/site/site.css"):
        assert text in page.text, text
    for path in ("/static/site/site.css", "/static/site/site.js", "/static/site/calls.json",
                 "/static/site/calls/restaurant.wav", "/static/site/calls/plumber.wav", "/static/site/calls/office.wav"):
        assert client.get(path).status_code == 200, path
    calls = client.get("/static/site/calls.json").json()
    assert "Dhivya" in calls["restaurant"]["lines"][0][2] and "Priya" not in str(calls)
    assert "salon" not in page.text.lower() and 'href="/for/restaurants"' in page.text


def test_demo_request_is_saved_and_emailed_with_reply_to_the_visitor(client):
    resp = client.post("/demo", data=lead(), headers={"Accept": "application/json"})
    assert resp.status_code == 200 and resp.json()["ok"] is True
    [saved] = leads(client)
    assert (saved.business_name, saved.business_type, saved.status, saved.email_sent) == \
        ("Chennai Spice House", "restaurant", "new", True)
    to, subject, text, reply_to = client.outbox[-1]
    assert to == "info@nativemindsai.com" and "Chennai Spice House" in subject
    assert "We get 80 calls a day." in text and reply_to == ("lakshmi@example.com", "Lakshmi")


def test_phone_only_request_and_no_javascript_fallback(client):
    resp = client.post("/demo", data=lead(email="", phone="+1 312 555 0142"), follow_redirects=False)
    assert resp.status_code == 303 and resp.headers["location"] == "/?demo=sent#demo"
    assert len(client.outbox[-1]) == 3  # no reply-to without an email address


def test_bad_requests_are_refused(client):
    for bad, message in ((lead(email="", phone=""), "email or a phone"), (lead(email="nope"), "email address"),
                         (lead(name=""), "your name"), (lead(message="x" * 4000), "too long")):
        resp = client.post("/demo", data=bad, headers={"Accept": "application/json"})
        assert resp.status_code == 400 and message in resp.json()["message"]
    assert leads(client) == []


def test_bots_are_quietly_ignored(client):
    for bot in (lead(website="http://spam.example"), lead(t=str(int(time.time())))):
        resp = client.post("/demo", data=bot, headers={"Accept": "application/json"})
        assert resp.status_code == 200 and resp.json()["ok"] is True
    assert leads(client) == [] and not client.outbox


def test_rate_limit(client):
    for _ in range(site_routes.RATE_LIMIT):
        assert client.post("/demo", data=lead(), headers={"Accept": "application/json"}).status_code == 200
    assert client.post("/demo", data=lead(), headers={"Accept": "application/json"}).status_code == 429


def test_platform_admin_follows_up_and_onboards(client):
    client.post("/demo", data=lead(), headers={"Accept": "application/json"})
    [saved] = leads(client)
    sign_in(client)
    inbox = client.get("/platform/demo-requests")
    assert inbox.status_code == 200 and "Chennai Spice House" in inbox.text and "lakshmi@example.com" in inbox.text
    client.post(f"/platform/demo-requests/{saved.id}", data={"csrf": csrf_from(inbox.text), "status": "contacted",
                                                            "notes": "Demo Friday 3 PM"})
    [saved] = leads(client)
    assert saved.status == "contacted" and saved.notes == "Demo Friday 3 PM"

    form = client.get(f"/platform/businesses/new?demo={saved.id}")
    assert 'value="Chennai Spice House"' in form.text and 'value="lakshmi@example.com"' in form.text
    from tests.test_onboarding import valid_form
    created = client.post("/platform/businesses", data={**valid_form(owner_email="lakshmi@example.com"),
                                                        "demo_request": str(saved.id), "csrf": csrf_from(form.text)})
    assert created.status_code == 200
    [saved] = leads(client)
    assert saved.status == "onboarded" and "Onboarded as Chennai Spice House" in saved.notes
    assert "Chennai Spice House" not in client.get("/platform/demo-requests").text  # no longer to follow up


def test_site_host_serves_the_website(tmp_path):
    s = make_settings(tmp_path)
    s.owner_host, s.admin_host, s.site_host = "owner.x.com", "admin.x.com", "x.com"
    assert redirect_for(s, "x.com", "GET", "/") is None
    assert redirect_for(s, "x.com", "GET", "/app/login") == "https://owner.x.com/app/login"
    assert redirect_for(s, "x.com", "POST", "/demo") is None
    assert redirect_for(s, "x.com", "GET", "/o/AbCdEfGhIjKl") is None  # order pages live on the website
    assert redirect_for(s, "owner.x.com", "GET", "/") == "/app"


def test_pricing_page_and_bills():
    from app.pricing import PRICING, money, monthly_bill

    # Within what's included: the plan fee only (and nothing at all in the first month).
    assert monthly_bill(100, 15).total_cents == 999
    assert monthly_bill(100, 15, first_month=True).total_cents == 0
    # Pay as you go: 380 extra minutes at 20 cents and 70 extra orders at 50 cents.
    bill = monthly_bill(500, 90)
    assert (bill.minutes_cents, bill.orders_cents, bill.total_cents) == (7600, 3500, 12099)
    # Billed by the second: 120 minutes and 90 seconds is 30 cents of extra minutes.
    assert monthly_bill(121.5).minutes_cents == 30
    # The cap: never more than $349, and the saving is shown.
    busy = monthly_bill(1500, 280)
    assert busy.usage_cents == 41599 and busy.total_cents == PRICING.cap_cents and busy.cap_saving_cents == 6699
    assert (money(999), money(34900), money(20)) == ("$9.99", "$349", "$0.20")


def test_pricing_page(client):
    page = client.get("/pricing")
    assert page.status_code == 200
    for text in ("$9.99", "First month free", "120 call minutes", "20 orders", "$0.20 a minute", "$0.50 an order",
                 "Never more than $349", "How your bill grows", "How pricing works", "The monthly cap",
                 "you pay $349 and save $66.99", "data-pricing=", "/static/site/pricing.js", 'aria-current="page"'):
        assert text in page.text, text
    assert client.get("/static/site/pricing.js").status_code == 200
    assert 'href="/pricing"' in client.get("/").text


def test_example_calls_are_complete():
    """Every call has its audio, and captions in order within its length (built by scripts/sample_calls.py)."""
    import json
    from pathlib import Path

    static = Path(site_routes.__file__).parent / "admin/static"
    calls = json.loads((static / "site/calls.json").read_text(encoding="utf-8"))
    for call_id, call in calls.items():
        assert call["src"] == f"/static/site/calls/{call_id}.wav" and (static / f"site/calls/{call_id}.wav").exists()
        starts = [line[1] for line in call["lines"]]
        assert starts[0] == 0 and starts == sorted(starts) and starts[-1] < call["duration"], call_id
        assert {line[0] for line in call["lines"]} == {"ai", "caller"}, call_id


def test_business_type_pages(client):
    from app.industries import INDUSTRIES

    calls = client.get("/static/site/calls.json").json()
    assert len(INDUSTRIES) == 6 and len({i.slug for i in INDUSTRIES}) == 6
    for i in INDUSTRIES:
        page = client.get(f"/for/{i.slug}")
        assert page.status_code == 200, i.slug
        assert i.title.replace('"', "&#34;") in page.text and f'data-call-default="{i.call}"' in page.text
        assert f'href="/?type={i.demo_type}#demo"' in page.text and i.demo_type in site_routes.BUSINESS_TYPES
        assert i.call in calls and client.get(f"/static/site/calls/{i.call}.wav").status_code == 200
        for s in i.screens:
            src = f"/static/site/screens/{i.slug}-{s.key}.webp"
            assert src in page.text and client.get(src).status_code == 200, src
        for other in INDUSTRIES:  # links to the others, not to itself
            assert (f'href="/for/{other.slug}"' in page.text) == (other.slug != i.slug)
        assert "salon" not in page.text.lower()
    assert client.get("/for/salons").status_code == 404
