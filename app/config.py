from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "dev"
    # The VanakkamIQ common number (Phase 2): calls to these numbers reach the VanakkamIQ ordering
    # assistant instead of one restaurant. Comma-separated; empty = not in use yet.
    platform_numbers: str = ""
    platform_name: str = "VanakkamIQ"
    platform_timezone: str = "America/Los_Angeles"
    platform_language: str = "en-US"
    platform_voice: str = "marin"
    platform_greeting: str = ""  # optional opening line; default: "Vanakkam! Thanks for calling VanakkamIQ..."
    platform_call_notice: str = ""  # optional; default: AI assistant + transcribed
    # Orders through the VanakkamIQ number: pickup only and pay at the restaurant for now (decided 2026-11-15).
    # Delivery (courier) and paying in the chat are pending; a restaurant's own line keeps its own settings.
    platform_delivery_enabled: bool = False
    # WhatsApp Cloud API (Meta, direct) for the common number (Phase 3); empty = off
    whatsapp_phone_number_id: str = ""
    whatsapp_access_token: str = ""
    whatsapp_app_secret: str = ""  # checks Meta's webhook signatures
    whatsapp_verify_token: str = ""  # you choose it; Meta sends it back when the webhook is saved
    whatsapp_api_version: str = "v21.0"
    whatsapp_number: str = ""  # shown in restaurant links and QR codes (default: first PLATFORM_NUMBERS)
    openai_chat_model: str = "gpt-4.1-mini"  # the chat agent (WhatsApp, SMS)
    chat_cart_minutes: int = 120  # a cart idle this long is cleared
    # Discovery (Phase 5): Azure Maps turns addresses and ZIP codes into places; empty = no distances
    azure_maps_key: str = ""
    discovery_radius_miles: float = 15.0
    # Referrals and credits (Phase 6): off until the programme's terms have had a legal review
    referrals_enabled: bool = False
    referral_signup_cents: int = 1000
    referral_direct_cents: int = 500
    referral_second_cents: int = 200
    referral_levels: int = 2
    referral_min_order_cents: int = 1500
    referral_monthly_cap_cents: int = 5000
    referral_terms_url: str = ""
    # WhatsApp updates more than 24 h after the customer's last message need an approved template
    whatsapp_template_order_update: str = ""  # e.g. "order_update" with body {{1}} {{2}} {{3}}
    whatsapp_template_language: str = "en_US"
    sms_cost_cents: float = 0.7  # per text, each way: for the cost report
    # AI-generated menu photos ("photo_prompt" in the menu JSON file)
    openai_image_model: str = "gpt-image-2"
    openai_image_quality: str = "medium"  # low | medium | high
    # Menu photos: Azure Blob Storage when set (signed in with the managed identity), else a local folder
    media_storage_url: str = ""
    media_container: str = "media"
    azure_client_id: str = ""  # the user-assigned managed identity's client id
    media_dir: str = "media-local"
    log_level: str = "INFO"
    database_url: str = "sqlite+aiosqlite:///./vanakkamiq.db"
    # PostgreSQL only: keep VanakkamIQ's tables in their own schema inside a shared database.
    # Empty = the database's default schema (public).
    database_schema: str = ""
    public_base_url: str = "http://localhost:8000"
    # Custom domains (optional): the business dashboard and the platform admin each get their
    # own address; the default Azure address still serves the OpenAI webhook and health check.
    owner_host: str = ""  # e.g. owner.vanakkamiq.nativemindsai.com
    site_host: str = ""  # the public website, e.g. vanakkamiq.nativemindsai.com
    admin_host: str = ""  # e.g. admin.vanakkamiq.nativemindsai.com
    secret_key: str = "change-me"

    # OpenAI Realtime over SIP
    openai_api_key: str = ""
    openai_project_id: str = ""
    openai_webhook_secret: str = ""
    openai_realtime_model: str = "gpt-realtime-2.1"
    openai_transcription_model: str = "gpt-4o-transcribe"
    # Noisy calls (car, street, people talking nearby). Noise reduction: near_field (phone at the ear),
    # far_field (speakerphone / car hands-free) or empty for off.
    realtime_noise_reduction: str = "near_field"
    # Turn detection: "semantic" (the model judges when the caller is done; eagerness low/medium/high/auto)
    # or "server" (voice-activity detector; raise the threshold, 0 to 1, to ignore more background sound).
    realtime_turn_detection: str = "semantic"
    realtime_vad_eagerness: str = "auto"
    realtime_vad_threshold: float = 0.6
    realtime_vad_silence_ms: int = 600
    # AI-written call summaries (one small text-model call per finished call; off = rule-based summary)
    ai_summaries: bool = True
    openai_summary_model: str = "gpt-4.1-mini"
    openai_base_url: str = "https://api.openai.com/v1"
    openai_realtime_ws_url: str = "wss://api.openai.com/v1/realtime"

    # Telnyx
    telnyx_api_key: str = ""
    # The one VanakkamIQ number (a verified toll-free number) every business's texts come from.
    # Empty = each business's own number (needs 10DLC registration per business).
    sms_from: str = ""
    telnyx_base_url: str = "https://api.telnyx.com/v2"
    # Voice API public key (Telnyx portal → Keys & Credentials → Public Key). Set it to route calls
    # through the app so the dialed number reaches OpenAI (milestone 6b, app/telephony/telnyx_routing.py).
    telnyx_public_key: str = ""

    # SIP headers searched, in order, for the number the caller dialed.
    sip_called_number_headers: list[str] = ["X-Called-Number", "Diversion", "P-Called-Party-ID", "To"]
    # If no header holds the dialed number and exactly one active business has a number, use it.
    single_business_fallback: bool = True

    # Seconds to wait after the AI's last words before hanging up / transferring,
    # so the goodbye or "connecting you now" is heard.
    hangup_delay_seconds: float = 4.0
    transfer_delay_seconds: float = 2.5
    max_call_seconds: float = 1200.0  # safety limit: hang up after 20 minutes

    # On shutdown, how long to let active calls finish.
    shutdown_grace_seconds: float = 300.0

    # Email (Azure Communication Services): sign-in codes. Same setup as EverMindIQ.
    acs_connection_string: str = ""  # endpoint=https://x.communication.azure.com/;accesskey=...
    acs_sender: str = "DoNotReply@nativemindsai.com"
    # Website "Book a demo" requests are emailed here (reply goes straight to the visitor).
    demo_request_to: str = "info@nativemindsai.com"

    # Sign-in codes (passwordless login for platform admins and business staff)
    otp_ttl_seconds: int = 600
    otp_max_attempts: int = 5
    otp_resend_cooldown_seconds: int = 60
    otp_code_length: int = 6
    # Local dev only (APP_ENV=dev, no email configured): pin every code to this value.
    # Ignored everywhere else; see app/auth/otp.py.
    mock_otp_code: str = ""
    # How long a signed-in session lasts without activity (each visit extends it).
    session_days: int = 30

    # Usage page: rough AI cost per call minute (OpenAI Realtime audio), in cents.
    ai_cost_cents_per_minute: int = 10
    # How often to delete transcripts past each business's retention period.
    retention_check_hours: float = 6.0

    @property
    def is_dev(self) -> bool:
        return self.app_env == "dev"

    @property
    def email_configured(self) -> bool:
        return bool(self.acs_connection_string and self.acs_sender)


@lru_cache
def get_settings() -> Settings:
    return Settings()
