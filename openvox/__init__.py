"""OpenVox SDK — typed Python client for the OpenVox local voice server.

Quickstart:

    from openvox import OpenVox
    vox = OpenVox()                              # defaults to http://127.0.0.1:9876
    vox.load("omnivoice")                        # warm a model (idempotent)
    voices = vox.voices("omnivoice", language="en")
    wav = vox.speak("hello", model="omnivoice", voice=voices[0].id, language="en")
    open("out.wav", "wb").write(wav)

Streaming:

    for chunk in vox.stream("long reply", model="omnivoice",
                            voice="F1", language="en"):
        # chunk is raw WAV bytes — write to disk or stream to a player
        ...

Clone discovery (clones have no creation API — use the OpenVox GUI):

    from openvox.clones import cloned_voices, find_voice
    my_clone = find_voice(vox, "omnivoice", name="Michael")
    if my_clone:
        wav = vox.speak("from my clone", model="omnivoice",
                        voice=my_clone.id, language="en")

Error handling: server unreachable -> openvox.errors.ServerDown;
busy server (HTTP 429) -> RateLimited (already retried with backoff);
unknown voice id -> VoiceNotFound (unless auto_pick=True).
"""

from .client import OpenVox
from .constants import DEFAULT_BASE_URL
from .errors import (
    InvalidRequest,
    ModelNotLoaded,
    OpenVoxError,
    RateLimited,
    ServerDown,
    VoiceNotFound,
)
from .models import (
    Language,
    Model,
    ModelLoadStatus,
    SpeechParams,
    StreamChunk,
    Voice,
)
from .synthesize import WAVConcatenator, speak, stream

__version__ = "0.1.0"

__all__ = [
    "OpenVox",
    "DEFAULT_BASE_URL",
    # Models
    "Language",
    "Model",
    "ModelLoadStatus",
    "SpeechParams",
    "StreamChunk",
    "Voice",
    # Synthesis
    "WAVConcatenator",
    "speak",
    "stream",
    # Errors
    "InvalidRequest",
    "ModelNotLoaded",
    "OpenVoxError",
    "RateLimited",
    "ServerDown",
    "VoiceNotFound",
    # Version
    "__version__",
]