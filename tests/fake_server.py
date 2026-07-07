"""In-process mock of the OpenVox HTTP server.

A stdlib-only replica of the verified surface at http://127.0.0.1:9876/v1
— enough for the SDK's tests to exercise every code path without
needing the real OpenVox app running. Mirrors the real responses
captured during live probing:

  - GET  /health                  -> {"object":"health","status":"ok"}
  - GET  /v1/health               -> same
  - GET  /v1/models               -> {object:"list", data:[Model, ...]}
  - POST /v1/models/{id}/load     -> {model, status:"ready", message}
  - GET  /v1/models/{id}/languages-> {model, data:[Language, ...]}
  - GET  /v1/models/{id}/voices[?language=]
                                   -> {model, [language,] data:[Voice, ...]}
  - POST /v1/audio/speech         -> WAV bytes (single-chunk) OR SSE stream
  - On second concurrent /audio/speech while one is in-flight -> 429
  - Unknown voice id              -> 500 {"error":{"message":"Voice not found: X"}}
  - response_format != "wav"      -> 400

Tests can override behavior via the `FakeServer` instance methods:
  - fail_next_with_429: bool      inject a 429 even on first request
  - unknown_voice: str            cause the next request to 500 as if missing
  - voice_not_found_mode: bool    always return 500 for any non-empty voice
  - audio_delay: float            sleep before responding (for backoff tests)
  - sse_chunks: int               how many SSE chunks to emit per request
"""

from __future__ import annotations

import base64
import json
import struct
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse


# --- Tiny "real" WAV used by the mock so concatenation tests are meaningful ---

def make_wav(duration_seconds: float = 0.1, sample_rate: int = 24000) -> bytes:
    """Build a real 16-bit mono PCM WAV with a short sine tone."""
    nframes = int(duration_seconds * sample_rate)
    data = bytearray()
    for i in range(nframes):
        # 440Hz tone, low amplitude.
        import math
        sample = int(0.2 * 32767 * math.sin(2 * math.pi * 440 * i / sample_rate))
        data.extend(struct.pack("<h", sample))
    data = bytes(data)
    fmt = b"fmt " + struct.pack("<IHHIIHH", 16, 1, 1, sample_rate, sample_rate * 2, 2, 16)
    data_hdr = b"data" + struct.pack("<I", len(data))
    header = b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVE"
    return header + fmt + data_hdr + data


# --- Static fixture data (matches verified live responses) -----------------

MODELS = [
    {
        "id": "pocket-tts", "display_name": "Pocket TTS", "model_key": "pocket_tts",
        "voice_count": 112, "supports_streaming": True, "owned_by": "openvox",
        "object": "model",
    },
    {
        "id": "supertonic-3", "display_name": "Supertonic 3", "model_key": "supertonic",
        "voice_count": 10, "supports_streaming": True, "owned_by": "openvox",
        "object": "model",
    },
    {
        "id": "omnivoice", "display_name": "OmniVoice", "model_key": "omnivoice",
        "voice_count": 294, "supports_streaming": True, "owned_by": "openvox",
        "object": "model",
    },
]

LANGUAGES = {
    "omnivoice": [
        {"id": "en", "code": "en", "name": "English", "voice_count": 38, "object": "language"},
        {"id": "es", "code": "es", "name": "Spanish", "voice_count": 24, "object": "language"},
        {"id": "fr", "code": "fr", "name": "French", "voice_count": 7, "object": "language"},
    ],
    "supertonic-3": [
        {"id": "en", "code": "en", "name": "English", "voice_count": 10, "object": "language"},
    ],
    "pocket-tts": [
        {"id": "en", "code": "en", "name": "English", "voice_count": 38, "object": "language"},
    ],
}

VOICES = {
    "omnivoice": [
        {"id": "3380C3C7-0388-41EA-83C4-E0AC461327AA", "name": "Michael",
         "model": "omnivoice", "gender": "Male", "language": "English",
         "tags": ["Custom", "Cloned"], "has_preview": False, "object": "voice"},
        {"id": "English-Female-Abigail", "name": "Abigail",
         "model": "omnivoice", "gender": "Female", "age": "Middle aged",
         "language": "English", "tags": ["Middle aged", "Conversational"],
         "has_preview": True, "object": "voice"},
        {"id": "English-Female-Avery", "name": "Avery",
         "model": "omnivoice", "gender": "Female", "age": "Young",
         "language": "English", "tags": ["Young", "Professional"],
         "has_preview": True, "object": "voice"},
    ],
    "supertonic-3": [
        {"id": "F1", "name": "Avery", "model": "supertonic", "gender": "Female",
         "language": "Multilingual", "tags": ["Library", "Preset"],
         "has_preview": True, "object": "voice"},
    ],
    "pocket-tts": [
        {"id": "pocket-library-English-Female-Ava", "name": "Ava",
         "model": "pocket_tts", "gender": "Female", "language": "English",
         "tags": ["Library"], "has_preview": True, "object": "voice"},
    ],
}


# --- Server ----------------------------------------------------------------

class _State:
    """Mutable per-server state for tests to control behavior."""

    def __init__(self) -> None:
        # If True, the next /audio/speech call returns 429 even if no other
        # request is in flight. Auto-resets after one use.
        self.fail_next_with_429 = False
        # If set, the next /audio/speech call returns 500 "Voice not found: <id>"
        # regardless of the voice id. Auto-resets after one use.
        self.unknown_voice: str | None = None
        # If True, every /audio/speech with a non-empty voice returns 500
        # "Voice not found: <id>" (useful for testing auto_pick fallback).
        self.voice_not_found_mode = False
        # If True, an in-flight /audio/speech is being held; further requests
        # get 429 until released. Tests use this to exercise the 429 path
        # without timing flake.
        self.busy = False
        # Sleep before responding (used to force backoff timing in tests).
        self.audio_delay = 0.0
        # How many SSE chunks to emit per streaming request.
        self.sse_chunks = 3
        # How long each SSE chunk should be (seconds of audio).
        self.sse_chunk_seconds = 0.05
        # Optional error to inject on a request (returns 400 with the message).
        self.invalid_request_message: str | None = None
        # Models that have been "loaded" (load() just records readiness).
        self.loaded_models: set[str] = set()


class FakeOpenVoxHandler(BaseHTTPRequestHandler):
    """Request handler for the in-process mock."""

    # Per-instance state shared across requests.
    state: _State = _State()  # type: ignore[assignment]

    # --- Quiet logging -----------------------------------------------------

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002 - stdlib API
        # Suppress access log spam during tests.
        return

    # --- Routing -----------------------------------------------------------

    def do_GET(self) -> None:  # noqa: N802 - stdlib API
        path = urlparse(self.path).path
        qs = parse_qs(urlparse(self.path).query)

        if path == "/health" or path == "/v1/health":
            self._send_json(200, {"object": "health", "status": "ok"})
            return
        if path == "/v1/models":
            self._send_json(200, {"object": "list", "data": MODELS})
            return

        # /v1/models/{model}/languages
        parts = path.split("/")
        if len(parts) == 5 and parts[1] == "v1" and parts[2] == "models" and parts[4] == "languages":
            model = parts[3]
            self._send_json(200, {
                "object": "list", "model": model,
                "data": LANGUAGES.get(model, []),
            })
            return

        # /v1/models/{model}/voices[?language=...]
        if len(parts) == 5 and parts[1] == "v1" and parts[2] == "models" and parts[4] == "voices":
            model = parts[3]
            voices = VOICES.get(model, [])
            lang = (qs.get("language") or [None])[0]
            if lang:
                lang_l = lang.lower()
                # Match either the code (en/es/fr) or the full name (English/Spanish).
                voices = [v for v in voices
                          if v.get("language", "").lower() == lang_l
                          or v.get("language", "").lower().startswith(lang_l)]
            payload = {
                "object": "list", "model": model,
                "data": voices,
            }
            if lang:
                payload["language"] = lang
            self._send_json(200, payload)
            return

        self._send_json(404, {"error": {"message": f"Endpoint not found", "type": "invalid_request_error"}})

    def do_POST(self) -> None:  # noqa: N802 - stdlib API
        path = urlparse(self.path).path
        parts = path.split("/")

        # POST /v1/models/{model}/load
        if len(parts) == 5 and parts[1] == "v1" and parts[2] == "models" and parts[4] == "load":
            model = parts[3]
            self.state.loaded_models.add(model)
            self._send_json(200, {
                "model": model, "status": "ready", "object": "model_load",
                "message": "Model warmed and ready for the next request.",
            })
            return

        # POST /v1/audio/speech
        if path == "/v1/audio/speech":
            self._handle_speech()
            return

        self._send_json(404, {"error": {"message": "Endpoint not found", "type": "invalid_request_error"}})

    # --- /audio/speech -----------------------------------------------------

    def _handle_speech(self) -> None:
        # Injectable error paths
        if self.state.invalid_request_message is not None:
            msg = self.state.invalid_request_message
            self.state.invalid_request_message = None
            self._send_json(400, {"error": {"message": msg, "type": "invalid_request_error"}})
            return
        if self.state.fail_next_with_429:
            self.state.fail_next_with_429 = False
            self._send_json(429, {"error": {
                "message": "A generation request is already in progress",
                "type": "invalid_request_error",
            }})
            return

        length = int(self.headers.get("Content-Length") or "0")
        raw = self.rfile.read(length) if length else b""
        try:
            body = json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError:
            self._send_json(400, {"error": {"message": "invalid JSON", "type": "invalid_request_error"}})
            return

        voice = body.get("voice", "")
        if self.state.voice_not_found_mode and voice:
            self._send_json(500, {"error": {
                "message": f"Voice not found: {voice}",
                "type": "invalid_request_error",
            }})
            return
        if self.state.unknown_voice is not None and voice == self.state.unknown_voice:
            self.state.unknown_voice = None
            self._send_json(500, {"error": {
                "message": f"Voice not found: {voice}",
                "type": "invalid_request_error",
            }})
            return

        fmt = body.get("response_format", "wav")
        if fmt != "wav":
            self._send_json(400, {"error": {
                "message": f"response_format {fmt} not supported",
                "type": "invalid_request_error",
            }})
            return

        # Single-job-at-a-time enforcement (mimics the real server).
        if self.state.busy:
            self._send_json(429, {"error": {
                "message": "A generation request is already in progress",
                "type": "invalid_request_error",
            }})
            return
        self.state.busy = True
        try:
            if self.state.audio_delay:
                time.sleep(self.state.audio_delay)
            if body.get("stream"):
                self._send_sse_stream(body)
            else:
                wav = make_wav(duration_seconds=0.1)
                self.send_response(200)
                self.send_header("Content-Type", "audio/wav")
                self.send_header("Content-Length", str(len(wav)))
                self.end_headers()
                self.wfile.write(wav)
        finally:
            self.state.busy = False

    def _send_sse_stream(self, body: dict[str, Any]) -> None:
        model = body.get("model", "")
        voice = body.get("voice", "")
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()

        def write_event(name: str, data: dict[str, Any]) -> None:
            self.wfile.write(f"event: {name}\n".encode())
            self.wfile.write(f"data: {json.dumps(data)}\n\n".encode())
            self.wfile.flush()

        write_event("response.created", {"model": model, "voice": voice, "response_format": "wav"})
        for i in range(self.state.sse_chunks):
            wav = make_wav(duration_seconds=self.state.sse_chunk_seconds)
            write_event("audio.chunk", {
                "index": i,
                "format": "wav",
                "is_final": (i == self.state.sse_chunks - 1),
                "sample_rate": 24000,
                "audio": base64.b64encode(wav).decode("ascii"),
            })
        write_event("response.completed", {"done": True})

    # --- Helpers -----------------------------------------------------------

    def _send_json(self, code: int, payload: dict[str, Any]) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)


# --- Lifecycle --------------------------------------------------------------

class FakeServer:
    """Test fixture wrapping ThreadingHTTPServer with the fake handler.

    Usage:
        server = FakeServer()
        server.start()                    # binds ephemeral port
        url = server.base_url             # e.g. http://127.0.0.1:54321
        ... use the SDK against url ...
        server.state.fail_next_with_429 = True
        server.stop()
    """

    def __init__(self) -> None:
        # Each FakeServer instance gets its own state so tests can
        # parallelize without interfering.
        self.state = _State()
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self.port: int = 0

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> None:
        handler_cls = type(
            "_HandlerWithState",
            (FakeOpenVoxHandler,),
            {"state": self.state},
        )
        self._server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
        self.port = self._server.server_address[1]
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None