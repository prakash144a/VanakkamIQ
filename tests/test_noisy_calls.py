"""Noisy calls (driving, street, people nearby): noise reduction, tunable turn detection, and a prompt rule."""

import json

import httpx
import respx

from app.voice.session_config import build_realtime_session, turn_detection
from tests.test_call_flow import ACCEPT, end_call, start_call


def test_turn_detection_modes():
    assert turn_detection() == {"type": "semantic_vad", "eagerness": "auto", "create_response": True,
                                "interrupt_response": True}
    server = turn_detection("server", threshold=0.75, silence_ms=700)
    assert server["type"] == "server_vad" and server["threshold"] == 0.75 and server["silence_duration_ms"] == 700


def test_noise_reduction_can_be_off():
    on = build_realtime_session(model="m", instructions="i", voice="v", tools=[], transcription_model="t")
    assert on["audio"]["input"]["noise_reduction"] == {"type": "near_field"}
    off = build_realtime_session(model="m", instructions="i", voice="v", tools=[], transcription_model="t",
                                 noise_reduction="")
    assert "noise_reduction" not in off["audio"]["input"]


@respx.mock
async def test_calls_use_the_noise_settings(services):
    services.settings.realtime_noise_reduction = "far_field"
    services.settings.realtime_turn_detection = "server"
    services.settings.realtime_vad_threshold = 0.7
    accept = respx.post(url__regex=ACCEPT).mock(return_value=httpx.Response(200))
    _, task, conn = await start_call(services, "rtc_noisy", "+15551230000")
    sent = json.loads(accept.calls.last.request.content)
    assert sent["audio"]["input"]["noise_reduction"] == {"type": "far_field"}
    assert sent["audio"]["input"]["turn_detection"]["type"] == "server_vad"
    assert sent["audio"]["input"]["turn_detection"]["threshold"] == 0.7
    assert "# Noisy lines" in sent["instructions"]
    await end_call(conn, task)
