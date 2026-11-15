"""Incoming messages to the VanakkamIQ common number: WhatsApp (Meta webhook) and SMS (Telnyx webhook).

Both are checked (Meta: app-secret signature; Telnyx: Ed25519 signature), de-duplicated by message id,
answered with 200 at once, and handled in the background by the chat agent.
"""

import json
import logging

from fastapi import APIRouter, BackgroundTasks, HTTPException, Request
from fastapi.responses import PlainTextResponse
from sqlalchemy.exc import IntegrityError

from app.channels.render import numbered
from app.channels.whatsapp import Incoming, parse_webhook, valid_signature
from app.core.platform import platform_numbers
from app.db.models import InboundMessage
from app.telephony.telnyx_routing import verify_telnyx_signature
from app.voice.sip_headers import normalize_e164

log = logging.getLogger(__name__)
router = APIRouter()


async def first_time(services, channel: str, external_id: str) -> bool:
    async with services.session_factory() as db:
        db.add(InboundMessage(channel=channel, external_id=f"{channel}:{external_id}"[:200]))
        try:
            await db.commit()
        except IntegrityError:
            return False
    return True


@router.get("/whatsapp/webhook")
async def whatsapp_verify(request: Request) -> PlainTextResponse:
    """Meta's one-time check when the webhook URL is saved in the app dashboard."""
    token = request.app.state.services.settings.whatsapp_verify_token
    q = request.query_params
    if token and q.get("hub.mode") == "subscribe" and q.get("hub.verify_token") == token:
        return PlainTextResponse(q.get("hub.challenge", ""))
    raise HTTPException(status_code=403)


async def _whatsapp_reply(services, msg: Incoming) -> None:
    text = msg.text
    if msg.image_id and services.whatsapp is not None:
        described = None
        try:
            media = await services.whatsapp.download_media(msg.image_id)
            if media is not None:
                described = await services.chat.model.describe_image(*media)
        except Exception:  # noqa: BLE001 - still answer, without the photo
            log.warning("Couldn't read a WhatsApp photo", exc_info=True)
        text = (f"[Sent a photo of: {described}] {text}" if described else f"[Sent a photo we couldn't read] {text}").strip()
    reply = await services.chat.handle("whatsapp", msg.phone, text, profile_name=msg.profile_name,
                                       location=msg.location)
    if reply is None:
        return
    if services.whatsapp is None:
        log.info("WhatsApp reply not sent: WhatsApp isn't configured")
        return
    try:
        if reply.image_url:
            await services.whatsapp.send_image(msg.phone, reply.image_url)
        await services.whatsapp.send_reply(msg.phone, reply)
    except Exception:  # noqa: BLE001
        log.exception("WhatsApp reply failed")


@router.post("/whatsapp/webhook")
async def whatsapp_incoming(request: Request, background: BackgroundTasks) -> dict:
    services = request.app.state.services
    body = await request.body()
    if not valid_signature(services.settings.whatsapp_app_secret, body,
                           request.headers.get("x-hub-signature-256", "")):
        log.warning("Rejected a WhatsApp webhook with a missing or bad signature")
        raise HTTPException(status_code=403)
    for msg in parse_webhook(json.loads(body or b"{}")):
        if await first_time(services, "whatsapp", msg.message_id):
            background.add_task(_whatsapp_reply, services, msg)
    return {"ok": True}


async def _sms_reply(services, phone: str, our_number: str, text: str) -> None:
    reply = await services.chat.handle("sms", phone, text)
    if reply is None or services.telnyx is None:
        return
    try:
        text = numbered(reply) + (f"\nPhoto: {reply.image_url}" if reply.image_url else "")
        await services.telnyx.send_sms(our_number, phone, text)
    except Exception:  # noqa: BLE001
        log.exception("SMS reply failed")


@router.post("/sms/webhook")
async def sms_incoming(request: Request, background: BackgroundTasks) -> dict:
    """Telnyx messaging webhook (the messaging profile of the common number)."""
    services = request.app.state.services
    settings = services.settings
    body = await request.body()
    if not settings.telnyx_public_key or not verify_telnyx_signature(
        settings.telnyx_public_key, request.headers.get("telnyx-signature-ed25519", ""),
        request.headers.get("telnyx-timestamp", "0"), body,
    ):
        raise HTTPException(status_code=400, detail="bad signature")
    data = (json.loads(body or b"{}") or {}).get("data") or {}
    if data.get("event_type") != "message.received":
        return {"ignored": data.get("event_type")}
    payload = data.get("payload") or {}
    phone = normalize_e164(str((payload.get("from") or {}).get("phone_number") or ""))
    ours = normalize_e164(str(((payload.get("to") or [{}])[0] or {}).get("phone_number") or ""))
    if ours not in platform_numbers(settings) or not phone:
        return {"ignored": "not the VanakkamIQ number"}
    if await first_time(services, "sms", str(payload.get("id") or data.get("id") or "")):
        background.add_task(_sms_reply, services, phone, ours, str(payload.get("text") or ""))
    return {"ok": True}
