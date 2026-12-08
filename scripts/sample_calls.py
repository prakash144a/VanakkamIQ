"""Builds the website's example calls (app/admin/static/site/calls.json + calls/<id>.wav).

Every line is spoken by OpenAI's conversational audio model (gpt-audio, the same kind of speech as the Realtime
model that answers real calls, so it sounds like a person on the phone rather than a narrator). VanakkamIQ's lines
use the product's voice ("marin"); each caller has their own voice and character (calls.json "caller_voice" and
"caller"). The model is asked to say each line word for word; its transcript is checked against the line and it
retries until they match, falling back to the plain speech model if it never does.

A real person's recording can replace any caller line: put recordings at

    recordings/sample-calls/<call id>/caller-1.wav, caller-2.wav, ...   (one file per caller line, in order)

Any WAV works (phone voice memos exported as WAV, any sample rate, mono or stereo).

Then the clips are trimmed, levelled, the caller is given a phone-line sound, and everything is joined with
natural pauses. The start time of every line and the call's length are written back into calls.json, which
drives the captions on the website.

Standard library only. Run from the repo root:

    python scripts/sample_calls.py              # every call
    python scripts/sample_calls.py office auto  # some calls

The OpenAI key comes from OPENAI_API_KEY, or else from infra/secrets.local.json. Speech is cached in
.cache/sample-calls, so re-running after a new recording only pays for changed lines.
"""

import array
import base64
import difflib
import hashlib
import json
import math
import os
import random
import re
import sys
import urllib.request
import wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CALLS_JSON = ROOT / "app/admin/static/site/calls.json"
OUT_DIR = ROOT / "app/admin/static/site/calls"
RECORDINGS = ROOT / "recordings/sample-calls"
CACHE = ROOT / ".cache/sample-calls"

RATE = 24_000  # OpenAI "pcm" speech: 24 kHz, 16-bit, mono
AI_VOICE = "marin"  # the product's voice (Settings.platform_voice / Business.voice default)
MODEL = "gpt-audio"  # conversational speech
TTS_MODEL = "gpt-4o-mini-tts"  # fallback
AI_CHARACTER = ("the front desk of {business}, answering a real phone call: a warm, relaxed, capable person with a "
                "smile in the voice; natural everyday pace, conversational, never an announcer or a narrator")
CALLER_CHARACTER = "{caller}, calling {business} on a mobile phone; natural and unscripted, like a real phone call"
ACTOR = ("You are a voice actor recording lines for a radio play. You never converse, answer, comment or add words. "
         "When given a line, you speak exactly that line, word for word, and nothing else. Character: {character}.")
TRIES = 4
GAP_TO_CALLER = 0.45  # seconds of quiet after the AI finishes, before the caller answers
GAP_TO_AI = 0.70  # after the caller, before the AI answers (what callers hear on real calls)
TARGET_RMS = 0.10  # each clip's speech level (about -20 dBFS)


# ---- speech ---------------------------------------------------------------------------------

def api_key() -> str:
    key = os.environ.get("OPENAI_API_KEY")
    if key:
        return key
    secrets = json.loads((ROOT / "infra/secrets.local.json").read_text(encoding="utf-8"))
    return secrets["parameters"]["openaiApiKey"]["value"]


def _post(url: str, body: dict) -> bytes:
    request = urllib.request.Request(url, data=json.dumps(body).encode(), headers={
        "Authorization": f"Bearer {api_key()}", "Content-Type": "application/json"})
    with urllib.request.urlopen(request, timeout=180) as response:
        return response.read()


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", text.lower().replace("&", " and "))


def _acted(text: str, voice: str, character: str) -> bytes | None:
    """The line performed by the conversational model, or None if it never says exactly the line."""
    for _ in range(TRIES):
        reply = json.loads(_post("https://api.openai.com/v1/chat/completions", {
            "model": MODEL, "modalities": ["text", "audio"], "audio": {"voice": voice, "format": "pcm16"},
            "messages": [{"role": "system", "content": ACTOR.format(character=character)},
                         {"role": "user", "content": f"Speak this line exactly, in character, with no other words:\n\n{text}"}],
        }))
        audio = reply["choices"][0]["message"]["audio"]
        said = audio.get("transcript") or ""
        if difflib.SequenceMatcher(None, _words(said), _words(text)).ratio() >= 0.92:
            return base64.b64decode(audio["data"])
        print(f"    retrying, it said: {said[:80]!r}")
    return None


def speak(text: str, voice: str, character: str) -> list[float]:
    """The line as samples (-1..1), from the cache or OpenAI."""
    digest = hashlib.sha256(json.dumps([MODEL, voice, character, text]).encode()).hexdigest()[:24]
    cached = CACHE / f"{digest}.pcm"
    if not cached.exists():
        pcm = _acted(text, voice, character)
        if pcm is None:
            pcm = _post("https://api.openai.com/v1/audio/speech", {
                "model": TTS_MODEL, "voice": voice, "input": text, "response_format": "pcm",
                "instructions": f"Speak as {character}."})
        CACHE.mkdir(parents=True, exist_ok=True)
        cached.write_bytes(pcm)
    raw = cached.read_bytes()
    samples = array.array("h")
    samples.frombytes(raw[: len(raw) // 2 * 2])
    if sys.byteorder == "big":
        samples.byteswap()
    return [s / 32768 for s in samples]


def read_wav(path: Path) -> list[float]:
    """Any 8/16/24/32-bit PCM WAV, mixed to mono and resampled to RATE."""
    with wave.open(str(path), "rb") as w:
        channels, width, rate, frames = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
        raw = w.readframes(frames)
    count = len(raw) // width
    if width == 1:
        values = [(b - 128) / 128 for b in raw]
    elif width == 3:
        values = [int.from_bytes(raw[i:i + 3], "little", signed=True) / 8_388_608 for i in range(0, len(raw), 3)]
    else:
        typecode = {2: "h", 4: "i"}[width]
        a = array.array(typecode)
        a.frombytes(raw[: count * width])
        if sys.byteorder == "big":
            a.byteswap()
        scale = float(2 ** (8 * width - 1))
        values = [v / scale for v in a]
    mono = [sum(values[i:i + channels]) / channels for i in range(0, len(values) - channels + 1, channels)]
    if rate == RATE:
        return mono
    step, out, pos = rate / RATE, [], 0.0
    while pos < len(mono) - 1:
        i = int(pos)
        frac = pos - i
        out.append(mono[i] * (1 - frac) + mono[i + 1] * frac)
        pos += step
    return out


# ---- clean-up -------------------------------------------------------------------------------

def biquad(samples: list[float], kind: str, freq: float, q: float = 0.707) -> list[float]:
    w0 = 2 * math.pi * freq / RATE
    alpha, cos = math.sin(w0) / (2 * q), math.cos(w0)
    if kind == "highpass":
        b0, b1, b2 = (1 + cos) / 2, -(1 + cos), (1 + cos) / 2
    else:  # lowpass
        b0, b1, b2 = (1 - cos) / 2, 1 - cos, (1 - cos) / 2
    a0, a1, a2 = 1 + alpha, -2 * cos, 1 - alpha
    b0, b1, b2, a1, a2 = b0 / a0, b1 / a0, b2 / a0, a1 / a0, a2 / a0
    out, x1, x2, y1, y2 = [], 0.0, 0.0, 0.0, 0.0
    for x in samples:
        y = b0 * x + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        out.append(y)
        x2, x1, y2, y1 = x1, x, y1, y
    return out


def phone_line(samples: list[float]) -> list[float]:
    """The caller as heard on a call: roughly the 300-3400 Hz telephone band, slightly warmed."""
    s = biquad(biquad(samples, "highpass", 280), "highpass", 280)
    return biquad(biquad(s, "lowpass", 3600), "lowpass", 3600)


def trim(samples: list[float], threshold: float = 0.012, keep: float = 0.06) -> list[float]:
    window = int(RATE * 0.02)
    loud = [i for i in range(0, max(1, len(samples) - window), window)
            if max(abs(v) for v in samples[i:i + window]) > threshold]
    if not loud:
        return samples
    pad = int(RATE * keep)
    return samples[max(0, loud[0] - pad): min(len(samples), loud[-1] + window + pad)]


def level(samples: list[float]) -> list[float]:
    """Brings the speech to TARGET_RMS, never clipping; short fades at both ends."""
    speech = [v for v in samples if abs(v) > 0.01] or samples
    rms = math.sqrt(sum(v * v for v in speech) / len(speech)) or 1.0
    peak = max(abs(v) for v in samples) or 1.0
    gain = min(TARGET_RMS / rms, 0.89 / peak)
    out = [v * gain for v in samples]
    fade = min(int(RATE * 0.015), len(out) // 2)
    for i in range(fade):
        out[i] *= i / fade
        out[-1 - i] *= i / fade
    return out


def room_tone(length: int, seed: int) -> list[float]:
    """A very quiet, soft hiss under the whole call, so pauses don't sound like dead air."""
    rnd = random.Random(seed)
    return biquad([rnd.uniform(-1, 1) * 0.0012 for _ in range(length)], "lowpass", 2500)


# ---- a call ---------------------------------------------------------------------------------

def build(call_id: str, call: dict) -> None:
    clips, sources = [], []
    caller_n = 0
    for who, _, text in call["lines"]:
        if who == "ai":
            character = AI_CHARACTER.format(business=call["business"])
            clip, source = speak(text, call.get("ai_voice", AI_VOICE), character), "AI voice"
        else:
            caller_n += 1
            recording = RECORDINGS / call_id / f"caller-{caller_n}.wav"
            if recording.exists():
                clip, source = read_wav(recording), f"recording {recording.name}"
            else:
                character = CALLER_CHARACTER.format(caller=call["caller"], business=call["business"])
                clip, source = speak(text, call["caller_voice"], character), "caller voice"
            clip = phone_line(clip)
        clips.append(level(trim(clip)))
        sources.append(source)

    track: list[float] = []
    starts = []
    for i, (clip, (who, _, _)) in enumerate(zip(clips, call["lines"])):
        if i:
            track.extend([0.0] * int(RATE * (GAP_TO_AI if who == "ai" else GAP_TO_CALLER)))
        starts.append(round(len(track) / RATE, 2))
        track.extend(clip)
    track.extend([0.0] * int(RATE * 0.4))
    tone = room_tone(len(track), seed=len(call_id))
    track = [max(-1.0, min(1.0, v + n)) for v, n in zip(track, tone)]

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    pcm = array.array("h", (int(v * 32767) for v in track))
    if sys.byteorder == "big":
        pcm.byteswap()
    with wave.open(str(OUT_DIR / f"{call_id}.wav"), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm.tobytes())

    call["lines"] = [[who, start, text] for (who, _, text), start in zip(call["lines"], starts)]
    call["duration"] = round(len(track) / RATE, 1)
    call["src"] = f"/static/site/calls/{call_id}.wav"
    print(f"{call_id}: {call['duration']} s")
    for (who, start, text), source in zip(call["lines"], sources):
        print(f"  {start:6.2f}  {who:6}  [{source}]  {text[:60]}")


def main(only: list[str]) -> None:
    calls = json.loads(CALLS_JSON.read_text(encoding="utf-8"))
    unknown = set(only) - set(calls)
    if unknown:
        sys.exit(f"Unknown call(s): {', '.join(sorted(unknown))}. Known: {', '.join(calls)}")
    for call_id, call in calls.items():
        if not only or call_id in only:
            build(call_id, call)
    CALLS_JSON.write_text(dump(calls), encoding="utf-8")


def dump(calls: dict) -> str:
    """calls.json with one caption line per row, so changes read well in a diff."""
    parts = []
    for call_id, call in calls.items():
        fields = [f"    {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in call.items() if k != "lines"]
        rows = ",\n".join(f"      {json.dumps(line, ensure_ascii=False)}" for line in call["lines"])
        fields.append(f'    "lines": [\n{rows}\n    ]')
        parts.append(f"  {json.dumps(call_id)}: {{\n" + ",\n".join(fields) + "\n  }")
    return "{\n" + ",\n".join(parts) + "\n}\n"


if __name__ == "__main__":
    main(sys.argv[1:])
