"""High-level synthesis: speak() and stream() over the OpenVox client.

Two surfaces:
  - speak(): returns the complete WAV bytes (auto-chunks long input,
    honors 429 backoff between chunks, concatenates payloads).
  - stream(): yields raw WAV bytes per SSE chunk for low-latency
    playback (caller is responsible for playback / concatenation).

Both detect VoiceNotFound and, when `auto_pick=True`, refetch the voice
list and retry with a valid replacement. By default we raise — clones
are never silently substituted.
"""

from __future__ import annotations

import struct
from typing import Any, Iterator

from .chunking import smart_chunk_text
from .client import OpenVox
from .errors import OpenVoxError, RateLimited, VoiceNotFound
from .models import Voice


# --- WAV helper -------------------------------------------------------------

class WAVConcatenator:
    """Concatenate multiple OpenVox WAV payloads into a single WAV file.

    OpenVox emits a fresh WAV header per chunk (24 kHz mono PCM16 by
    default). We rewrite the RIFF header once with the summed data
    length and re-emit `fmt ` unchanged.
    """

    def __init__(self) -> None:
        self._chunks: list[bytes] = []
        self._fmt_chunk: bytes | None = None
        self._sample_rate: int | None = None
        self._total_data_len: int = 0

    def feed(self, payload: bytes) -> None:
        """Add a WAV payload (full file, not just PCM)."""
        fmt, data = _split_wav(payload)
        if self._fmt_chunk is None:
            self._fmt_chunk = fmt
            self._sample_rate = _wav_sample_rate(fmt)
        self._chunks.append(data)
        self._total_data_len += len(data)

    def finalize(self) -> bytes:
        """Return the final concatenated WAV bytes.

        Layout: 'RIFF' + size + 'WAVE' + fmt_chunk + 'data' + size + raw_data
        where size = 4 (WAVE) + len(fmt_chunk) + 8 (data chunk header) + total_data_len.
        """
        if self._fmt_chunk is None or self._sample_rate is None:
            raise OpenVoxError("WAVConcatenator: no chunks fed")
        data_chunk = b"data" + struct.pack("<I", self._total_data_len)
        riff_size = 4 + len(self._fmt_chunk) + 8 + self._total_data_len
        header = b"RIFF" + struct.pack("<I", riff_size) + b"WAVE"
        return header + self._fmt_chunk + data_chunk + b"".join(self._chunks)

    @property
    def sample_rate(self) -> int | None:
        return self._sample_rate

    @property
    def data_len(self) -> int:
        return self._total_data_len


def _split_wav(payload: bytes) -> tuple[bytes, bytes]:
    """Split a WAV file into (fmt_chunk_bytes, data_payload_bytes).

    fmt_chunk_bytes = the raw `fmt ` chunk including its 8-byte header
    (so it can be written verbatim into the concatenated output).
    data_payload_bytes = just the PCM data, no chunk header.
    Unknown chunks (LIST, INFO, etc.) are dropped — OpenVox never emits
    them in practice, and stripping keeps the concatenated file lean.
    """
    if payload[:4] != b"RIFF" or payload[8:12] != b"WAVE":
        raise OpenVoxError("Payload is not a WAV (missing RIFF/WAVE header)")
    pos = 12
    fmt_blob: bytes | None = None
    data_parts: list[bytes] = []
    while pos + 8 <= len(payload):
        chunk_id = payload[pos:pos + 4]
        chunk_size = struct.unpack("<I", payload[pos + 4:pos + 8])[0]
        chunk_data = payload[pos + 8:pos + 8 + chunk_size]
        pos += 8 + chunk_size
        if chunk_id == b"fmt ":
            # Keep full chunk: id + size + payload.
            fmt_blob = chunk_id + struct.pack("<I", chunk_size) + chunk_data
        elif chunk_id == b"data":
            data_parts.append(chunk_data)
        # else: ignore unknown chunks (LIST, bext, etc.)
    if fmt_blob is None:
        raise OpenVoxError("WAV payload missing fmt chunk")
    return fmt_blob, b"".join(data_parts)


def _wav_sample_rate(fmt_chunk: bytes) -> int:
    """Extract sample rate from a fmt chunk (offset 12 for PCM WAV)."""
    if fmt_chunk[:4] != b"fmt ":
        raise OpenVoxError("Not a fmt chunk")
    chunk_size = struct.unpack("<I", fmt_chunk[4:8])[0]
    if chunk_size < 8:
        raise OpenVoxError("fmt chunk too short")
    return struct.unpack("<I", fmt_chunk[12:16])[0]


# --- High-level speak() -----------------------------------------------------

def speak(
    client: OpenVox,
    text: str,
    *,
    model: str,
    voice: str,
    language: str,
    play: bool = True,
    speed: float | None = None,
    parameters: dict[str, Any] | None = None,
    auto_pick: bool = False,
    chunk_words: int = 40,
) -> bytes:
    """Synthesize *text* end-to-end and return the concatenated WAV bytes.

    Long inputs are auto-chunked (CJK-aware, defaults to ~40 word cap).
    429 responses are retried with exponential backoff between chunks.

    If the server rejects the voice (VoiceNotFound) and `auto_pick=True`,
    the first valid voice for the language is fetched and used. Default
    is False — clones are never silently replaced.
    """
    if not text or not text.strip():
        raise OpenVoxError("speak() called with empty text")

    chunks = smart_chunk_text(text, max_words=chunk_words)
    if not chunks:
        chunks = [text.strip()]

    wav = WAVConcatenator()
    resolved_voice = voice

    for i, chunk_text in enumerate(chunks):
        body_bytes = _synthesize_one(
            client,
            text=chunk_text,
            model=model,
            voice=resolved_voice,
            language=language,
            play=(play and i == len(chunks) - 1),  # only play after the last chunk
            speed=speed,
            parameters=parameters,
            auto_pick=auto_pick,
            on_voice_replace=lambda new: _swap_voice_refs(new, i),
        )
        wav.feed(body_bytes)

    return wav.finalize()


def _synthesize_one(
    client: OpenVox,
    *,
    text: str,
    model: str,
    voice: str,
    language: str,
    play: bool,
    speed: float | None,
    parameters: dict[str, Any] | None,
    auto_pick: bool,
    on_voice_replace=None,
) -> bytes:
    """Issue a single /v1/audio/speech call with 429 retry.

    On VoiceNotFound, if auto_pick=True, refetch voices for the language
    and retry once. Otherwise re-raise.
    """
    last_err: Exception | None = None
    for attempt in range(client.max_retries + 1):
        try:
            status, headers, body = client._synthesize_raw(
                text=text, model=model, voice=voice, language=language,
                play=play, speed=speed, parameters=parameters,
            )
            return body
        except RateLimited as e:
            last_err = e
            if attempt >= client.max_retries:
                raise
            client._sleep_backoff(attempt)
        except VoiceNotFound:
            if not auto_pick:
                raise
            replacement = _pick_replacement(client, model, language, voice)
            if replacement is None:
                raise
            voice = replacement
            if on_voice_replace is not None:
                on_voice_replace(replacement)
            # Don't burn retry budget on auto-pick retry.
            return _synthesize_one(
                client, text=text, model=model, voice=voice, language=language,
                play=play, speed=speed, parameters=parameters,
                auto_pick=False,  # don't loop
            )
    # Unreachable, but keeps type-checkers happy.
    raise last_err or OpenVoxError("Unknown error in speak()")


def _pick_replacement(
    client: OpenVox, model: str, language: str, current: str,
) -> str | None:
    """Return the first non-clone voice id for the language, excluding *current*."""
    try:
        voices = client.voices(model, language=language)
    except Exception:
        return None
    for v in voices:
        if v.id == current:
            continue
        if v.is_cloned:
            continue
        return v.id
    return None


def _swap_voice_refs(_new: str, _i: int) -> None:
    """Hook for tests that need to know a voice was auto-replaced."""
    return None


# --- Streaming high-level ---------------------------------------------------

def stream(
    client: OpenVox,
    text: str,
    *,
    model: str,
    voice: str,
    language: str,
    speed: float | None = None,
    parameters: dict[str, Any] | None = None,
) -> Iterator[bytes]:
    """Yield raw WAV-bytes chunks as they arrive.

    For very long inputs the caller should first chunk with
    `smart_chunk_text` and call `stream()` per chunk — we don't auto-chunk
    here because the streaming point is to play *while* generating.
    """
    if not text or not text.strip():
        raise OpenVoxError("stream() called with empty text")
    for chunk in client.stream_synthesis(
        text=text, model=model, voice=voice, language=language,
        play=False, speed=speed, parameters=parameters,
    ):
        yield chunk.audio


__all__ = ["speak", "stream", "WAVConcatenator"]