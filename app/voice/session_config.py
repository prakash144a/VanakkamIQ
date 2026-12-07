"""Build the session config sent when accepting an OpenAI Realtime SIP call."""

from app.agent.tools import Tool


def turn_detection(mode: str = "semantic", eagerness: str = "auto", threshold: float = 0.6,
                   silence_ms: int = 600, prefix_ms: int = 300) -> dict:
    """When the caller has started and finished speaking.

    semantic: the model judges when the caller has finished a thought (eagerness low waits longer).
    server: a plain voice-activity detector; a higher threshold (0 to 1) ignores quieter sounds such as
    traffic or people talking near the caller, so noise doesn't cut the agent off mid-sentence.
    """
    if mode == "server":
        return {"type": "server_vad", "threshold": threshold, "silence_duration_ms": silence_ms,
                "prefix_padding_ms": prefix_ms, "create_response": True, "interrupt_response": True}
    return {"type": "semantic_vad", "eagerness": eagerness, "create_response": True, "interrupt_response": True}


def build_realtime_session(
    *,
    model: str,
    instructions: str,
    voice: str,
    tools: list[Tool],
    transcription_model: str,
    noise_reduction: str = "near_field",
    turn: dict | None = None,
) -> dict:
    audio_in: dict = {
        # Caller-side transcripts for the dashboard and conversation history.
        "transcription": {"model": transcription_model},
        "turn_detection": turn or turn_detection(),
    }
    if noise_reduction:
        # Filters the caller's audio before turn detection and the model hear it: fewer false starts
        # from background noise. near_field = phone held to the ear; far_field = speakerphone / car.
        audio_in["noise_reduction"] = {"type": noise_reduction}
    return {
        "type": "realtime",
        "model": model,
        "instructions": instructions,
        "audio": {"input": audio_in, "output": {"voice": voice}},
        "tools": [
            {"type": "function", "name": t.name, "description": t.description, "parameters": t.parameters}
            for t in tools
        ],
        "tool_choice": "auto",
    }
