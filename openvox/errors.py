"""Typed exceptions for the OpenVox SDK.

The hierarchy is small and matches the failure modes verified live:
ServerDown (no connection), RateLimited (HTTP 429), VoiceNotFound (server
rejects a voice id), InvalidRequest (HTTP 400, malformed body), ModelNotLoaded
(server reports the model isn't loaded — also raised on HTTP 500), and the
generic OpenVoxError base.
"""

from __future__ import annotations

from typing import Any


class OpenVoxError(Exception):
    """Base class for all OpenVox SDK errors."""

    def __init__(self, message: str, *, status: int | None = None, body: Any = None) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.body = body

    def __repr__(self) -> str:  # pragma: no cover - debugging aid
        return f"{type(self).__name__}({self.message!r}, status={self.status!r})"


class ServerDown(OpenVoxError):
    """The OpenVox server is unreachable (connection refused / timeout / DNS).

    Callers should fall back to text mode when this is raised — per the
    SDK contract, audio is additive and never blocks the user.
    """


class RateLimited(OpenVoxError):
    """HTTP 429: the server already has a generation in progress.

    The SDK retries internally with exponential backoff up to
    `max_retries` before raising this. Callers may catch it and either
    retry at a higher level, queue, or surface a user-visible message.
    """


class VoiceNotFound(OpenVoxError):
    """The server returned 500 'Voice not found: <id>'.

    Raised only when the caller did not pass `auto_pick=True`; we never
    silently substitute a different voice — especially important for
    cloned voices, which are user-uploaded and not guessable.
    """


class InvalidRequest(OpenVoxError):
    """HTTP 400: the request body was malformed (e.g. response_format=mp3).

    This is a client-side bug, not a transient condition — do not retry.
    """


class ModelNotLoaded(OpenVoxError):
    """The model is not loaded on the server and load() was not called first.

    Distinct from `InvalidRequest` so callers can recover by calling
    `OpenVox.load(model)` and retrying.
    """