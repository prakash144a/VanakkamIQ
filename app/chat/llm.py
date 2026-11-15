"""A text model with tools, over the OpenAI Chat Completions API (no SDK, like the rest of the app)."""

import json
import logging
from dataclasses import dataclass, field

import httpx

from app.agent.tools import Tool

log = logging.getLogger(__name__)

# Every final answer is a short message plus the tap options to show with it.
REPLY_SCHEMA = {
    "type": "object",
    "properties": {
        "text": {"type": "string", "description": "The message to the customer"},
        "options": {"type": "array", "items": {"type": "string"},
                    "description": "0-10 short choices the customer can tap (each 20 characters or less when possible)"},
        "ask_location": {"type": "boolean", "description": "True to show a one-tap 'send my location' button (WhatsApp)"},
    },
    "required": ["text", "options", "ask_location"],
    "additionalProperties": False,
}


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict


@dataclass
class ModelTurn:
    message: dict  # the assistant message, as the API returned it (kept for the next request)
    tool_calls: list[ToolCall] = field(default_factory=list)
    reply: dict | None = None  # {"text", "options"} when there are no tool calls


class ChatModel:
    def __init__(self, http: httpx.AsyncClient, api_key: str, base_url: str, model: str) -> None:
        self._http = http
        self._api_key = api_key
        self._url = f"{base_url.rstrip('/')}/chat/completions"
        self.model = model

    @property
    def configured(self) -> bool:
        return bool(self._api_key and self.model)

    async def describe_image(self, data: bytes, mime: str) -> str | None:
        """A short description of a food photo, used as a search ("crispy dosa with chutney")."""
        import base64
        resp = await self._http.post(self._url, headers={"Authorization": f"Bearer {self._api_key}"}, timeout=45.0, json={
            "model": self.model, "store": False, "max_tokens": 60, "messages": [{"role": "user", "content": [
                {"type": "text", "text": "Describe the dish in this photo in one short phrase for a food search: name "
                                         "it if you recognize it, plus its main features. If it isn't food, say "
                                         "'not food'."},
                {"type": "image_url", "image_url": {"url": f"data:{mime};base64,{base64.b64encode(data).decode()}"}},
            ]}]})
        resp.raise_for_status()
        text = " ".join((resp.json()["choices"][0]["message"].get("content") or "").split())
        return text[:200] or None

    async def turn(self, messages: list[dict], tools: list[Tool]) -> ModelTurn:
        resp = await self._http.post(self._url, headers={"Authorization": f"Bearer {self._api_key}"}, timeout=45.0, json={
            "model": self.model, "messages": messages, "store": False,
            "tools": [{"type": "function", "function": {"name": t.name, "description": t.description,
                                                        "parameters": t.parameters}} for t in tools],
            "response_format": {"type": "json_schema", "json_schema": {"name": "reply", "strict": True,
                                                                        "schema": REPLY_SCHEMA}},
        })
        resp.raise_for_status()
        message = resp.json()["choices"][0]["message"]
        calls = []
        for call in message.get("tool_calls") or []:
            try:
                arguments = json.loads(call["function"].get("arguments") or "{}")
            except json.JSONDecodeError:
                arguments = {}
            calls.append(ToolCall(call["id"], call["function"]["name"], arguments))
        if calls:
            return ModelTurn(message, calls)
        try:
            reply = json.loads(message.get("content") or "{}")
        except json.JSONDecodeError:
            reply = {"text": message.get("content") or "", "options": []}
        return ModelTurn(message, reply={"text": str(reply.get("text") or ""),
                                         "options": [str(o) for o in reply.get("options") or []][:10],
                                         "ask_location": bool(reply.get("ask_location"))})
