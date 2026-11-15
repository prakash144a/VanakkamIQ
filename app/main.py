import asyncio
import contextlib
import logging
from contextlib import asynccontextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker
from starlette.middleware.sessions import SessionMiddleware

from app import media_routes, site_routes
from app.admin import dashboard_routes, platform_routes, public_routes
from app.agent.call_manager import CallManager, ConnectionFactory
from app.agent.summary import Summarizer
from app.auth.email import EmailService
from app.auth.otp import OtpService
from app.channels.whatsapp import WhatsAppClient
from app.chat import routes as chat_routes
from app.chat.engine import ChatEngine
from app.chat.llm import ChatModel
from app.config import Settings, get_settings
from app.core.geo import Geocoder, set_geocoder
from app.core import platform as platform_config
from app.core import referrals
from app.core.people import chat_window_open, is_opted_out
from app.db.session import make_engine, make_session_factory
from app.events import EventBus
from app.hosts import redirect_for
from app.media import MediaStore, build_media_store
from app.notify.sms import Notifier
from app.retention import retention_loop
from app.telephony.telnyx import TelnyxClient
from app.telephony import telnyx_routing
from app.voice.openai_sip import webhook
from app.voice.openai_sip.calls_api import RealtimeCallsAPI
from app.voice.openai_sip.connection import OpenAISipConnection


@dataclass
class Services:
    settings: Settings
    engine: AsyncEngine
    session_factory: async_sessionmaker
    http: httpx.AsyncClient
    bus: EventBus
    notifier: Notifier
    calls_api: RealtimeCallsAPI
    call_manager: CallManager
    otp: OtpService
    telnyx: TelnyxClient | None = None
    media: MediaStore | None = None
    chat: ChatEngine | None = None
    whatsapp: WhatsAppClient | None = None


def build_services(settings: Settings, connection_factory: ConnectionFactory | None = None) -> Services:
    engine = make_engine(settings.database_url, settings.database_schema)
    session_factory = make_session_factory(engine)
    http = httpx.AsyncClient()
    bus = EventBus()
    telnyx = TelnyxClient(http, settings.telnyx_api_key, settings.telnyx_base_url) if settings.telnyx_api_key else None
    # Order links in texts point at the public website when it has its own address.
    link_base = f"https://{settings.site_host}" if settings.site_host else settings.public_base_url
    whatsapp = (WhatsAppClient(http, settings.whatsapp_phone_number_id, settings.whatsapp_access_token,
                               settings.whatsapp_api_version)
                if settings.whatsapp_phone_number_id and settings.whatsapp_access_token else None)

    async def opted_out(phone: str) -> bool:
        async with session_factory() as db:
            return await is_opted_out(db, phone)

    async def window_open(phone: str) -> bool:
        async with session_factory() as db:
            return await chat_window_open(db, phone)

    notifier = Notifier(telnyx, link_base, settings.sms_from, whatsapp=whatsapp, opted_out=opted_out,
                        window_open=window_open, template=settings.whatsapp_template_order_update,
                        template_language=settings.whatsapp_template_language)
    referrals.configure(settings)
    platform_config.configure(settings)
    set_geocoder(Geocoder(http, settings.azure_maps_key), settings.discovery_radius_miles)
    calls_api = RealtimeCallsAPI(http, settings.openai_api_key, settings.openai_base_url)
    if connection_factory is None:
        def connection_factory(call_id: str) -> OpenAISipConnection:
            return OpenAISipConnection(call_id, calls_api, settings.openai_api_key, settings.openai_realtime_ws_url)
    call_manager = CallManager(
        settings=settings, session_factory=session_factory, calls_api=calls_api,
        connection_factory=connection_factory, bus=bus, notifier=notifier, telnyx=telnyx,
        summarizer=Summarizer(http, settings.openai_api_key, settings.openai_base_url, settings.openai_summary_model,
                              settings.ai_summaries),
    )
    otp = OtpService(settings, EmailService(http, settings.acs_connection_string, settings.acs_sender))
    chat = ChatEngine(settings, session_factory,
                      ChatModel(http, settings.openai_api_key, settings.openai_base_url, settings.openai_chat_model),
                      notifier, bus)
    return Services(settings, engine, session_factory, http, bus, notifier, calls_api, call_manager, otp, telnyx,
                    build_media_store(settings, http), chat, whatsapp)


def create_app(settings: Settings | None = None, connection_factory: ConnectionFactory | None = None) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(level=settings.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    if settings.app_env == "production":
        if settings.secret_key == "change-me" or len(settings.secret_key) < 32:
            raise RuntimeError("Set SECRET_KEY to a long random value (32+ characters) in production.")
        if settings.database_url.startswith("sqlite"):
            raise RuntimeError("Set DATABASE_URL to the PostgreSQL database in production.")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        services = build_services(settings, connection_factory)
        app.state.services = services
        retention = None
        if settings.app_env != "test":
            retention = asyncio.create_task(retention_loop(services.session_factory, settings.retention_check_hours))
        try:
            yield
        finally:
            if retention is not None:
                retention.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await retention
            await services.call_manager.shutdown(settings.shutdown_grace_seconds)
            await services.http.aclose()
            await services.engine.dispose()

    app = FastAPI(title="VanakkamIQ", lifespan=lifespan)
    app.add_middleware(
        SessionMiddleware, secret_key=settings.secret_key, session_cookie="viq_session",
        same_site="lax", https_only=settings.app_env == "production",
        max_age=settings.session_days * 86400,  # re-sent on every response, so active sessions stay signed in
    )
    @app.middleware("http")
    async def domains(request, call_next):
        target = redirect_for(settings, request.headers.get("host", ""), request.method, request.url.path,
                              request.url.query)
        if target:
            return RedirectResponse(target, status_code=308 if target.startswith("https://") else 307)
        return await call_next(request)

    app.mount("/static", StaticFiles(directory=Path(__file__).parent / "admin" / "static"), name="static")
    app.include_router(webhook.router)
    app.include_router(telnyx_routing.router)
    app.include_router(platform_routes.router)
    app.include_router(dashboard_routes.router)
    app.include_router(public_routes.router)
    app.include_router(site_routes.router)
    app.include_router(media_routes.router)
    app.include_router(chat_routes.router)

    @app.get("/healthz")
    async def healthz() -> dict:
        async with app.state.services.session_factory() as db:
            await db.execute(text("SELECT 1"))
        return {"ok": True, "active_calls": len(app.state.services.call_manager.active)}

    return app


app = create_app()
