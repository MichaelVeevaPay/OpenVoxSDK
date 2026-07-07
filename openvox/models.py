"""Typed dataclasses mirroring the OpenVox HTTP API responses.

Shapes are taken from live captures of /v1/models, /v1/models/{id}/languages,
/v1/models/{id}/voices, and /v1/audio/speech (complete + streaming).
All fields are loose (Optional / defaulted) where the server has been seen
to omit them, so the SDK is robust to small schema additions.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


# --- Model discovery --------------------------------------------------------

@dataclass(frozen=True)
class Model:
    """A speech model served by OpenVox (e.g. 'supertonic-3')."""

    id: str
    display_name: str
    model_key: str
    voice_count: int
    supports_streaming: bool = True
    owned_by: str = "openvox"
    created: int | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    @classmethod
    def from_api(cls, raw: dict[str, Any]) -> "Model":
        return cls(
            id=raw["id"],
            display_name=raw.get("display_name", raw["id"]),
            model_key=raw.get("model_key", raw["id"]),
            voice_count=int(raw.get("voice_count", 0)),
            supports_streaming=bool(raw.get("supports_streaming", True)),
            owned_by=raw.get("owned_by", "openvox"),
            created=raw.get("created"),
            extra={k: v for k, v in raw.items()
                   if k not in {"id", "display_name", "model_key",
                                "voice_count", "supports_streaming",
                                "owned_by", "created", "object"}},
        )


@dataclass(frozen=True)
class ModelLoadStatus:
    """Result of POST /v1/models/{model}/load."""

    model: str
    status: str  # "ready"
    message: str

    @property
    def is_ready(self) -> bool:
        return self.status.lower() == "ready"

    @classmethod
    def from_api(cls, raw: dict[str, Any]) -> "ModelLoadStatus":
        return cls(
            model=raw.get("model", ""),
            status=raw.get("status", ""),
            message=raw.get("message", ""),
        )


# --- Language discovery -----------------------------------------------------

@dataclass(frozen=True)
class Language:
    """A language supported by a model (e.g. 'en' / 'English')."""

    code: str          # e.g. "en"
    name: str          # e.g. "English"
    voice_count: int = 0
    id: str | None = None  # server sometimes duplicates code here

    @classmethod
    def from_api(cls, raw: dict[str, Any]) -> "Language":
        return cls(
            code=raw.get("code") or raw["id"],
            name=raw.get("name", raw.get("code") or raw["id"]),
            voice_count=int(raw.get("voice_count", 0)),
            id=raw.get("id"),
        )


# --- Voice discovery --------------------------------------------------------

@dataclass(frozen=True)
class Voice:
    """A single voice (preset or user-cloned) for a model."""

    id: str                 # preset: "F1" / "English-Female-Abigail"; clone: UUID
    name: str               # human-friendly name (e.g. "Avery", "Michael")
    model: str              # parent model id, e.g. "omnivoice"
    gender: str | None = None
    age: str | None = None
    language: str | None = None  # server uses "Multilingual" for some presets
    tags: tuple[str, ...] = ()
    has_preview: bool = False

    @property
    def is_cloned(self) -> bool:
        """Clones are tagged ['Custom', 'Cloned'] by OpenVox."""
        return "Cloned" in self.tags

    @property
    def is_custom(self) -> bool:
        return "Custom" in self.tags

    @classmethod
    def from_api(cls, raw: dict[str, Any]) -> "Voice":
        return cls(
            id=raw["id"],
            name=raw.get("name", raw["id"]),
            model=raw.get("model", ""),
            gender=raw.get("gender"),
            age=raw.get("age"),
            language=raw.get("language"),
            tags=tuple(raw.get("tags", []) or ()),
            has_preview=bool(raw.get("has_preview", False)),
        )


# --- Synthesis parameters ---------------------------------------------------

@dataclass
class SpeechParams:
    """Optional controls forwarded to /v1/audio/speech under `parameters`.

    Only fields the server is verified to accept live here. Use the
    `to_dict()` helper for serialization; the top-level `speed` field is
    special-cased by the client (also accepted at top level).
    """

    speed: float | None = None
    temperature: float | None = None
    top_p: float | None = None
    repetition_penalty: float | None = None
    cfg_weight: float | None = None
    exaggeration: float | None = None
    seed: int | None = None

    def to_dict(self) -> dict[str, Any]:
        return {k: v for k, v in self.__dict__.items() if v is not None}


# --- Streaming --------------------------------------------------------------

@dataclass(frozen=True)
class StreamChunk:
    """A single audio.chunk event from a streaming synthesis response.

    `audio` is the raw decoded WAV bytes for this chunk; the caller can
    write them to disk / stream to a player / concatenate into a final
    file using `openvox.synthesize.WAVConcatenator`.
    """

    index: int
    is_final: bool
    sample_rate: int
    audio: bytes
    format: str = "wav"