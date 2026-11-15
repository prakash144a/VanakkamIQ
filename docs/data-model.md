# Data model

All 21 tables as of migration 0013 (`app/db/models.py`). PostgreSQL schema `vanakkamiq` in Azure; SQLite in tests.

- Every primary key is an integer `id`.
- Every business-owned table has `business_id` → `businesses.id`; deleting a business deletes everything it owns.
- Past orders survive a deleted menu item, customer or call: those links are `SET NULL`, not `CASCADE`.
- Menu photos are stored in Azure Blob Storage; `menu_item_photos` only records which photo belongs to which item.

Keys: **PK** primary key · **FK** foreign key · **UQ** unique · **UQ\*** unique together · **IX** indexed.

## Relationships

The business tables plus `people` (one VanakkamIQ profile per phone number; only the name is shared between products) and `credit_entries`. Calls, chats and messages with no business belong to the VanakkamIQ common number. A dotted line is an optional link (the column can be empty). The platform tables (`platform_admins`, `otp_challenges`, `demo_requests`) stand alone.

```mermaid
erDiagram
  businesses {
    integer id PK
    varchar name
    varchar slug UK
    varchar vertical
    text description
    varchar timezone
    varchar address
    varchar currency
    json hours
    json closures
    text persona
    text greeting
    text call_notice
    timestamp orders_paused_at
    varchar phone_line
    boolean listed
    float latitude
    float longitude
    varchar language
    varchar voice
    varchar model
    varchar voice_path
    varchar handoff_phone
    boolean transfers_enabled
    varchar notify_phone
    varchar sms_from
    boolean takes_orders
    boolean offers_pickup
    boolean offers_delivery
    boolean sms_order_confirmed
    boolean sms_order_ready
    boolean sms_order_cancelled
    integer prep_minutes
    boolean callback_on_drop
    integer tax_rate_bps
    integer large_order_cents
    integer transcript_retention_days
    boolean is_active
    timestamp created_at
  }
  phone_numbers {
    integer id PK
    integer business_id FK
    varchar e164 UK
    varchar carrier
  }
  staff_users {
    integer id PK
    integer business_id FK
    varchar email UK
    varchar name
    varchar role
    timestamp last_login_at
  }
  faqs {
    integer id PK
    integer business_id FK
    text question
    text answer
  }
  menu_categories {
    integer id PK
    integer business_id FK
    varchar name
    integer sort_order
  }
  menu_items {
    integer id PK
    integer business_id FK
    integer category_id FK
    varchar external_id
    varchar name
    text description
    integer price_cents
    boolean is_available
    json aliases
    json tags
    integer sort_order
  }
  menu_item_photos {
    integer id PK
    integer business_id FK
    integer item_id FK
    varchar key
    varchar thumb_key
    integer width
    integer height
    integer position
    timestamp created_at
  }
  modifier_groups {
    integer id PK
    integer menu_item_id FK
    varchar name
    integer min_select
    integer max_select
  }
  modifiers {
    integer id PK
    integer group_id FK
    varchar name
    integer price_delta_cents
    boolean is_available
  }
  people {
    integer id PK
    varchar phone UK
    varchar name
    timestamp name_updated_at
    varchar preferred_language
    timestamp messaging_opt_out_at
    varchar address
    float latitude
    float longitude
    varchar referral_code UK
    integer referred_by_id FK
    timestamp created_at
  }
  customers {
    integer id PK
    integer business_id FK
    varchar phone UK
    integer person_id FK
    varchar name
    varchar preferred_language
    text notes
    integer order_count
    integer last_order_id
    timestamp last_call_at
    timestamp created_at
  }
  conversations {
    integer id PK
    integer business_id FK
    varchar source
    json state
    timestamp last_message_at
    integer customer_id FK
    varchar channel
    varchar provider
    varchar provider_call_id
    varchar caller_phone
    varchar dialed_number
    varchar routed_by
    varchar status
    text summary
    timestamp started_at
    timestamp ended_at
  }
  conversation_events {
    integer id PK
    integer conversation_id FK
    varchar role
    text text
    varchar tool_name
    json data
    timestamp created_at
  }
  handoffs {
    integer id PK
    integer business_id FK
    integer conversation_id FK
    text reason
    varchar outcome
    varchar kind
    varchar target
    varchar callback_name
    varchar callback_phone
    text message
    timestamp created_at
    timestamp resolved_at
    varchar resolved_by
  }
  credit_entries {
    integer id PK
    integer person_id FK
    integer amount_cents
    varchar kind
    varchar status
    integer order_id FK
    integer source_person_id FK
    varchar note
    timestamp created_at
    timestamp released_at
  }
  orders {
    integer id PK
    integer business_id FK
    integer conversation_id FK
    integer customer_id FK
    integer number UK
    varchar source
    varchar channel
    varchar status
    timestamp status_updated_at
    timestamp ready_by
    varchar public_token UK
    varchar fulfillment
    varchar customer_name
    varchar customer_phone
    varchar delivery_address
    varchar requested_time
    text notes
    integer subtotal_cents
    integer tax_cents
    integer total_cents
    timestamp created_at
    timestamp confirmed_at
  }
  order_items {
    integer id PK
    integer order_id FK
    integer menu_item_id FK
    varchar name
    integer quantity
    integer unit_price_cents
    json modifiers
    text special_instructions
    integer line_total_cents
  }
  businesses ||--o{ phone_numbers : "reached on"
  businesses ||--o{ staff_users : "run by"
  businesses ||--o{ faqs : "answers"
  businesses ||--o{ menu_categories : "sections"
  businesses ||--o{ menu_items : "sells"
  businesses ||--o{ menu_item_photos : "owns"
  businesses ||--o{ customers : "knows"
  businesses |o..o{ conversations : "takes calls"
  businesses ||--o{ orders : "receives"
  businesses |o..o{ handoffs : "return calls"
  menu_categories |o..o{ menu_items : "groups"
  menu_items ||--o{ menu_item_photos : "shown in"
  menu_items ||--o{ modifier_groups : "options"
  modifier_groups ||--o{ modifiers : "choices"
  people |o..o{ customers : "profile of"
  people ||--o{ credit_entries : "credit"
  people |o..o{ people : "invited"
  orders |o..o{ credit_entries : "earned by"
  customers |o..o{ conversations : "calls"
  customers |o..o{ orders : "places"
  conversations ||--o{ conversation_events : "transcript"
  conversations ||--o{ handoffs : "escalates"
  conversations |o..o{ orders : "produces"
  orders ||--o{ order_items : "lines"
  menu_items |o..o{ order_items : "ordered as"
```

## Foreign keys

| Column | References | On delete |
| --- | --- | --- |
| `phone_numbers.business_id` | `businesses.id` | CASCADE |
| `staff_users.business_id` | `businesses.id` | CASCADE |
| `faqs.business_id` | `businesses.id` | CASCADE |
| `menu_categories.business_id` | `businesses.id` | CASCADE |
| `menu_items.business_id` | `businesses.id` | CASCADE |
| `menu_item_photos.business_id` | `businesses.id` | CASCADE |
| `customers.business_id` | `businesses.id` | CASCADE |
| `conversations.business_id` | `businesses.id` | CASCADE |
| `orders.business_id` | `businesses.id` | CASCADE |
| `handoffs.business_id` | `businesses.id` | CASCADE |
| `menu_items.category_id` | `menu_categories.id` | SET NULL |
| `menu_item_photos.item_id` | `menu_items.id` | CASCADE |
| `modifier_groups.menu_item_id` | `menu_items.id` | CASCADE |
| `modifiers.group_id` | `modifier_groups.id` | CASCADE |
| `customers.person_id` | `people.id` | SET NULL |
| `credit_entries.person_id` | `people.id` | CASCADE |
| `people.referred_by_id` | `people.id` | SET NULL |
| `credit_entries.order_id` | `orders.id` | SET NULL |
| `conversations.customer_id` | `customers.id` | SET NULL |
| `orders.customer_id` | `customers.id` | SET NULL |
| `conversation_events.conversation_id` | `conversations.id` | CASCADE |
| `handoffs.conversation_id` | `conversations.id` | CASCADE |
| `orders.conversation_id` | `conversations.id` | SET NULL |
| `order_items.order_id` | `orders.id` | CASCADE |
| `order_items.menu_item_id` | `menu_items.id` | SET NULL |

`customers.last_order_id` stores an order id without a foreign key.

## Business setup

The tenant and who can reach or run it.

### `businesses`

One tenant: a restaurant, shop or service. Every business-owned table points here. Model: `Business`.

| Column | Type | Null | Keys | Notes |
| --- | --- | --- | --- | --- |
| `id` | integer | not null | PK |  |
| `name` | varchar(200) | not null |  |  |
| `slug` | varchar(100) | not null | UQ | URL-safe name |
| `vertical` | varchar(40) | not null |  | business type: restaurant, retail, services, other (model field business_type) |
| `description` | text | null |  | what the business does, for the AI |
| `timezone` | varchar(64) | not null |  | IANA name, e.g. America/Chicago |
| `address` | varchar(300) | null |  |  |
| `currency` | varchar(3) | not null |  | USD |
| `hours` | json | not null |  | {mon: [["11:00","22:00"]], ...} |
| `closures` | json | not null |  | [{date, note}] holiday closures |
| `persona` | text | null |  | personality notes for the AI |
| `greeting` | text | null |  | custom opening line |
| `call_notice` | text | null |  | AI and transcription notice; empty = standard wording |
| `orders_paused_at` | timestamptz | null |  | set while staff pause orders; null = accepting |
| `phone_line` | varchar(20) | not null |  | dedicated line add-on: none \| requested \| setting_up \| active \| paused \| cancelled |
| `listed` | boolean | not null |  | orders through the VanakkamIQ common number |
| `latitude` | float | null |  | for near me |
| `longitude` | float | null |  |  |
| `language` | varchar(20) | not null |  | en-US |
| `voice` | varchar(40) | not null |  | marin |
| `model` | varchar(80) | null |  | per-business AI model override |
| `voice_path` | varchar(20) | not null |  | openai_sip |
| `handoff_phone` | varchar(20) | null |  | staff number for transfers |
| `transfers_enabled` | boolean | not null |  |  |
| `notify_phone` | varchar(20) | null |  | staff number for text alerts |
| `sms_from` | varchar(20) | null |  | business's own sending number (shared number used when set) |
| `takes_orders` | boolean | not null |  | ordering module on |
| `offers_pickup` | boolean | not null |  |  |
| `offers_delivery` | boolean | not null |  |  |
| `sms_order_confirmed` | boolean | not null |  | text switch |
| `sms_order_ready` | boolean | not null |  | text switch |
| `sms_order_cancelled` | boolean | not null |  | text switch |
| `prep_minutes` | integer | not null |  | default 20; sets orders.ready_by |
| `callback_on_drop` | boolean | not null |  | cut-off calls go to Return calls |
| `tax_rate_bps` | integer | not null |  | 887 = 8.87% |
| `large_order_cents` | integer | null |  | above this, involve staff |
| `transcript_retention_days` | integer | null |  | null = keep |
| `is_active` | boolean | not null |  | answering on or paused |
| `created_at` | timestamptz | not null |  |  |

### `phone_numbers`

Numbers that reach a business; the dialed number picks the business. Model: `PhoneNumber`.

| Column | Type | Null | Keys | Notes |
| --- | --- | --- | --- | --- |
| `id` | integer | not null | PK |  |
| `business_id` | integer | not null | FK IX | businesses.id, on delete CASCADE |
| `e164` | varchar(20) | not null | UQ | +13125550142 |
| `carrier` | varchar(20) | not null |  | telnyx |

### `staff_users`

Owner and staff logins (email codes, no passwords). Model: `StaffUser`.

| Column | Type | Null | Keys | Notes |
| --- | --- | --- | --- | --- |
| `id` | integer | not null | PK |  |
| `business_id` | integer | not null | FK IX | businesses.id, on delete CASCADE |
| `email` | varchar(254) | not null | UQ | one business per email |
| `name` | varchar(120) | null |  |  |
| `role` | varchar(20) | not null |  | owner \| staff |
| `last_login_at` | timestamptz | null |  |  |

### `faqs`

Saved answers the AI reads. Model: `Faq`.

| Column | Type | Null | Keys | Notes |
| --- | --- | --- | --- | --- |
| `id` | integer | not null | PK |  |
| `business_id` | integer | not null | FK IX | businesses.id, on delete CASCADE |
| `question` | text | not null |  |  |
| `answer` | text | not null |  |  |

## Catalog

What callers can order: sections, items, photos and options.

### `menu_categories`

Sections of the menu or catalog. Model: `CatalogCategory`.

| Column | Type | Null | Keys | Notes |
| --- | --- | --- | --- | --- |
| `id` | integer | not null | PK |  |
| `business_id` | integer | not null | FK IX | businesses.id, on delete CASCADE |
| `name` | varchar(120) | not null |  |  |
| `sort_order` | integer | not null |  |  |

### `menu_items`

Something callers can order: a dish, product or service. Model: `CatalogItem`.

| Column | Type | Null | Keys | Notes |
| --- | --- | --- | --- | --- |
| `id` | integer | not null | PK |  |
| `business_id` | integer | not null | FK IX | businesses.id, on delete CASCADE |
| `category_id` | integer | null | FK | menu_categories.id, on delete SET NULL |
| `external_id` | varchar(80) | null |  | the business's own code (POS, SKU) |
| `name` | varchar(160) | not null |  |  |
| `description` | text | null |  |  |
| `price_cents` | integer | not null |  |  |
| `is_available` | boolean | not null |  |  |
| `aliases` | json | not null |  | other names callers use |
| `tags` | json | not null |  | vegetarian, spicy, ... |
| `sort_order` | integer | not null |  |  |

### `menu_item_photos`

Which stored photo belongs to which item. The image itself is in Azure Blob Storage. Model: `CatalogItemPhoto`.

| Column | Type | Null | Keys | Notes |
| --- | --- | --- | --- | --- |
| `id` | integer | not null | PK |  |
| `business_id` | integer | not null | FK IX | businesses.id, on delete CASCADE |
| `item_id` | integer | not null | FK IX | menu_items.id, on delete CASCADE |
| `key` | varchar(200) | not null |  | blob name, 1200 px |
| `thumb_key` | varchar(200) | not null |  | blob name, 320 px |
| `width` | integer | not null |  |  |
| `height` | integer | not null |  |  |
| `position` | integer | not null |  | 0 = main photo |
| `created_at` | timestamptz | not null |  |  |

### `modifier_groups`

An option group on an item, e.g. Spice level. Model: `ModifierGroup`.

| Column | Type | Null | Keys | Notes |
| --- | --- | --- | --- | --- |
| `id` | integer | not null | PK |  |
| `menu_item_id` | integer | not null | FK IX | menu_items.id, on delete CASCADE |
| `name` | varchar(120) | not null |  |  |
| `min_select` | integer | not null |  | 1 = required |
| `max_select` | integer | not null |  |  |

### `modifiers`

One choice in an option group. Model: `Modifier`.

| Column | Type | Null | Keys | Notes |
| --- | --- | --- | --- | --- |
| `id` | integer | not null | PK |  |
| `group_id` | integer | not null | FK IX | modifier_groups.id, on delete CASCADE |
| `name` | varchar(120) | not null |  |  |
| `price_delta_cents` | integer | not null |  | extra charge |
| `is_available` | boolean | not null |  |  |

## Customers and calls

Who called, what was said, and who needs a person.

### `people`

A caller across VanakkamIQ, one per phone number. Only the name is shared between a restaurant's own line and the VanakkamIQ platform. Model: `Person`.

| Column | Type | Null | Keys | Notes |
| --- | --- | --- | --- | --- |
| `id` | integer | not null | PK |  |
| `phone` | varchar(20) | not null | UQ | E.164 |
| `name` | varchar(120) | null |  | latest name they confirmed, anywhere |
| `name_updated_at` | timestamptz | null |  |  |
| `preferred_language` | varchar(20) | null |  |  |
| `messaging_opt_out_at` | timestamptz | null |  | sent STOP |
| `address` | varchar(300) | null |  | saved location |
| `latitude` | float | null |  |  |
| `longitude` | float | null |  |  |
| `referral_code` | varchar(12) | null | UQ | their invite code |
| `referred_by_id` | integer | null | FK | people.id, on delete SET NULL |
| `created_at` | timestamptz | not null |  |  |

### `customers`

A caller as one business knows them. Unique per business and phone. Model: `Customer`.

Unique together: (business_id, phone).

| Column | Type | Null | Keys | Notes |
| --- | --- | --- | --- | --- |
| `id` | integer | not null | PK |  |
| `business_id` | integer | not null | FK IX UQ* | businesses.id, on delete CASCADE |
| `phone` | varchar(20) | not null | UQ* | unique together with business_id |
| `person_id` | integer | null | FK IX | people.id, on delete SET NULL |
| `name` | varchar(120) | null |  |  |
| `preferred_language` | varchar(20) | null |  |  |
| `notes` | text | null |  | staff notes the AI reads |
| `order_count` | integer | not null |  |  |
| `last_order_id` | integer | null |  | orders.id, plain number: no foreign key |
| `last_call_at` | timestamptz | null |  |  |
| `created_at` | timestamptz | not null |  |  |

### `conversations`

One call (later also a chat). Model: `Conversation`.

| Column | Type | Null | Keys | Notes |
| --- | --- | --- | --- | --- |
| `id` | integer | not null | PK |  |
| `business_id` | integer | null | FK IX | businesses.id, on delete CASCADE; empty = VanakkamIQ common number |
| `source` | varchar(20) | not null |  | restaurant_line \| vanakkamiq |
| `state` | json | null |  | chat: chosen restaurant, cart, last options |
| `last_message_at` | timestamptz | null |  | chat: last message |
| `customer_id` | integer | null | FK | customers.id, on delete SET NULL |
| `channel` | varchar(20) | not null |  | voice \| whatsapp \| sms |
| `provider` | varchar(40) | not null |  | openai_realtime |
| `provider_call_id` | varchar(120) | null | IX | OpenAI call id |
| `caller_phone` | varchar(20) | null |  |  |
| `dialed_number` | varchar(20) | null |  |  |
| `routed_by` | varchar(40) | null |  | X-Called-Number, single business, ... |
| `status` | varchar(20) | not null | IX | active \| completed \| escalated \| abandoned \| dropped \| failed |
| `summary` | text | null |  | AI summary |
| `started_at` | timestamptz | not null |  |  |
| `ended_at` | timestamptz | null |  |  |

### `conversation_events`

The transcript line by line, plus tool calls. Model: `ConversationEvent`.

| Column | Type | Null | Keys | Notes |
| --- | --- | --- | --- | --- |
| `id` | integer | not null | PK |  |
| `conversation_id` | integer | not null | FK IX | conversations.id, on delete CASCADE |
| `role` | varchar(20) | not null |  | caller \| agent \| tool \| system |
| `text` | text | null |  |  |
| `tool_name` | varchar(80) | null |  |  |
| `data` | json | null |  | tool arguments and result |
| `created_at` | timestamptz | not null |  |  |

### `handoffs`

A transfer to staff or a Return calls request. Model: `Handoff`.

| Column | Type | Null | Keys | Notes |
| --- | --- | --- | --- | --- |
| `id` | integer | not null | PK |  |
| `business_id` | integer | null | FK IX | businesses.id, on delete CASCADE; empty = a message for VanakkamIQ |
| `conversation_id` | integer | not null | FK IX | conversations.id, on delete CASCADE |
| `reason` | text | not null |  |  |
| `outcome` | varchar(30) | not null |  | transferring \| callback_requested \| failed |
| `kind` | varchar(20) | null |  | dropped = cut off mid-order |
| `target` | varchar(60) | null |  |  |
| `callback_name` | varchar(120) | null |  |  |
| `callback_phone` | varchar(20) | null |  |  |
| `message` | text | null |  |  |
| `created_at` | timestamptz | not null |  |  |
| `resolved_at` | timestamptz | null |  | staff marked called back |
| `resolved_by` | varchar(254) | null |  |  |

### `credit_entries`

VanakkamIQ order credit as a ledger: sign-up and referral rewards (+), spending (-). Model: `CreditEntry`.

| Column | Type | Null | Keys | Notes |
| --- | --- | --- | --- | --- |
| `id` | integer | not null | PK |  |
| `person_id` | integer | not null | FK IX | people.id, on delete CASCADE |
| `amount_cents` | integer | not null |  |  |
| `kind` | varchar(20) | not null |  | signup \| referral \| referral_2 \| redeemed |
| `status` | varchar(20) | not null |  | pending \| released \| void |
| `order_id` | integer | null | FK | orders.id, on delete SET NULL |
| `source_person_id` | integer | null | FK | people.id (whose order earned it), on delete SET NULL |
| `note` | varchar(200) | null |  |  |
| `created_at` | timestamptz | not null |  |  |
| `released_at` | timestamptz | null |  |  |

## Orders

Confirmed and draft orders with their lines.

### `orders`

A cart while the call runs, then a confirmed order. Number unique per business. Model: `Order`.

Unique together: (business_id, number).

| Column | Type | Null | Keys | Notes |
| --- | --- | --- | --- | --- |
| `id` | integer | not null | PK |  |
| `business_id` | integer | not null | FK IX UQ* | businesses.id, on delete CASCADE |
| `conversation_id` | integer | null | FK | conversations.id, on delete SET NULL |
| `customer_id` | integer | null | FK | customers.id, on delete SET NULL |
| `number` | integer | null | UQ* | 1001, 1002, ... set on confirm |
| `source` | varchar(20) | not null |  | restaurant_line \| vanakkamiq |
| `channel` | varchar(20) | not null |  | call \| sms \| whatsapp \| whatsapp_call |
| `status` | varchar(20) | not null | IX | draft \| confirmed \| in_progress \| ready \| completed \| cancelled |
| `status_updated_at` | timestamptz | null |  |  |
| `ready_by` | timestamptz | null |  | confirmed_at + prep_minutes |
| `public_token` | varchar(40) | null | UQ IX | the /o/<token> order page |
| `fulfillment` | varchar(20) | not null |  | pickup \| delivery |
| `customer_name` | varchar(120) | null |  |  |
| `customer_phone` | varchar(20) | null |  |  |
| `delivery_address` | varchar(300) | null |  |  |
| `requested_time` | varchar(60) | null |  | free text |
| `notes` | text | null |  |  |
| `subtotal_cents` | integer | not null |  |  |
| `tax_cents` | integer | not null |  |  |
| `total_cents` | integer | not null |  |  |
| `created_at` | timestamptz | not null |  |  |
| `confirmed_at` | timestamptz | null |  |  |

### `order_items`

Order lines, with name and price copied at order time. Model: `OrderItem`.

| Column | Type | Null | Keys | Notes |
| --- | --- | --- | --- | --- |
| `id` | integer | not null | PK |  |
| `order_id` | integer | not null | FK IX | orders.id, on delete CASCADE |
| `menu_item_id` | integer | null | FK | menu_items.id, on delete SET NULL |
| `name` | varchar(160) | not null |  | snapshot |
| `quantity` | integer | not null |  |  |
| `unit_price_cents` | integer | not null |  | base + options |
| `modifiers` | json | not null |  | [{name, price_delta_cents}] |
| `special_instructions` | text | null |  |  |
| `line_total_cents` | integer | not null |  |  |

## Platform

VanakkamIQ's own operators, sign-in codes and website leads. Not tied to a business.

### `platform_admins`

VanakkamIQ operators. Model: `PlatformAdmin`.

| Column | Type | Null | Keys | Notes |
| --- | --- | --- | --- | --- |
| `id` | integer | not null | PK |  |
| `email` | varchar(254) | not null | UQ |  |
| `name` | varchar(120) | null |  |  |
| `created_at` | timestamptz | not null |  |  |

### `otp_challenges`

The latest sign-in code per email and audience (hashed). Model: `OtpChallenge`.

Unique together: (email, audience).

| Column | Type | Null | Keys | Notes |
| --- | --- | --- | --- | --- |
| `id` | integer | not null | PK |  |
| `email` | varchar(254) | not null | UQ* | unique together with audience |
| `audience` | varchar(20) | not null | UQ* | platform \| staff |
| `code_sha256` | varchar(64) | not null |  | hash of the 6-digit code |
| `attempts` | integer | not null |  |  |
| `sent_at` | timestamptz | not null |  |  |
| `expires_at` | timestamptz | not null |  |  |

### `demo_requests`

Book a demo form on the website. Model: `DemoRequest`.

| Column | Type | Null | Keys | Notes |
| --- | --- | --- | --- | --- |
| `id` | integer | not null | PK |  |
| `name` | varchar(200) | not null |  |  |
| `business_name` | varchar(200) | not null |  |  |
| `business_type` | varchar(40) | null |  |  |
| `email` | varchar(320) | null |  |  |
| `phone` | varchar(40) | null |  |  |
| `message` | text | null |  |  |
| `status` | varchar(20) | not null | IX | new \| contacted \| onboarded \| closed |
| `email_sent` | boolean | not null |  |  |
| `notes` | text | null |  |  |
| `created_at` | timestamptz | not null |  |  |

### `inbound_messages`

Every WhatsApp / SMS message id seen once, so a repeated webhook is handled once. Model: `InboundMessage`.

| Column | Type | Null | Keys | Notes |
| --- | --- | --- | --- | --- |
| `id` | integer | not null | PK |  |
| `channel` | varchar(20) | not null |  | whatsapp \| sms |
| `external_id` | varchar(200) | not null | UQ |  |
| `received_at` | timestamptz | not null |  |  |

`alembic_version` (not shown) records the last migration applied.

Keep this file in step with `app/db/models.py` when a migration adds or changes a table.
