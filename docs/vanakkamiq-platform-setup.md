# VanakkamIQ ordering platform: turning it on

Phases 1–6 are live (v31). Each part switches on when its settings are filled in
`infra/secrets.local.json` (git-ignored) and the app is deployed. Nothing below needs a code change.
Never paste these values into a chat or a committed file.

## What to fill in, and where it comes from

| Setting (Bicep parameter) | Needed for | Where you get it |
|---|---|---|
| `platformNumbers` | The VanakkamIQ common number (calls and SMS) | The toll-free number you buy in Telnyx, e.g. `+18885550100` (comma-separate several) |
| `whatsappPhoneNumberId` | WhatsApp | Meta app → WhatsApp → API Setup → **Phone number ID** |
| `whatsappAccessToken` (secret) | WhatsApp | Meta Business Settings → System users → generate a **permanent** token with `whatsapp_business_messaging` |
| `whatsappAppSecret` (secret) | WhatsApp webhook check | Meta app → App settings → Basic → **App secret** |
| `whatsappVerifyToken` (secret) | WhatsApp webhook setup | Any long random text you choose; type the same text in Meta when saving the webhook |
| `whatsappNumber` | Restaurant links and QR codes | The WhatsApp number customers message (usually the same toll-free number) |
| `azureMapsKey` (secret) | "Near me", ZIP codes, restaurant coordinates | Azure portal → create an **Azure Maps** account (Gen2) → Authentication → primary key |

Already in place: `telnyxApiKey`, `telnyxPublicKey` (they also cover SMS), `openaiApiKey` (also used by
the chat agent).

Optional app settings (defaults in brackets; set them as environment variables on the Container App):
`PLATFORM_NAME` [VanakkamIQ], `PLATFORM_TIMEZONE` [America/Los_Angeles], `PLATFORM_VOICE` [marin],
`PLATFORM_GREETING`, `PLATFORM_CALL_NOTICE`, `OPENAI_CHAT_MODEL` [gpt-4.1-mini], `CHAT_CART_MINUTES` [120],
`DISCOVERY_RADIUS_MILES` [15], `SMS_COST_CENTS` [0.7], `WHATSAPP_TEMPLATE_ORDER_UPDATE`,
`WHATSAPP_TEMPLATE_LANGUAGE` [en_US].

## 1. The common number: calls (Phase 2)

1. Buy the toll-free number in Telnyx and give it voice: connection **VanakkamIQ router** (the Voice API app).
2. Put it in `platformNumbers` and deploy.
3. Call it: you should hear "Vanakkam! Thanks for calling VanakkamIQ…". Calls and messages show under
   **Platform admin → VanakkamIQ line**. Restaurants are offered only when **Listed on VanakkamIQ** is ticked.

## 2. SMS on the common number (Phase 4)

1. Toll-free verification must cover **two-way ordering by text** as well as order notifications
   (update the use case in `docs/telnyx-sms.md` before you submit).
2. Telnyx → Messaging → the **VanakkamIQ texts** profile → Inbound webhook:
   `https://<default app address>/sms/webhook` (Telnyx signs it with the same key as calls).
3. Text the number "Hi". The reply comes back with numbered choices.

## 3. WhatsApp (Phase 3)

1. Meta Business verification (needs the LLC), a WhatsApp Business Account, and the toll-free number
   registered for WhatsApp with the display name **VanakkamIQ**.
2. Meta app → WhatsApp → Configuration → Webhook: URL `https://<default app address>/whatsapp/webhook`,
   verify token = your `whatsappVerifyToken`; subscribe to **messages**.
3. Fill in the four WhatsApp settings and deploy. Message the number "Hi".
4. Updates more than 24 hours after a customer's last message need an approved **utility template**
   (e.g. `order_update`, body "{{1}}: {{2}} {{3}}"); set `WHATSAPP_TEMPLATE_ORDER_UPDATE` to its name.
5. Each restaurant finds its WhatsApp link and QR code under **Owner portal → Order links**.

## 4. Discovery (Phase 5)

Done 2026-12-06: Azure Maps account `vanakkamiq-maps` (Gen2, westus2), key in `azureMapsKey`. Then re-save each restaurant in the platform admin (or type its latitude and
longitude): coordinates are filled from the address. Customers can then ask for a dish or "near me".

## 5. Referrals and credits (Phase 6)

Off until the programme's terms have had a legal review. To turn it on, set `REFERRALS_ENABLED=true`
and, if needed, `REFERRAL_SIGNUP_CENTS` [1000], `REFERRAL_DIRECT_CENTS` [500], `REFERRAL_SECOND_CENTS` [200],
`REFERRAL_LEVELS` [2], `REFERRAL_MIN_ORDER_CENTS` [1500], `REFERRAL_MONTHLY_CAP_CENTS` [5000],
`REFERRAL_TERMS_URL`. Customers send **CREDITS** for their balance and invite link; the report is under
**Platform admin → Referrals**. Credit can be spent once paying in the chat exists.

## Launch scope and what's pending (decided 2026-11-15)

Orders through the VanakkamIQ number are **pickup only** and **paid at the restaurant**; WhatsApp is
**messaging only**. Pending, in `milestones.md`:

- **Paying in the chat** (Stripe Connect): decide the seller of record, refunds, and who funds credits.
- **Courier delivery** (DoorDash Drive or Uber Direct): a contract and API keys; then `PLATFORM_DELIVERY_ENABLED=true`.
- **WhatsApp calls**: Meta's business calling, once available for US numbers.
- **Promotions**, built as a complete suite: marketing opt-in, approved marketing templates, audiences, scheduling,
  limits and results.
