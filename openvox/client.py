"""OpenVox HTTP client — verified against the running server.

The client owns all HTTP traffic for the SDK. Public methods are
intentionally narrow so callers compose them through the higher-level
`OpenVox.speak(...)` / `OpenVox.stream(...)` helpers in synthesize.py.

Design notes (verified live):
  - The server is permissive with unknown body fields, so we trust it
    to ignore anything we send by mistake; the one thing it rejects
    hard is `response_format != "wav"` (HTTP 400).
  - 429 ("A generation request is already in progress") is the only
    transient error we need to retry; the SDK handles that internally
    with exponential backoff.
  - Voice-not-found is HTTP 500 with `error.message == "Voice not found: X"`.
    The default behavior is to raise — only `auto_pick=True` causes a
    silent refetch + replacement (never used for clones).
  - Server-down (connection refused / timeout / DNS) is treated as a
    recoverable condition: caller decides whether to fall back to text.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.request
from typing import Any, Iterator

from .constants import (
    AUDIO_SPEECH_PATH,
    DEFAULT_BACKOFF_INITIAL_SECONDS,
    DEFAULT_BACKOFF_MAX_SECONDS,
    DEFAULT_BASE_URL,
    DEFAULT_MAX_RETRIES,
    DEFAULT_STREAM_CHUNK_BYTES,
    DEFAULT_TIMEOUT_SECONDS,
    HEALTH_PATH,
    HEALTH_V1_PATH,
    MODEL_LANGUAGES_PATH,
    MODEL_LOAD_PATH,
    MODEL_VOICES_PATH,
    MODELS_PATH,
    SSE_EVENT_AUDIO_CHUNK,
    SSE_EVENT_COMPLETED,
    SSE_EVENT_CREATED,
)
from .errors import (
    InvalidRequest,
    ModelNotLoaded,
    OpenVoxError,
    RateLimited,
    ServerDown,
    VoiceNotFound,
)
from .models import Language, Model, ModelLoadStatus, StreamChunk, Voice


class OpenVox:
    """Synchronous client for the OpenVox local voice server.

    Use `OpenVox(...)` directly for simple calls, or instantiate it
    once and reuse the connection for multiple operations.

    The class is intentionally tiny and has zero runtime dependencies —
    only the Python standard library. The single non-stdlib dep would
    be `requests` and we don't need it for what we do here.
    """

    def __init__(
        self,
        base_url: str = DEFAULT_BASE_URL,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_retries: int = DEFAULT_MAX_RETRIES,
        backoff_initial: float = DEFAULT_BACKOFF_INITIAL_SECONDS,
        backoff_max: float = DEFAULT_BACKOFF_MAX_SECONDS,
    ) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_retries = max_retries
        self.backoff_initial = backoff_initial
        self.backoff_max = backoff_max

    # ---- Discovery ---------------------------------------------------------

    def health(self, *, v1: bool = False) -> bool:
        """Quick liveness check; returns True iff the server answers ok."""
        path = HEALTH_V1_PATH if v1 else HEALTH_PATH
        try:
            data = self._get_json(path)
        except ServerDown:
            return False
        return isinstance(data, dict) and data.get("status") == "ok"

    def models(self) -> list[Model]:
        data = self._get_json(MODELS_PATH)
        return [Model.from_api(m) for m in data.get("data", [])]

    def languages(self, model: str) -> list[Language]:
        data = self._get_json(self._fmt(MODEL_LANGUAGES_PATH, model=model))
        return [Language.from_api(l) for l in data.get("data", [])]

    def voices(self, model: str, *, language: str | None = None) -> list[Voice]:
        url = self._url(self._fmt(MODEL_VOICES_PATH, model=model))
        if language:
            url = f"{url}?language={urllib.parse.quote(language)}"
        with self._request(url, method="GET") as resp:
            data = self._read_json(resp)
        return [Voice.from_api(v) for v in data.get("data", [])]

    def load(self, model: str) -> ModelLoadStatus:
        """Warm *model* on the server; idempotent."""
        url = self._url(self._fmt(MODEL_LOAD_PATH, model=model))
        with self._request(url, method="POST",
                           headers={"Content-Length": "0"}) as resp:
            data = self._read_json(resp)
        return ModelLoadStatus.from_api(data)

    # ---- Synthesis (raw) ---------------------------------------------------

    def _synthesize_raw(
        self,
        *,
        text: str,
        model: str,
        voice: str,
        language: str,
        play: bool = True,
        response_format: str = "wav",
        speed: float | None = None,
        parameters: dict[str, Any] | None = None,
        stream: bool = False,
    ) -> tuple[int, dict[str, str], bytes]:
        """Lower-level: do one HTTP request, return (status, headers, body).

        Does NOT do 429 retry — the caller (synthesize.speak) handles that
        across chunks. The body may be SSE bytes when stream=True.
        """
        body: dict[str, Any] = {
            "model": model,
            "input": text,
            "voice": voice,
            "language": language,
            "response_format": response_format,
            "play": play,
            "stream": stream,
        }
        if speed is not None:
            body["speed"] = speed
        if parameters:
            body["parameters"] = parameters

        url = self._url(AUDIO_SPEECH_PATH)
        data = json.dumps(body).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        with self._request(url, method="POST", headers=headers, data=data) as resp:
            content = resp.read()
        return resp.status, dict(resp.headers), content

    # ---- Streaming (SSE) ---------------------------------------------------

    def stream_synthesis(
        self,
        *,
        text: str,
        model: str,
        voice: str,
        language: str,
        play: bool = False,           # usually False while streaming
        speed: float | None = None,
        parameters: dict[str, Any] | None = None,
    ) -> Iterator[StreamChunk]:
        """Yield StreamChunk objects as the server emits them.

        Raises RateLimited (after backoff), ServerDown, VoiceNotFound,
        or InvalidRequest on the corresponding server responses.
        """
        url = self._url(AUDIO_SPEECH_PATH)
        body: dict[str, Any] = {
            "model": model,
            "input": text,
            "voice": voice,
            "language": language,
            "response_format": "wav",
            "play": play,
            "stream": True,
        }
        if speed is not None:
            body["speed"] = speed
        if parameters:
            body["parameters"] = parameters

        data = json.dumps(body).encode("utf-8")
        headers = {
            "Content-Type": "application/json",
            "Accept": "text/event-stream",
        }

        for attempt in range(self.max_retries + 1):
            try:
                req = urllib.request.Request(url, data=data, headers=headers, method="POST")
                resp = urllib.request.urlopen(req, timeout=self.timeout)
                break
            except urllib.error.HTTPError as e:
                if e.code == 429 and attempt < self.max_retries:
                    self._sleep_backoff(attempt)
                    continue
                self._raise_for_status(e.code, e.read())
            except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
                raise ServerDown(str(e)) from e

        # Parse SSE line by line.
        event_name: str | None = None
        data_buf: list[str] = []
        try:
            for raw in resp:
                if raw == b"\n" or raw == b"\r\n" or raw == b"":
                    if event_name is not None and data_buf:
                        payload = "\n".join(data_buf)
                        try:
                            obj = json.loads(payload)
                        except json.JSONDecodeError:
                            obj = {}
                        if event_name == SSE_EVENT_CREATED:
                            pass  # informational
                        elif event_name == SSE_EVENT_AUDIO_CHUNK:
                            import base64
                            yield StreamChunk(
                                index=int(obj.get("index", 0)),
                                is_final=bool(obj.get("is_final", False)),
                                sample_rate=int(obj.get("sample_rate", 24000)),
                                audio=base64.b64decode(obj["audio"]),
                                format=obj.get("format", "wav"),
                            )
                        elif event_name == SSE_EVENT_COMPLETED:
                            return
                    event_name = None
                    data_buf = []
                    continue

                line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
                if line.startswith("event:"):
                    event_name = line[len("event:"):].strip()
                elif line.startswith("data:"):
                    data_buf.append(line[len("data:"):].lstrip())
        finally:
            try:
                resp.close()
            except Exception:
                pass

    # ---- Internals ---------------------------------------------------------

    def _get_json(self, path: str) -> dict[str, Any]:
        url = self._url(path)
        with self._request(url, method="GET") as resp:
            return self._read_json(resp)

    def _read_json(self, resp: Any) -> dict[str, Any]:
        raw = resp.read()
        try:
            return json.loads(raw.decode("utf-8"))
        except json.JSONDecodeError as e:
            raise OpenVoxError(f"Non-JSON response from server: {raw!r}") from e

    def _request(
        self,
        url: str,
        *,
        method: str,
        headers: dict[str, str] | None = None,
        data: bytes | None = None,
    ) -> Any:
        req_headers = dict(headers or {})
        if data is not None:
            req_headers.setdefault("Content-Length", str(len(data)))
        req = urllib.request.Request(url, data=data, headers=req_headers, method=method)
        try:
            return urllib.request.urlopen(req, timeout=self.timeout)
        except urllib.error.HTTPError as e:
            self._raise_for_status(e.code, e.read())
        except (urllib.error.URLError, ConnectionError, TimeoutError) as e:
            raise ServerDown(f"Cannot reach OpenVox server at {self.base_url}: {e}") from e

    def _raise_for_status(self, code: int, body: bytes) -> None:
        """Translate HTTP error codes into typed SDK exceptions."""
        try:
            payload = json.loads(body.decode("utf-8")) if body else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            payload = {}
        err = (payload.get("error") or {}) if isinstance(payload, dict) else {}
        message = err.get("message") or payload.get("detail") or f"HTTP {code}"
        etype = (err.get("type") or "").lower()

        if code == 429 or "in progress" in message.lower():
            raise RateLimited(message, status=code, body=payload)
        if "voice not found" in message.lower():
            raise VoiceNotFound(message, status=code, body=payload)
        if code == 400 or etype == "invalid_request_error":
            # "No model loaded" messages come back via 500 but with this shape;
            # treat them as ModelNotLoaded so callers can recover with .load().
            if "no model loaded" in message.lower() or "model loaded" in message.lower() and "no " in message.lower():
                raise ModelNotLoaded(message, status=code, body=payload)
            raise InvalidRequest(message, status=code, body=payload)
        if code >= 500:
            # Generic server error — don't retry automatically; surface it.
            raise OpenVoxError(message, status=code, body=payload)
        raise OpenVoxError(message, status=code, body=payload)

    def _sleep_backoff(self, attempt: int) -> None:
        delay = min(self.backoff_max, self.backoff_initial * (2 ** attempt))
        time.sleep(delay)

    def _url(self, path: str) -> str:
        return f"{self.base_url}{path}"

    def _fmt(self, template: str, **kwargs: str) -> str:
        return template.format(**kwargs)


# Re-export parse for callers that want to use stream_synthesis directly.
__all__ = ["OpenVox"]