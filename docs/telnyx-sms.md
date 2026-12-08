# Text messages: one VanakkamIQ toll-free number for every business

Customers get up to two texts per order, both from the same VanakkamIQ toll-free number, each
starting with the business's name and kept to one SMS segment (160 plain characters):

| When | Example |
|---|---|
| Order confirmed | `Chennai Spice House: order #1024 confirmed. Track it: https://vanakkamiq.nativemindsai.com/o/AbCdEfGhIjKl Reply STOP to opt out.` |
| Order ready (staff tap "Mark ready") | `Chennai Spice House: your order #1024 is ready for pickup at 45 Elm Street.` |

Each business switches either text on or off in **Settings → Orders → Text customers** (owner
portal) or on the platform admin's Edit page, and so is a third: **When an order is cancelled**
(staff cancel on the orders board, at any stage). Callers who leave a message get "we got your message".

Because all texts come from one toll-free number, there is no per-business 10DLC registration:
the number is verified once.

## 0. Before you start (status: waiting, Nov 2026)

- [x] **Register NativeMinds AI Solutions LLC** and get its **EIN** (done 2026-12-06). Toll-free verification asks for the
      legal business name, address and, increasingly, the business registration number (EIN). Submit
      verification only once these exist, using exactly the registered name.
- [ ] **Website pages reviewers look for** (to build): a **privacy policy** and **SMS terms** ("you'll only
      get texts about your order; reply STOP to opt out, HELP for help; message and data rates may
      apply"), linked from the site footer. These are the most common reason for a rejection.
- Contact details ready: contact name, email, phone, business address.

## 1. Buy the number

**Numbers → Search & Buy Numbers**: type **Toll-free**, country **US**, pick one that lists **SMS**
among its features, buy it (about $1–2 a month).

## 2. Messaging profile

**Messaging → Messaging Profiles → Add new profile**:
- Name: `VanakkamIQ texts`
- Outbound: allow **US** (and **Canada** if needed).
- Inbound webhook: leave empty for now. Sending doesn't need it, and STOP/HELP replies are handled by
  Telnyx and the carriers. It's only needed later for an auto-reply or for routing replies.

## 3. Attach the number

**Numbers → My Numbers** → the toll-free number → **Messaging** → profile **VanakkamIQ texts** → save.
Leave its voice settings empty: this number only sends texts.

## 4. Toll-free verification

**Messaging → Toll-free Verification → New verification**, choose the number:

| Field | Answer |
|---|---|
| Business name / website | NativeMinds AI Solutions LLC (VanakkamIQ), https://vanakkamiq.nativemindsai.com (use the exact registered name) |
| Business registration number | the EIN |
| Use case category | Customer care / order (transactional) notifications |
| Use case description | Transactional order updates sent on behalf of small businesses (restaurants, shops) that use VanakkamIQ to answer their phones: order confirmed with a tracking link, order ready, order cancelled. No marketing. |
| Opt-in method | Verbal, by phone: the customer calls the business and places an order; the assistant tells them a text with their order number and tracking link is on its way. Texts are only about that order. |
| Opt-in proof / URL | the website's SMS terms page |
| Sample messages | the two examples at the top of this page |
| Monthly volume | about 2 texts per order times expected orders; start modest (1,000–5,000) |

Approval usually takes a few days to two weeks. **Texts from an unverified toll-free number are
blocked**, so nothing is delivered until it's approved. A rejection comes with a reason; most often
it's the opt-in description or the website (the privacy and SMS terms pages).

## 5. Connect it to VanakkamIQ (after approval)

1. Put the number in `infra/secrets.local.json` as `smsFrom` (`+18XXXXXXXXX`) and deploy. The app also
   needs `TELNYX_API_KEY` (already set).
2. Test: place an order by phone from your mobile and check the confirmation text and its tracking
   link; tap **Mark ready** on the orders board and check the ready text.
3. Each business chooses its texts in **Settings → Text customers** (confirmed, ready, cancelled; all
   on by default).

Until `SMS_FROM` is set, the app would fall back to a business's own number, which would need 10DLC
registration per business, so leave texting off until then.

## Later: replies

Customers may reply to the shared number. Before that matters, add an inbound webhook on the profile
and an auto-reply such as "This number doesn't take replies; call Chennai Spice House at ...".
Note: a STOP on the shared number stops texts from **every** business to that phone.

## Cost (list prices, Nov 2026; check the Telnyx portal)

About $0.004 per segment plus a carrier fee of about $0.0025–0.003: roughly **$0.007 per text**, so
**about $0.014 per order** with both texts on. The toll-free number is about $1–2 a month.
