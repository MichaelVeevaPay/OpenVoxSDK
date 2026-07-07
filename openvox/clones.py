"""Clone discovery helpers — clones have no creation API (GUI only).

Cloned voices are just regular Voice records with `tags` containing
"Cloned" (and usually "Custom"). They share the same discovery path
as preset voices, so this module is mostly thin conveniences on top
of `client.voices()` for callers who want to find a clone by name or
id without filtering tags themselves.
"""

from __future__ import annotations

from .client import OpenVox
from .models import Voice
from .constants import VOICE_TAG_CLONED, VOICE_TAG_CUSTOM


def cloned_voices(client: OpenVox, model: str) -> list[Voice]:
    """Return only the user-uploaded cloned voices for *model*."""
    return [v for v in client.voices(model) if VOICE_TAG_CLONED in v.tags]


def custom_voices(client: OpenVox, model: str) -> list[Voice]:
    """Voices tagged Custom (whether or not they were cloned)."""
    return [v for v in client.voices(model) if VOICE_TAG_CUSTOM in v.tags]


def find_voice(
    client: OpenVox,
    model: str,
    *,
    name: str | None = None,
    voice_id: str | None = None,
    cloned_only: bool = False,
) -> Voice | None:
    """Find a single voice by name (case-insensitive substring) or id.

    Returns the first match, or None. If `cloned_only=True`, search
    only among user-uploaded clones (useful when the caller wants
    narration in a specific user's voice without enumerating presets).
    """
    if not name and not voice_id:
        return None
    voices = cloned_voices(client, model) if cloned_only else client.voices(model)
    name_l = name.lower() if name else None
    for v in voices:
        if voice_id and v.id == voice_id:
            return v
        if name_l and name_l in v.name.lower():
            return v
    return None


def list_models(client: OpenVox) -> list[str]:
    """Convenience: return just the model ids."""
    return [m.id for m in client.models()]


__all__ = ["cloned_voices", "custom_voices", "find_voice", "list_models"]