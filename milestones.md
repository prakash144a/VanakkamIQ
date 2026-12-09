# VanakkamIQ: MVP Plan

## Context
VanakkamIQ is a "virtual employee" SaaS for businesses. It answers customer calls in a warm, human-sounding voice, recognizes returning callers, handles routine work itself, and brings in a person only when needed. It reports status and conversation history to both the caller and the business admin.

It works for **any business**, built from modules (decided 2026-11-09):
- **Core (every business):** answers questions from saved answers, hours and holiday closures; greets returning callers by name; takes messages for a call back; transfers to a person.
- **Ordering (switch per business, `takes_orders`):** catalog (menu, products, services), order cart, confirmation, orders board, status texts and a status link for the caller.
- **Later modules:** appointments (Receptionist), payments.
- **Business type** (restaurant, shop, service business, other; `app/business_types.py`) only changes wording and defaults, never what the AI can do.

Restaurants were the first business type built and tested end to end. WhatsApp and web chat come later through a text-chat path that reuses the same business logic.

Decisions made:
- **Speech-to-speech voice**, with no separate speech-to-text or text-to-speech step.
- **Carrier: Telnyx** (US/Canada launch).
- **Call path for the MVP: OpenAI Realtime over SIP.** Telnyx sends calls straight to OpenAI, and our server controls each call through webhooks, the calls API and a control WebSocket. Audio never touches our server.
- **Later: our own WebSocket audio bridge**, so Gemini Live and other models can be used. It reuses the same agent core.
- **OpenAI API: Realtime (`gpt-realtime-2.1`), not GPT-Live** (decided 2026-11-08, while building). GPT-Live has no ordinary tool calls: the voice model only signals that it wants help, so we would need a second AI agent to work out what to do, and access may be early-only. The Realtime API's SIP calls support normal tool calls, which order taking needs. All endpoint paths live in `app/voice/openai_sip/calls_api.py` and `connection.py`, so moving to GPT-Live later only touches those files.
- **Python + FastAPI**, multi-business SaaS.
- **Hosting: Azure**: Container Apps (always at least 1 replica) + Container Registry. **Database: your existing Azure PostgreSQL server and database** (details only in the git-ignored `infra/secrets.local.json`), with all VanakkamIQ tables in their own `vanakkamiq` schema (`DATABASE_SCHEMA`). The deployment creates no database resources. See `infra/main.bicep` and `docs/azure-deploy.md`.

## Architecture

```
Caller ─PSTN─► Telnyx number ─SIP (TLS)─► sip:<openai_project_id>@sip.api.openai.com
                                                │ audio + gpt-realtime model
             ┌──────────────────────────────────┘
             │ 1. webhook realtime.call.incoming (call_id, SIP headers)
             ▼
   FastAPI POST /voice/openai/webhook  (verify signature)
             │ 2. resolve business by the dialed number (SIP_CALLED_NUMBER_HEADERS), caller by "From"
             │ 3. POST /v1/realtime/calls/{call_id}/accept  (instructions, voice, tools, VAD, transcription)
             │    (or /reject: e.g. unknown number)
             │ 4. open control WS  wss://api.openai.com/v1/realtime?call_id={call_id}
             ▼
   CallSession (one per call, provider-neutral core)
     ├─ vertical: RestaurantVertical → prompt, greeting, tools
     ├─ ToolRegistry → executes tool calls against the DB, returns results
     ├─ transcript + events → Postgres → admin dashboard (SSE live view)
     └─ actions: inject context, update session, transfer (/refer → staff tel:), hangup

Later: MediaStreamConnection (Telnyx WS ↔ our server ↔ Gemini Live / others) implements the same
VoiceConnection interface. ChatChannel (WhatsApp / web chat) → text LLM, same vertical + tools.
```

Key design rules:
1. **The `VoiceConnection` interface separates the agent from transport.** It emits events (`TranscriptDelta`, `ToolCall`, `CallerSpeechStarted`, `CallEnded`) and accepts commands (`send_tool_result`, `inject_context`, `update_instructions`, `say` / `response_create`, `transfer(to)`, `hangup()`). `OpenAISipConnection` comes first and `MediaStreamConnection` (the bridge) later. `CallSession` never knows which one it's using.
2. **Tools are defined once** as JSON-schema definitions plus async handlers, and each connection maps them to its provider's format.
3. **Business types are plugins.** A `Vertical` supplies `system_prompt(business, caller)`, `greeting(caller)` and `tools()`. Restaurant is the first one; Receptionist will be a sibling package.

## Project layout (uv-managed)

```
pyproject.toml, .env.example, docker-compose.yml (postgres), alembic/
app/
  main.py                     FastAPI app, router wiring
  config.py                   pydantic-settings (OpenAI key + project id + webhook secret, Telnyx key, DB URL)
  db/models.py, db/session.py SQLAlchemy 2 async models + session
  voice/
    base.py                   VoiceConnection interface + event/command dataclasses
    openai_sip/
      webhook.py              POST /voice/openai/webhook: verify signature, handle realtime.call.incoming
      calls_api.py            httpx client: accept / reject / refer / hangup
      connection.py           OpenAISipConnection: control WS, maps realtime events ↔ VoiceConnection
    session_config.py         builds the provider session (instructions, voice, tools, turn detection,
                              input transcription) from business + vertical + caller context
  agent/
    call_session.py           per-call orchestrator: sends the greeting, routes tool calls, logs the transcript,
                              finishes the call (summary, customer update)
    tools.py                  ToolRegistry
    caller_context.py         look up a returning customer by phone (name, last orders, language)
  verticals/
    base.py                   Vertical protocol
    restaurant/
      vertical.py             persona prompt (warm, "Vanakkam" style), greeting, rules, tool list
      menu_service.py         menu search, item and modifier validation, pricing
      order_service.py        draft order cart → confirm → submit
      tools.py                search_menu, add_to_order, update_order_item, remove_from_order,
                              review_order, confirm_order, answer_faq, transfer_to_human, end_call
  handoff/service.py          transfer_to_human → connection.transfer(staff number); record the reason;
                              fallback when the business is closed or nobody is available: log a callback request
  telephony/telnyx.py         Telnyx API: SMS sending (number setup is documented, not automated, in the MVP)
  notify/sms.py               SMS to caller (order confirmation) and staff (new order / escalation)
  admin/
    routes.py, auth.py        per-business staff login (session cookie, argon2)
    templates/ static/        Jinja2 + HTMX: live calls, orders board, conversation history,
                              menu/FAQ/settings editor; SSE for live updates
tests/
```

## Admin dashboard theme: Terracotta Sand
Light, modern and warm: sandy background, clay accent, rounded geometric type. Chosen from the four options on the theme canvas (https://claude.ai/artifact/LRuXrW6W6HANiLHGLE9zL8, board "2 · Terracotta Sand").

The colors and sizes are defined once as CSS custom properties in `app/admin/static/theme.css`, and every template uses those variables instead of hard-coded colors:

| Token | Value | Use |
|---|---|---|
| `--bg` | `#F7F1EB` | Page background |
| `--surface` | `#FFFDFA` | Cards, sidebar, panels |
| `--surface-2` | `#EFE5DA` | Board columns, chips, AI chat bubbles |
| `--border` | `#E4D6C8` | Card and input borders |
| `--ink` | `#2A1F1A` | Main text |
| `--muted` | `#6E5E53` | Secondary text, labels |
| `--accent` | `#A9472A` | Primary buttons, active icons, badges, links |
| `--accent-soft` | `#F6E2D8` | Active nav item, "New" chip, caller chat bubbles |
| `--on-accent` | `#FFFFFF` | Text on accent buttons |
| `--success` / `--success-soft` | `#3B6A4A` / `#E2EEE4` | "Ready" status, "AI is answering", confirmed orders |
| `--radius` | `18px` (cards), `12px` (nav items, small cards), `999px` (buttons, chips) | Corner rounding |
| `--shadow` | `0 2px 6px rgba(90,50,30,0.06)` | Soft card lift |

- **Font:** Manrope (Google Fonts; weights 400–800). Headings and big numbers use 800 with tight letter spacing (-0.03em). Body text is 14px, weight 400–600.
- **Components:** pill-shaped buttons with a minimum height of 44px, chosen so they're easy to tap. The primary button is accent with white text; the secondary is surface with a border. Status chips are soft-colored pills. Cards have a 1px border plus the soft shadow.
- **Layout:** a sidebar menu and a main content area. On phones the sidebar moves above the content and the order board columns stack.
- **Readability:** every text color passes the 4.5:1 contrast rule on the background it sits on. Accent-colored text goes only on white or near-white backgrounds, never on `--accent-soft`.

## Data model (Postgres; every table carries `business_id`)
- `businesses` (name, vertical, timezone, hours, voice name, persona/tone, handoff number, language, voice_path = `openai_sip`, later `media_stream`)
- `phone_numbers` (e164 → business, carrier)
- `staff_users` (business, email, role); `platform_admins` (email); `otp_challenges` (hashed sign-in codes)
- `menu_categories`, `menu_items` (price, available), `modifier_groups`, `modifiers`
- `faqs` (question, answer); short FAQ lists go into the prompt, and `answer_faq` searches long ones
- `customers` (phone, name, preferred language, notes, last_order_id)
- `conversations` (channel, provider, provider_call_id, caller phone, status: active/completed/escalated/abandoned, summary, timestamps)
- `conversation_events` (role: caller/agent/tool/system, text, tool name, args/result JSON, timestamp)
- `orders` (customer, conversation, status: draft/confirmed/in_kitchen/ready/completed/cancelled, pickup/delivery, address, totals), `order_items` (+ modifiers JSON)
- `handoffs` (conversation, reason, outcome)

## Call flow (restaurant)
1. A caller dials the restaurant's Telnyx number. Telnyx routes the call over its SIP connection to OpenAI's SIP URI.
2. OpenAI posts `realtime.call.incoming` to `/voice/openai/webhook`. We verify the signature and find the business from the dialed number in the SIP headers; an unknown number gets `/reject`. We look up the caller from `From`, then build the session config: persona, menu summary, hours and FAQs, caller context, tools, voice, VAD, and input transcription. Then we `/accept`. This must be fast, so the caller lookup is one indexed query and menus are cached per business.
3. We create the `conversation` row and open the control WebSocket for the `call_id`. We send `response.create` so the AI speaks the greeting, personalized for returning callers (e.g. "Vanakkam Priya! Would you like your usual chicken biryani?").
4. Tool calls arrive over the WebSocket. `CallSession` runs the handler, saves the order changes, and returns the result. Transcripts are stored and pushed live to the dashboard.
5. Before calling `confirm_order`, the prompt requires the AI to read the full order and total back to the caller. Confirming sets the order to confirmed, sends it to the dashboard orders board, and texts the caller (items, total, pickup time) and staff.
6. `transfer_to_human` is used when the caller asks for a person, the AI fails to resolve the request twice, the caller has a complaint or an allergy-safety question, or a large order exceeds a threshold. The call is transferred with `/refer` to `tel:<staff number>` and the dashboard shows "escalated".
7. When the call ends (`end_call` → `/hangup`, or the caller hangs up and the WebSocket closes), mark the conversation finished, generate a summary (one text-LLM call over the transcript), and update the customer record.

## Build milestones
Status as of 2026-12-08: **v35 is live on Azure** (image `vanakkamiq:v35`, revision `vanakkamiq--0000020`, migrations 0001–0015 applied): v31 plus the owner-access gate, the pricing page, the kinds-of-business tabs, the voice-only example-call player and the common number +1 425 592 3199 in the settings. **v38 is built and tested, not deployed:** pricing changes (first month shown as Free, $499 pay-as-you-go limit with custom pricing beyond it, calculator starting at what is included) and the custom-price request form (migration 0016). v31 included the whole VanakkamIQ ordering platform (Phases 1–6), menu photos from the JSON file and the noisy-call settings. Azure Maps (`vanakkamiq-maps`, Gen2, westus2) was added on 2026-12-06 so discovery works. Tests pass inside the Azure image build (PyPI is blocked on the dev network, so tests only run there). Everything is committed and pushed.

(Session 1 status, 2026-11-10: v12 live, revision `vanakkamiq--0000009`, commit `4598a99`.)

0. ✅ **Plan saved** as `milestones.md` (this file).
1. 🟡 **Scaffold** (written): pip/venv project (`pyproject.toml`), config, SQLAlchemy models, Alembic, seed script with a demo restaurant, menu and FAQs. SQLite locally and in tests, PostgreSQL on Azure. No docker-compose needed.
2. 🟡 **First call** (written): OpenAI webhook + signature check, calls API, control WebSocket connection, `VoiceConnection` base, `CallManager` + `CallSession` with greeting and transcript logging. Setup steps: `docs/telnyx-openai-sip.md`.
3. 🟡 **Restaurant agent** (written): tool registry, menu search tolerant of spoken variants, order cart with options and tax, restaurant tools and instructions, returning-caller context.
4. 🟡 **Handoff + notifications** (written): transfer with `/refer`, callback-message fallback when nobody is available or the restaurant is closed, SMS through Telnyx.
5a. 🟡 **Platform admin: add a restaurant** (written): operator login (`python -m app.cli create-platform-admin`), restaurant list, an add-restaurant form covering details, hours, pickup/delivery, tax, phone numbers, voice, owner login, a menu pasted as text, and FAQs, plus a per-restaurant setup checklist, phone-connection steps and a pause/resume switch for answering. All in the Terracotta Sand theme, with CSRF-protected forms.
5. 🟡 **Business dashboard** (written, v7): `/app` owner and staff login (passwordless: emailed one-time code; staff role can't change settings), live orders board (polls every 5 s, works across replicas, sound alerts; New → Preparing → Ready → Picked up, "Ready" and "Cancelled" text the customer), calls with live transcript, messages-to-call-back inbox, customers with notes the AI reads, catalog editor (item form, one-tap unavailable, edit-as-text), saved answers editor, settings (hours, holiday closures, numbers, voice, greeting, transcript retention). Platform admin: edit business (any IANA timezone), change type and modules, manage operator logins, usage page with estimated AI cost. Caller: order status page `/o/<token>` linked from the confirmation text. Migration 0001 frozen to explicit tables; 0002 adds the new columns and the sign-in code table, and drops password columns.
5c. 🟡 **Passwordless sign-in** (written): every login (platform and business) is an emailed 6-digit code via Azure Communication Services, same settings as EverMindIQ (10-minute codes, 5 attempts, 60 s resend cooldown, hashed at rest, single use). Sessions last 30 days from the last visit (`SESSION_DAYS`).
5d. 🟡 **Catalog as a JSON file** (written): owners upload a `.json` file (format agreed 2026-11-09: sections → items with optional `id`, `name`, `price`, `description`, `aliases`, `tags`, `available`, `options` with `min`/`max`/`choices`). The whole file is checked first and every problem reported with its location; a preview shows new / changed / removed items; confirming replaces the whole catalog. The current catalog downloads in the same format. Sample: `docs/sample-menu.json`.
5b. ✅ **Website + demo sign-up** (live in v12; decided 2026-11-10): a public landing page with a "Book a demo / get onboarded" form; requests land in the platform admin for follow-up. Onboarding stays manual by a platform admin for the MVP. Theme and menu to be previewed and approved before the full site is built.
6. ✅ **Azure deployment**: Container App `vanakkamiq` in resource group `vanakkamiq-rg` (West US), running on the existing PostgreSQL database (schema `vanakkamiq`). The image is built in Azure with the tests inside the build (`Dockerfile` test stage). Deploys are manual (`az acr build` + `az containerapp update`). GitHub Actions (`.github/workflows/deploy.yml`) only tests pushes; its deploy job runs only when started by hand (OIDC setup in `scripts/setup-github-deploy.sh`, not yet run). Guide: `docs/azure-deploy.md`.
7. ⏸ **On hold** (decided 2026-11-10): 7c media-stream bridge with Gemini Live / backup model; 7d WhatsApp and web chat; 7e payments and POS integrations.
6b. ✅ **Routing calls for several businesses** (switched on; confirmed 2026-12-06): the one phone number we have is moved to the Telnyx Voice API app (`/voice/telnyx/webhook`) and tested working. New numbers (a second business, the VanakkamIQ common number) go on the same app.

## Live addresses (v12)
| Address | What |
|---|---|
| https://vanakkamiq.nativemindsai.com | Public website (Gold theme), example calls, "Book a demo"; callers' order pages (`/o/...`, the link in order texts) |
| https://owner.vanakkamiq.nativemindsai.com | Business dashboard (`/app`) |
| https://admin.vanakkamiq.nativemindsai.com | Platform admin (`/platform`) |
| `https://<default Azure address>` (`az containerapp show ... --query properties.configuration.ingress.fqdn`) | Default Azure address: OpenAI webhook (`/voice/openai/webhook`), Telnyx routing webhook (`/voice/telnyx/webhook`), `/healthz` |

All on managed certificates; DNS in the `nativemindsai.com` zone (`rg-nativemindsai-web`); Bicep declares the domains so redeploys keep them.

## Verified live
- 2026-11-09: emailed sign-in codes arrive; sign-in works on the admin and owner addresses.
- 2026-11-09: a real call stays connected until the caller hears the goodbye; a phone order shows up on the owner's orders board.
- 2026-11-10: v12 deployed; website, sign-in redirects, example-call audio and health check respond on every address.

## Next up (as of 2026-12-06)
**NativeMinds AI Solutions LLC** is registered and has its EIN (2026-12-06), which unblocks Phase 0. Use this exact name in every verification (Meta, Telnyx, Stripe) and on the websites.
1. **Website pages for verification:** privacy policy, SMS terms, business terms, linked from the site footer
   (toll-free and Meta reviewers check these first). Draft in the app, then review with a lawyer.
2. **Common VanakkamIQ number: +1 425 592 3199** (local, bought 2026-12-07, voice on the **VanakkamIQ router** Voice API
   app; the restaurant keeps +1 425 285 8014). Set as `platformNumbers` and `whatsappNumber` in the secrets file;
   live after the next deploy. Texts on it: a local number needs **10DLC** (brand + campaign with the LLC's name and
   EIN, two-way ordering by text plus order notifications), not toll-free verification; then a messaging profile
   with inbound webhook `/sms/webhook` and `smsFrom`.
   ⏸ **Texting on hold (2026-12-07).** When resumed, first: privacy policy + SMS terms pages; order texts start with
   "VanakkamIQ:" (the campaign's brand); HELP reply adds a contact (info@nativemindsai.com) and "Msg & data rates may
   apply". Then the messaging profile, brand (Private for-profit, exact LLC name and EIN-letter address, DBA
   VanakkamIQ; a new EIN may show Unverified for a few weeks, then Resubmit), campaign (Mixed: Customer Care +
   Delivery Notification; opt-in by voice "We'll text you a link" and by texting first), assign the number, set
   `smsFrom` and deploy.
2b. **VanakkamIQ.com: landing page and admin-led onboarding** (planned 2026-12-07; domain not bought yet, looked
    free). See *VanakkamIQ.com and onboarding* below.
3. **Meta:** Business verification with the LLC, WhatsApp Business Account, register +1 425 592 3199 with display
   name VanakkamIQ, permanent system-user token, webhook `/whatsapp/webhook`, utility template `order_update`.
4. **List restaurants:** tick **Listed on VanakkamIQ** and re-save each restaurant in the platform admin so its
   coordinates are filled from the address (Azure Maps is on).
5. **Still to decide** before paying in the chat: seller of record, refund policy, Stripe account (can now be opened
   in the LLC's name), Washington marketplace sales-tax advice, add-on pricing.
6. Dev environment: deferred (2026-12-06), see *Scaling plan*; build it before onboarding several businesses.

## VanakkamIQ.com and onboarding (decided 2026-12-07)
No real customers yet: the product is still being built before the first business. Nothing to keep working on the
old addresses.

**Decisions**
- **Landing page is for businesses only** (no customer ordering section yet).
- **No self sign-up.** Business owners won't have the patience for it. **Book a demo** stays the call to action, and a
  platform admin configures the whole business in the platform admin.
- **Owners get in only when the admin says so.** A business added by the admin has no owner-portal access: its
  logins get no sign-in code (the screen looks the same as for an unknown address). When the setup is finished the
  admin presses **Give access and email the owner** on the business page; the owner gets a "your dashboard is ready"
  email with the sign-in link. The admin can email again or remove access (which also signs them out).
  ✅ **Live in v34 (migration 0015):** `businesses.portal_access_at`; existing businesses keep access.
- **Phone line:** every business starts on the common VanakkamIQ number; a dedicated line is the add-on, bought and
  connected in Telnyx by a platform admin (no automatic number buying).
- **Pricing (decided 2026-12-07):** one plan, **$9.99 a month**, plan fee waived for the **first month**. Included
  every month: **120 call minutes** and **20 orders**. Then pay as you go: **$0.20 a minute** (billed by the second)
  and **$0.50 an order**. **No cap; a $499 limit (changed 2026-12-08, was a $349 cap):** everything beyond the allowance
  is pay as you go for months up to **$499**; beyond that the website shows no price, only "reach out for custom
  pricing" (no struck-through capped bill). Busy businesses **ask for a custom price** (form on the
  pricing page, saved with the demo requests as kind "pricing" with about how many calls a month, migration 0016;
  the page suggests it from a $300 month). Calls never stop. Never billed: calls under 20 s, hang-ups, wrong numbers, spam, cancelled orders. No contract. All numbers
  live in `app/pricing.py`. Our cost estimate: about 11¢ per call minute (AI + phone), so a fully used allowance
  costs us about $13 against the $9.99 fee; usage beyond it carries the margin.
  🟡 **Pricing page written** (`/pricing`: plan card, "never on your bill", calculator, "how your bill grows" table,
  "how pricing works"; linked from the site menu and footer). ✅ Live in v34. v38 (built, not deployed): plan card shows
  ~~$9.99~~ **Free** "your first month", the $499 limit (beyond it the calculator's total reads "Custom" with "reach
  out for custom pricing", and the table shows "Custom pricing"), the calculator starts at what's included (48 calls,
  20 orders: $9.99), custom-price request form. Billing must decide what happens if a business passes $499 before a
  custom price is agreed.
  Still to build for billing: counting billable minutes and orders per business per month (excluding short calls,
  spam, cancelled orders), a usage view in the owner dashboard, Stripe (card, monthly invoice), custom prices per business.

- **Kinds of business (decided 2026-12-07, changed the same day):** six kinds, as **tabs on the home page**
  ("Made for your kind of business"), not separate pages: Restaurants & food, Shops & grocery, Home services,
  Auto repair & car care, Offices & professional services, Venues & places of worship. **Salons and personal
  services are not a target** (dropped from the site, the examples and the "Service business" hint). Health
  businesses wait for HIPAA agreements. Each tab: headline, a button to hear its call, a picture of the real owner
  dashboard with a made-up business (`scripts/site_screens.py`), what it handles, when it brings in the team, a
  typical monthly price and Book a demo with the type preselected. Content in `app/industries.py`; `/for/<slug>`
  opens the tab. ✅ **Live in v35.**
- **Example-call player (2026-12-07):** voice only, no transcript. Tabs for the six calls (in step with the
  section's tabs), who is speaking (VanakkamIQ or the caller, with the caller's mood), "listen for" moments that
  tick off as the call plays (e.g. "Hears the stress and reassures him"), a sound-level visual and a seek bar.
  Static files now carry a content hash (`asset()` in `app/admin/common.py`), so browsers can't keep an old
  site.css/site.js after a deploy (that is why the pages looked unstyled and played the wrong call after v34).
- **Example calls (decided 2026-12-07):** no real people to record, so every voice is generated by OpenAI's
  conversational audio model (`gpt-audio`), which sounds like a person on the phone: VanakkamIQ in the product's
  voice (`marin`), each caller with their own voice and character. Each line is checked word for word against its
  transcript. `scripts/sample_calls.py` builds the six calls and the caption timings; a real recording can still
  replace any caller line (`docs/sample-call-recordings.md`). Home page tabs: Restaurant, Plumber, Office (the
  salon call is gone). ✅ **Live in v34.** Later: compress the audio (WAV now, about 2 MB a call; MP3
  needs ffmpeg).

**Phases**
1. **Landing page update** (existing Gold-theme site, still "Book a demo"): "How it works" as book a demo → we set
   you up → go live, a pricing and free-trial section, FAQ, privacy policy and terms pages, footer with the LLC
   name. Preview before deploy.
2. **Domain switch** (once bought): DNS in an Azure DNS zone; `vanakkamiq.com` + `www` (website),
   `app.vanakkamiq.com` (owner portal), `admin.vanakkamiq.com` (platform admin), managed certificates in Bicep; the
   old `*.vanakkamiq.nativemindsai.com` addresses can simply redirect (no customers depend on them); sign-in emails
   from `@vanakkamiq.com` (ACS custom domain: DNS records). Meta, 10DLC and Stripe then use vanakkamiq.com.
3. **Billing** (needs a Stripe account for the LLC): billable usage counting (see Pricing), Stripe Checkout to add a
   card, monthly invoice (plan + extra minutes + extra orders), customer portal, webhooks, a Billing page
   in the owner portal and status in the platform admin.

**Still to decide:** dedicated phone line add-on price; whether a card is needed before the first month; what
happens when a bill isn't paid.

## Next up (start of session 2; kept for the record)
1. **Test what v12 shipped** (needs a person on the phone / in a browser):
   - Website: play both example calls; submit "Book a demo" once and check the email at info@nativemindsai.com (Reply goes to the visitor) and **Platform admin → Demo requests**.
   - Transfers: Outbound Voice Profile attached in Telnyx 2026-11-10. Set a **Staff transfer number** (owner Settings), call in open hours, say "can I talk to a person". Also try the **Transfer callers to staff** switch off: the AI should promise a call back and it should appear under **Return calls**.
   - AI call summaries (7a): after a call, the call list should show a one- or two-sentence summary.
   - Team page: add a staff login and sign in with it.
2. ~~Commit and push~~ done (`4598a99`).
3. ✅ (done, the only number is moved and tested) **6b: switch on routing for several businesses** before adding a second business (do it in the dev environment first, see *Scaling plan* below): create the Telnyx Voice API app pointing at `/voice/telnyx/webhook`, put the Telnyx public key in `infra/secrets.local.json` as `telnyxPublicKey`, move one number, test, then the rest (`docs/telnyx-openai-sip.md`). The platform admin's business page shows how each call was routed.
4. Website follow-ups (optional): more example calls (a shop, after hours); privacy and terms pages; convert the call audio to a compressed format.

## Done this session (2026-11-09 → 2026-11-10)
- Any business type: core module (answers, messages, transfer) + switchable ordering module; business type sets wording only.
- Owner dashboard: orders board, calls with live transcript, customers, catalog editor (form, text, JSON upload/download), saved answers, settings, **Team**, **Return calls**, transfer on/off switch.
- Platform admin: edit business (any timezone), operator logins, usage page, **Demo requests** inbox with Onboard.
- Passwordless sign-in for everyone (emailed codes via ACS, EverMindIQ settings, 30-day sessions).
- Caller order-status page `/o/<token>`; ready/cancelled/message-received texts (switch on with SMS).
- 6b routing through the app (Telnyx Voice API) and per-call routing record; 7a AI summaries.
- Logo **Hello bubble** (`app/admin/static/brand/BRAND.txt`); website in the Gold theme with example calls in the AI's real voice (Marin).
- Custom domains: website, owner, admin.

## Scaling plan: dev and prod environments (decided 2026-11-10, build before onboarding several businesses)
⏸ **Deferred 2026-12-06:** not needed yet (one business, one number). Kept here for when more businesses join.

Today everything runs in one resource group used for testing. Before more businesses go live: a **dev** environment
for every change first, and **prod** only after dev has run well for a day, so onboarded businesses are never hit by
an untested change.

**Shared vs separate**

| | Shared | Separate per environment |
|---|---|---|
| Telnyx | one account, its public key, billing | a Voice API app (`VanakkamIQ router - dev` / `- prod`, each pointing at its own app), phone numbers (dev: one or two test numbers), an API key each (revoke one without touching the other) |
| OpenAI | the organization | **a project** (required): a project has one SIP address and sends `realtime.call.incoming` to every webhook it has, so a shared project would make both apps try to answer every call. Own project id, API key, webhook secret |
| Azure | one container registry (build each image once) | resource group, Container App and its environment, logs, **database** |
| Domains | `nativemindsai.com` zone | prod: `vanakkamiq.`, `owner.vanakkamiq.`, `admin.vanakkamiq.`; dev: e.g. `dev.vanakkamiq.`, `owner.dev.vanakkamiq.`, `admin.dev.vanakkamiq.` |
| Email (ACS) | can be shared | |
| Text messages | the verified toll-free number | dev: texts off, or only to our own test phones |
| Settings | | `infra/secrets.dev.local.json`, `infra/secrets.prod.local.json` (git-ignored); later Azure Key Vault |

Telnyx sub-accounts (separate billing per environment) are optional, later.

**Which resource group is which:** keep the current `vanakkamiq-rg` as **prod** (it already has the website, owner and
admin domains with certificates, and the working number); create **`vanakkamiq-dev-rg`** with dev domains, a dev
Telnyx number and a dev OpenAI project. Do the 6b Telnyx Voice API setup in dev first.

**Promotion flow**
1. Build once into the shared registry (`vanakkamiq:vN`, tests run inside the build as today).
2. Deploy vN to dev (migrations run on the dev database).
3. Run it for a day: test calls to the dev numbers, logs, dashboards.
4. Deploy the **same** vN image to prod (no rebuild). Roll back by deploying the previous tag.
5. Migrations must work with both the old and the new app (add columns first, remove old ones a release later), so a
   rollback never breaks on the database.

**Scaling checklist**
1. **Deploys and live calls (most important):** each call's link to OpenAI lives in the memory of the replica that
   answered it, and the app runs one revision at a time (300 s grace). Test on dev whether a call survives a deploy.
   For prod: deploy at quiet hours, or run two revisions side by side and shift traffic while the old one finishes its calls.
2. **Replicas:** today 1-3. Calls mostly wait on the network, so one replica handles many. Prod: at least **2 always
   running** (one crash doesn't stop calls), scale on CPU and memory. Dev: 1.
3. **Database:** prod gets its **own PostgreSQL flexible server** with point-in-time backups and a proper firewall rule
   (this is when the deferred firewall item is done). Dev can stay on the shared server.
4. **Migrations once per deploy** (a separate step or a database lock), not in every replica at startup.
5. **OpenAI limits:** concurrent Realtime calls depend on the prod project's usage tier; check and raise it ahead of onboarding.
6. **Telnyx capacity:** channel plan / account limits sized to all businesses' busiest moment together.
7. **Monitoring:** alerts on rejected calls, failed Telnyx/OpenAI webhooks, error logs, failed sign-in emails; daily
   look during the dev soak and in prod.
8. **Business isolation:** one database with `business_id` on every table is fine into the hundreds of businesses;
   splitting by region or database only much later.

**Work to do then**
- Code: Bicep `environment` parameter (dev/prod); shared registry instead of one per resource group; min/max replicas
  per environment; dev domains; deploy commands (`deploy dev vN`, `promote vN to prod`, each with its own settings
  file); migrations once per deploy; optionally two revisions during a deploy; update `docs/azure-deploy.md`.
- From Prakash: a dev OpenAI project with its webhook pointing at the dev app; a dev Telnyx number and dev Voice API
  app; dev domain names.

## VanakkamIQ ordering platform: common number (decided 2026-11-14, plan only, no code yet)
Requirements and plan: the Claude doc "VanakkamIQ WhatsApp Ordering Agent: Requirements Spec" (sections Decisions made,
Architecture, Customer profile and privacy wall, Order source indicator, Phased plan).

- **Two products, one platform:** a marketplace on ONE VanakkamIQ toll-free number (calls, SMS, WhatsApp messages,
  WhatsApp calls) that orders from any participating restaurant; and a dedicated restaurant phone line (today's product)
  as an **add-on**. A restaurant can join the marketplace without a dedicated line.
- **One common ordering core** (restaurants, menus, search, cart, confirm, status, people, credits) used by the restaurant
  voice agent, the platform voice agent and the platform chat agent; a REST API and an MCP server are thin layers over it.
  Our own agents call the core in-process (no network hop during live calls).
- **Customer profile at VanakkamIQ level** (one person per phone number) linked to each restaurant's customer record.
  Only the **name** crosses both ways. A restaurant line's orders, notes and transcripts are never visible to the
  platform agent. VanakkamIQ orders at restaurant X show in X's customer history and are known to X's agent.
  Customers can see and delete their VanakkamIQ profile. Enforced in the core by scope, not by prompts. Legal check:
  restaurant agreement and privacy policy must allow reusing the name.
- **Order source indicator:** every order records source (restaurant line / VanakkamIQ) and channel; badge on the board
  ("Your line · Call", "VanakkamIQ · WhatsApp"); filters and billing use it.
- **Phases:** 0 groundwork (LLC/EIN ✅ 2026-12-06, Meta verification, toll-free number verified for voice + two-way SMS, Stripe,
  privacy/terms, Washington marketplace sales-tax advice, dev/prod) · 1 foundation (core split, person profile, scope
  wall with tests, order source, restaurants without a line; can start now) · 2 common number calls · 3 WhatsApp chat
  with payment link · 4 SMS chat · 5 discovery across restaurants · 6 referrals, photos, WhatsApp calls, courier delivery.
- Still to settle: seller of record, cancellation/refund policy, pay in chat vs at pickup, add-on pricing.
- 🟡 **Phase 1 written (v23, migration 0009; live in v31):** `app/core/` (scope, people, ordering): the voice tools are now
  thin wrappers over the core. `people` table (one per phone, backfilled from existing customers; latest confirmed name
  wins) linked from `customers.person_id`; restaurant lines greet a first-time caller by their VanakkamIQ name.
  `profile_for(scope, phone)` enforces the wall (tests prove it). `orders.source` / `orders.channel` with a badge on
  the board, closed list and customer page. `businesses.phone_line` add-on status (none / requested / setting_up /
  active / paused / cancelled): only an active line answers; a business can be created with no number.
- 🟡 **Phase 2 written (v24, migration 0010; live in v31):** calls to `PLATFORM_NUMBERS` (the VanakkamIQ common
  number; Bicep `platformNumbers`) reach the VanakkamIQ ordering assistant: `find_restaurant` / `select_restaurant`,
  then the same ordering tools (orders carry source `vanakkamiq`). Platform conversations have no business
  (transcripts stay with VanakkamIQ); messages go to the restaurant's Return calls ("Via VanakkamIQ: ...") or to the
  new **Platform admin → VanakkamIQ line** inbox. `businesses.listed` switch. Settings: `PLATFORM_NAME`,
  `PLATFORM_TIMEZONE`, `PLATFORM_VOICE`, `PLATFORM_GREETING`, `PLATFORM_CALL_NOTICE`.
- 🟡 **Phases 3-4 written (v25, migration 0011; live in v31):** one chat agent (`app/chat/`, OpenAI Chat Completions,
  `OPENAI_CHAT_MODEL`) for **WhatsApp** (Meta Cloud API direct: `/whatsapp/webhook`, signature-checked; buttons, lists,
  location) and **SMS** (Telnyx messaging webhook `/sms/webhook` on the common number; numbered replies, short).
  Same platform tools and core; chat state per customer, carts cleared after `CHAT_CART_MINUTES`; incoming messages
  de-duplicated. HELP / STOP / START / DELETE MY DATA. WhatsApp orders get ready/cancelled updates in WhatsApp; chat
  orders aren't texted a confirmation. Owner portal **Order links** page: WhatsApp link + QR code + SMS link with
  "(ref: slug)" so the chat starts with that restaurant. Pay at pickup for now. Config to add: WHATSAPP_PHONE_NUMBER_ID,
  WHATSAPP_ACCESS_TOKEN, WHATSAPP_APP_SECRET, WHATSAPP_VERIFY_TOKEN, WHATSAPP_NUMBER (Bicep params exist).
- 🟡 **Phase 5 written (v26, migration 0012; live in v31, Azure Maps on 2026-12-06):** `find_dish` (dish name, or a craving matched against
  descriptions and tags, across every listed restaurant; taking-orders first, then match, then distance),
  `nearby_restaurants`, `set_location` (address / ZIP via Azure Maps, `AZURE_MAPS_KEY`), on the phone line and in chat.
  WhatsApp one-tap location request; shared or given locations saved on the person and confirmed on later chats; a
  restaurant link is a location hint. Restaurants get latitude/longitude (platform admin, or from the address).
  `DISCOVERY_RADIUS_MILES` (15).
- 🟡 **Phase 6 written (v27, migration 0013; live in v31):** referrals and credits (`credit_entries` ledger, invite
  codes, sign-up credit released on the first completed VanakkamIQ order above a minimum, two-level rewards, monthly
  cap, one sign-up credit per phone and address; CREDITS command; **Platform admin → Referrals**), off until
  `REFERRALS_ENABLED` (legal review). WhatsApp templates for updates outside 24 h (`WHATSAPP_TEMPLATE_ORDER_UPDATE`).
  Customer photos on WhatsApp are described by the model and searched (`find_dish`); `dish_photo` sends a dish's
  photo. **VanakkamIQ line** page: last-30-days use and messaging cost per channel.
- **Turning it all on:** `docs/vanakkamiq-platform-setup.md` lists every setting and where it comes from.
- **Launch scope (decided 2026-11-15):** orders through the VanakkamIQ number are **pickup only** and **paid at the
  restaurant**; WhatsApp is **messaging only**. A restaurant's own line keeps its own pickup/delivery settings.
- ⏳ **Pending (decided 2026-11-15):**
  - **Payment options:** paying in the chat (Stripe Connect payment links, receipts, refunds; spec F1-F3), which is
    also when credits can be spent. Needs: seller of record, refund policy, Stripe account. Until then: pay at the
    restaurant.
  - **Delivery:** courier delivery (DoorDash Drive / Uber Direct), fee shown before confirming (spec G2-G3). Needs a
    courier contract. Until then: pickup only (`PLATFORM_DELIVERY_ENABLED=false`).
  - **WhatsApp calls:** Meta's business calling for US numbers. Until then: WhatsApp messaging only.
  - **Promotions:** to be built as a complete suite, not piecemeal: marketing opt-in kept separately from order
    updates, approved marketing templates, audience selection (by restaurant, area, past orders), scheduling, opt-out
    and frequency limits, per-campaign results, and costs (spec J2 promotions).

## Deferred / on hold (decided 2026-11-09 / 2026-11-10)
- ⏸ **Receptionist module (appointments, 7b)**: not needed for now.
- ⏸ **Automatic phone number purchase and billing**: later; numbers are bought in Telnyx and businesses onboarded by a platform admin (from Demo requests).
- ⏸ **7c media-stream bridge** (Gemini Live / backup model), **7d WhatsApp and web chat**, **7e payments and POS**: on hold.
- 🟡 **Text messages (SMS)** (written, v14; decided 2026-11-10): one VanakkamIQ **toll-free** number (`SMS_FROM`) sends every business's texts (no per-business 10DLC). Order confirmed (one segment: number, tracking link, "Reply STOP to opt out"; no price), order ready and order cancelled, each switchable per business (migration 0005). LLC and EIN done (2026-12-06). Waiting on: a privacy policy and SMS terms page on the website. Then: buy the toll-free number, messaging profile, verification, set `smsFrom`, deploy. Full steps: `docs/telnyx-sms.md`.
- 🟡 **Open orders and ready times** (written, v15): each business sets a preparation time (minutes); confirming an order sets `ready_by` = order time + preparation time, and the AI tells the caller "ready in about N minutes, around 7:15". A caller ringing back hears the order's status and approximate ready time; if it's past that time and not ready, the AI apologizes and leaves a "late order" message in Return calls so the team calls back. Cancel or change requests always go to a person, at any stage; staff cancel on the board and the cancellation text has its own switch. Board shows "ready by", a Late badge and a small "− Ready in 20 min +" control (v16; any staff, 5-minute steps, 5–240, new orders only); the order page shows the expected time.
- 🟡 **Calls cut off mid-order** (written, v19; migration 0006): a call that ends without the AI ending it, before the caller heard their order number (unfinished order, or confirmed but the number line never finished playing), is marked **Cut off mid-order** (status `dropped`). With the per-business switch on (default), it goes to Return calls with the unfinished items or the confirmed order number, and staff get an alert. If the caller rings back within 24 hours, the AI says it looks like they got cut off, apologizes and offers to pick up where they left off; when that call goes normally, the request moves to Called back ("Caller called back"). Calls the AI ended itself stay "Order not finished". The phone network doesn't say why a call ended, so a caller who hangs up on purpose mid-order also counts.
- 🟡 **Call notice** (written, v21; migration 0007; decided 2026-11-11): every call opens with a short notice that the caller is talking to an AI assistant and the call is transcribed (consent under all-party-consent state laws, and AI disclosure). Standard wording by default; businesses can reword it in Settings but not remove it. Still to do with a lawyer (the LLC exists since 2026-12-06): privacy policy, business terms (each business responsible for local rules; VanakkamIQ processes data for them), and no health businesses until HIPAA business-associate agreements with OpenAI and Microsoft are signed.
- 🟡 **Menu photos and the Accepting-orders switch** (written, v22; migration 0008; decided 2026-11-14): one photo per item (table ready for several) in a private Azure Blob Storage container (`viqmedia...`, shared keys off, the app's managed identity writes it; served by the app at `/media/<key>`, cached forever). Uploads are checked (JPEG/PNG/WebP, 10 MB), turned upright, resized to 1200 px plus a 320 px thumbnail, and stripped of phone metadata such as GPS. Photos survive a JSON or text menu re-import (matched by code, then name). Orders board: an "Accepting orders" switch (any staff); paused, the AI takes no orders but still answers questions and takes messages, and a banner shows since when. Later: several photos per item, photos in the JSON file, auto-suggested descriptions and tags from a photo, image similarity for photo search (WhatsApp phase).
- 🟡 **Menu photos from the JSON file** (live in v31, built v29-v30; migration 0014; decided 2026-11-18): items may carry `photo` (an https link to a freely licensed image, with `photo_credit`) or `photo_prompt` (an AI image, OpenAI `gpt-image-2`). After the upload is confirmed they are fetched or generated in the background, resized like any upload, and credited on the public `/photo-credits` page.
- 🟡 **Noisy calls** (live in v31; decided 2026-11-19): caller noise reduction (`REALTIME_NOISE_REDUCTION`, near_field by default), tunable turn detection (`REALTIME_TURN_DETECTION` semantic or server with `REALTIME_VAD_THRESHOLD`), and a "Noisy lines" rule in both agents' instructions (ignore background voices, ask once to repeat, never change an order on something not clearly heard). If calls still cut off: redeploy with `realtimeTurnDetection=server realtimeVadThreshold=0.7`.
- ⏸ **Database firewall** (lowest priority): keep the existing PostgreSQL firewall rules for now, including the allow-everything rule. Later: add the app's outbound IPs as a rule and remove `AllowAll_*`.

## Nice to have (optional, not scheduled)
- **Restaurant map location, clearer on the platform admin** (noted 2026-12-06): today the Latitude and Longitude
  boxes sit right under **Listed on VanakkamIQ** and look required, though they're optional (left empty, they're filled
  from the address by Azure Maps on save). Idea: hide them behind "Set the map location by hand", and show
  "Map location: <address as Azure Maps understood it>" with a link to check the pin on the restaurant's page.
  Until then the onboarding team leaves them empty; only for a wrong pin (new building, mall, food truck) they copy
  the coordinates from Google Maps (right-click the pin on a computer, or press and hold on a phone).

## Verification
- **Unit tests (pytest)**: menu and order services (pricing, modifiers, unavailable items), tool handlers, session config builder, and webhook signature verification.
- **Integration test**: post a recorded `realtime.call.incoming` payload to the webhook with `calls_api` mocked (respx), and check that `/accept` gets the correct per-business config. A fake control-WebSocket server sends scripted events (tool calls, transcripts); check that an order is created, the tool results go back, and transfer triggers `/refer`.
- **End-to-end**: run `uvicorn` + `ngrok`, set the ngrok URL as the OpenAI project webhook, point the Telnyx number's SIP connection at the OpenAI SIP URI, then call it:
  - Place an order, hear the readback, receive the SMS, and see the order appear live on the dashboard.
  - Call again from the same phone and check the personalized greeting.
  - Say "let me talk to a person" and check the call goes to the staff phone and the dashboard shows "escalated".
  - Call from an unassigned number and check the call is rejected.

## Prerequisites from you (at build time)
- Telnyx account with a US number and a SIP connection set to send calls to OpenAI's SIP URI (Telnyx publishes a guide for this), plus a Telnyx API key for SMS.
- OpenAI **API platform** account (platform.openai.com, pay-as-you-go with prepaid credits; this is separate from a ChatGPT subscription). You'll need:
  - A project that can receive SIP calls. If incoming calls never reach the webhook, ask OpenAI support to confirm SIP is enabled for the project.
  - The project ID, an API key from that same project, and a webhook endpoint subscribed to `realtime.call.incoming` with its signing secret.
- An Azure subscription (for deployment).
  - Expect roughly $0.02–$0.15/min in model usage depending on the model. Higher usage tiers raise the limit on how many calls can run at once.
- A staff phone number for handoff tests.
- **SMS compliance**: US business texting needs 10DLC brand and campaign registration (or toll-free number verification). Start it early because approval can take days to weeks. Voice readback and the dashboard work without it.
