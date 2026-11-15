"""WhatsApp Cloud API (Meta, direct): send replies, check and read incoming webhooks."""

import hashlib
import hmac
import logging
from dataclasses import dataclass

import httpx

from app.channels.render import Reply, whatsapp_payload

log = logging.getLogger(__name__)


class WhatsAppClient:
    def __init__(self, http: httpx.AsyncClient, phone_number_id: str, access_token: str,
                 api_version: str = "v21.0", base_url: str = "https://graph.facebook.com") -> None:
        self._http = http
        self._url = f"{base_url.rstrip('/')}/{api_version}/{phone_number_id}/messages"
        self._headers = {"Authorization": f"Bearer {access_token}"}

    async def _post(self, payload: dict) -> None:
        resp = await self._http.post(self._url, json=payload, headers=self._headers, timeout=15.0)
        if resp.status_code >= 300:
            log.error("WhatsApp send to ***%s failed: %s %s", str(payload.get("to"))[-4:], resp.status_code, resp.text[:300])
            resp.raise_for_status()

    async def send_reply(self, to: str, reply: Reply) -> None:
        await self._post(whatsapp_payload(to, reply))

    async def send_text(self, to: str, text: str) -> None:
        await self._post(whatsapp_payload(to, Reply(text)))

    async def send_template(self, to: str, name: str, language: str, params: list[str]) -> None:
        """An approved template: the only way to message a customer 24 hours after their last message."""
        await self._post({"messaging_product": "whatsapp", "to": to.lstrip("+"), "type": "template", "template": {
            "name": name, "language": {"code": language},
            "components": [{"type": "body", "parameters": [{"type": "text", "text": p} for p in params]}]}})

    async def download_media(self, media_id: str, max_bytes: int = 5 * 1024 * 1024) -> tuple[bytes, str] | None:
        """A photo the customer sent: look up its download address, then fetch it (both need the token)."""
        base = self._url.rsplit("/", 2)[0]
        meta = await self._http.get(f"{base}/{media_id}", headers=self._headers, timeout=15.0)
        if meta.status_code >= 300:
            return None
        info = meta.json()
        data = await self._http.get(info.get("url", ""), headers=self._headers, timeout=30.0)
        if data.status_code >= 300 or len(data.content) > max_bytes:
            return None
        return data.content, info.get("mime_type") or "image/jpeg"

    async def send_image(self, to: str, image_url: str, caption: str = "") -> None:
        await self._post({"messaging_product": "whatsapp", "to": to.lstrip("+"), "type": "image",
                          "image": {"link": image_url, **({"caption": caption[:1024]} if caption else {})}})


def valid_signature(app_secret: str, body: bytes, header: str) -> bool:
    """Meta signs each webhook body with the app secret: X-Hub-Signature-256: sha256=<hex>."""
    if not app_secret or not header.startswith("sha256="):
        return False
    expected = hmac.new(app_secret.encode(), body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.removeprefix("sha256="))


@dataclass
class Incoming:
    message_id: str
    phone: str  # +E.164
    text: str
    profile_name: str | None = None
    location: tuple[float, float] | None = None
    image_id: str | None = None  # a photo: download it, then describe it


def parse_webhook(body: dict) -> list[Incoming]:
    """The customer messages in one webhook (status updates and other events are ignored)."""
    found: list[Incoming] = []
    for entry in body.get("entry") or []:
        for change in entry.get("changes") or []:
            value = change.get("value") or {}
            names = {c.get("wa_id"): (c.get("profile") or {}).get("name") for c in value.get("contacts") or []}
            for m in value.get("messages") or []:
                kind, sender = m.get("type"), m.get("from") or ""
                text, location = "", None
                if kind == "text":
                    text = (m.get("text") or {}).get("body", "")
                elif kind == "interactive":
                    inter = m.get("interactive") or {}
                    picked = inter.get("button_reply") or inter.get("list_reply") or {}
                    text = picked.get("title", "")
                elif kind == "button":  # a quick-reply button on a template message
                    text = (m.get("button") or {}).get("text", "")
                elif kind == "image":
                    image = m.get("image") or {}
                    text = image.get("caption") or ""
                    if image.get("id"):
                        found.append(Incoming(m["id"], "+" + sender.lstrip("+"), text, names.get(sender),
                                              image_id=image["id"]))
                        continue
                elif kind == "location":
                    loc = m.get("location") or {}
                    if "latitude" in loc and "longitude" in loc:
                        location = (float(loc["latitude"]), float(loc["longitude"]))
                        text = "[Shared their location]"
                else:
                    text = f"[Sent a {kind or 'message'} we can't read yet]"
                if sender and m.get("id"):
                    found.append(Incoming(m["id"], "+" + sender.lstrip("+"), text, names.get(sender), location))
    return found
