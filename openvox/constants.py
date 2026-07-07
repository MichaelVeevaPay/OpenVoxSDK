"""Constants for the OpenVox SDK.

Verified against the running OpenVox server at http://127.0.0.1:9876/v1.
Only values confirmed live live here; do not add unverified fields.
"""

from __future__ import annotations

# --- HTTP defaults ------------------------------------------------------------

DEFAULT_BASE_URL = "http://127.0.0.1:9876"
DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_MAX_RETRIES = 5  # 429 backoff attempts
DEFAULT_BACKOFF_INITIAL_SECONDS = 0.3
DEFAULT_BACKOFF_MAX_SECONDS = 10.0

# --- API paths ---------------------------------------------------------------

HEALTH_PATH = "/health"
HEALTH_V1_PATH = "/v1/health"
MODELS_PATH = "/v1/models"
MODEL_LOAD_PATH = "/v1/models/{model}/load"
MODEL_LANGUAGES_PATH = "/v1/models/{model}/languages"
MODEL_VOICES_PATH = "/v1/models/{model}/voices"
AUDIO_SPEECH_PATH = "/v1/audio/speech"

# --- Verified response_format values ----------------------------------------
# Only `wav` is accepted by the server (mp3/opus/flac/pcm -> HTTP 400).

VALID_RESPONSE_FORMATS = frozenset({"wav"})

# --- Verified top-level synthesis parameters --------------------------------
# All seven accepted by /v1/audio/speech parameters.* (verified live).

PARAM_FIELDS = frozenset({
    "speed",
    "temperature",
    "top_p",
    "repetition_penalty",
    "cfg_weight",
    "exaggeration",
    "seed",
})

# Top-level alias for `parameters.speed` (also accepted by the server).

TOP_LEVEL_SPEED = "speed"

# --- SSE event names ---------------------------------------------------------

SSE_EVENT_CREATED = "response.created"
SSE_EVENT_AUDIO_CHUNK = "audio.chunk"
SSE_EVENT_COMPLETED = "response.completed"

# --- Streaming buffer --------------------------------------------------------

DEFAULT_STREAM_CHUNK_BYTES = 4096

# --- Defaults for chunking ---------------------------------------------------

DEFAULT_MAX_WORDS_PER_CHUNK = 40  # matches OpenVox backend.smart_chunk_text

# --- Tag vocabulary ----------------------------------------------------------
# Voice tags surfaced by /v1/models/{model}/voices. Used to filter clones.

VOICE_TAG_CLONED = "Cloned"
VOICE_TAG_CUSTOM = "Custom"