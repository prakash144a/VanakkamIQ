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
    assert "salon" not in page.text.lower()
    # Static files carry their content hash, so browsers never keep an old copy after a deploy.
    assert '/static/site/site.css?v=' in page.text and '/static/site/site.js?v=' in page.text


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
    assert (bill.minutes_cents, bill.orders_cents, bill.total_cents, bill.custom) == (7600, 3500, 12099, False)
    # Billed by the second: 120 minutes and 90 seconds is 30 cents of extra minutes.
    assert monthly_bill(121.5).minutes_cents == 30
    # A busy month is pay as you go, and the page suggests asking for a custom price.
    busy = monthly_bill(1500, 280)
    assert busy.total_cents == 41599 and busy.custom and not busy.over_limit
    # Beyond $499 a month the plan doesn't apply: the page says "reach out for custom pricing".
    busiest = monthly_bill(3000, 550)
    assert busiest.total_cents == 85099 and busiest.over_limit and PRICING.limit_cents == 49900
    assert not monthly_bill(2565).over_limit and monthly_bill(2566).over_limit  # $498.99, then $499.19
    assert (money(999), money(34900), money(20)) == ("$9.99", "$349", "$0.20")


def test_pricing_page(client):
    page = client.get("/pricing")
    assert page.status_code == 200
    for text in ("$9.99</s>", ">Free<", "your first month", "120 call minutes", "20 orders", "$0.20 a minute",
                 "$0.50 an order", "pay as you go", "How your bill grows", "How pricing works", "custom price?",
                 "Need a custom price?", "here to help", 'name="kind" value="pricing"', 'name="monthly_calls"',
                 "data-pricing=", "/static/site/pricing.js", 'aria-current="page"'):
        assert text in page.text, text
    assert "Beyond <strong>$499</strong> a month, reach out for custom pricing" in page.text
    assert "$850.99" not in page.text and "capped" not in page.text and "Custom pricing</a>" in page.text
    # The calculator starts inside what's included: 48 calls of 2.5 minutes and 20 orders, the plan fee only.
    assert 'value="48" data-in="calls"' in page.text and 'value="20" data-in="orders"' in page.text
    assert client.get("/static/site/pricing.js").status_code == 200
    assert 'href="/pricing"' in client.get("/").text


def test_custom_price_request_is_saved_and_emailed(client):
    resp = client.post("/demo", data=lead(kind="pricing", monthly_calls="2,000 to 5,000", message="Two locations."),
                       headers={"Accept": "application/json"})
    assert resp.status_code == 200 and "here to help" in resp.json()["message"]
    [saved] = leads(client)
    assert (saved.kind, saved.monthly_calls, saved.message) == ("pricing", "2,000 to 5,000", "Two locations.")
    to, subject, text, reply_to = client.outbox[-1]
    assert subject == "VanakkamIQ custom price request: Chennai Spice House" and "Calls a month: 2,000 to 5,000" in text
    # Without JavaScript it goes back to the pricing page; a plain demo request stays a demo request.
    resp = client.post("/demo", data=lead(kind="pricing", monthly_calls="made up", business_name="Dosa Corner"),
                       follow_redirects=False)
    assert resp.status_code == 303 and resp.headers["location"] == "/pricing?request=sent#custom"
    client.post("/demo", data=lead(business_name="Idli Hut", monthly_calls="Under 500"))
    _, odd, demo = leads(client)
    assert (odd.kind, odd.monthly_calls) == ("pricing", None) and (demo.kind, demo.monthly_calls) == ("demo", None)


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


def test_business_types_are_tabs_on_the_home_page(client):
    from app.industries import INDUSTRIES

    page = client.get("/").text
    calls = client.get("/static/site/calls.json").json()
    assert len(INDUSTRIES) == 6 and len({i.slug for i in INDUSTRIES}) == 6
    for i in INDUSTRIES:
        call = calls[i.call]
        # A tab in the player and in the section, the call's audio, its panel and its dashboard picture.
        assert page.count(f'data-pick="{i.call}"') == 2 and f'data-play="{i.call}"' in page
        assert f'src="/static/site/calls/{i.call}.wav?v=' in page
        assert client.get(f"/static/site/calls/{i.call}.wav").status_code == 200
        assert f'id="biz-{i.slug}"' in page and i.title.replace('"', "&#34;") in page
        assert f'data-demo-type="{i.demo_type}"' in page and i.demo_type in site_routes.BUSINESS_TYPES
        shot = f"/static/site/screens/{i.slug}-{i.screens[0].key}.webp"
        assert shot in page and client.get(shot).status_code == 200
        # Voice only: what to listen for, not the words of the call.
        assert all(text.replace("'", "&#39;") in page for _, text in call["moments"]) and call["mood"] in page
        assert call["lines"][1][2].replace("'", "&#39;") not in page
        for line_index, _ in call["moments"]:
            assert line_index < len(call["lines"])
        # The old page addresses open the tab.
        moved = client.get(f"/for/{i.slug}", follow_redirects=False)
        assert moved.status_code == 302 and moved.headers["location"] == f"/?b={i.slug}#businesses"
    assert client.get("/for/salons", follow_redirects=False).status_code == 404


def test_asset_urls_change_with_the_file(tmp_path, monkeypatch):
    from app.admin import common

    (tmp_path / "a.css").write_text("one")
    monkeypatch.setattr(common, "STATIC_DIR", tmp_path)
    monkeypatch.setattr(common, "_asset_versions", {})
    first = common.asset("/static/a.css")
    assert first.startswith("/static/a.css?v=") and common.asset("/static/missing.js") == "/static/missing.js"
    (tmp_path / "a.css").write_text("two")
    monkeypatch.setattr(common, "_asset_versions", {})
    assert common.asset("/static/a.css") != first
