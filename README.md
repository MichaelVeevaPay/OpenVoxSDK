# OpenVox SDK

Typed Python SDK for the **OpenVox** local voice server. Synthesize
speech, stream audio as it's generated, and use your own cloned voices
— all from Python or the bundled CLI.

The SDK wraps the verified HTTP API at `http://127.0.0.1:9876/v1` and
ships zero runtime dependencies (Python 3.11+ stdlib only).

The companion **Claude Code skill** lives at
`~/.claude/skills/openvox/` and gives Claude the ability to "speak
out loud" on demand. It vendors this package via
`scripts/sync_to_skill.sh`.

> Author: Michael Pay &lt;michael.pay@veeva.com&gt;

---

## Installation

```bash
# From the repo (editable install for development)
pip install -e .

# Or with uv
uv pip install -e .
```

This registers two console scripts: `openvox-speak` and
`openvox-voices`.

To run directly from the repo without installing:

```bash
./bin/openvox-speak "hello world"
./bin/openvox-voices --clones --model omnivoice
```

---

## Quickstart (Python)

```python
from openvox import OpenVox, speak, stream
from openvox.clones import find_voice

vox = OpenVox()                                # defaults to http://127.0.0.1:9876
vox.load("omnivoice")                          # warm a model (idempotent)

# Use a cloned voice (uploaded via the OpenVox GUI)
clone = find_voice(vox, "omnivoice", name="Michael")
if clone:
    wav = speak(vox, "hello from the clone",
                model="omnivoice", voice=clone.id, language="en")
    open("out.wav", "wb").write(wav)

# Stream for lower latency
for chunk in vox.stream_synthesis(text="long reply",
                                  model="omnivoice",
                                  voice=clone.id,
                                  language="en"):
    # chunk.audio is raw WAV bytes — write to disk or stream to a player
    ...
```

## Quickstart (CLI)

```bash
# Discover what's available
openvox-voices
openvox-voices --clones --model omnivoice

# Speak a sentence (server plays locally by default)
openvox-speak "hello world"

# Use a specific voice, write to a file
openvox-speak "from the clone" --model omnivoice --voice Michael \
  --language en --no-play --out hello.wav

# Default voice is Elena (F4) on Supertonic 3 — change with --voice/--model
openvox-speak "hello"   # uses supertonic-3 + F4 (Elena)
openvox-speak "hello" --model omnivoice --voice Elena  # name-fallback works too

# Stream for low latency
openvox-speak --stream "longer narration"
```

---

## Models

OpenVox ships three models out of the box (verified live):

| Model | Voices | Languages | Notes |
|---|---|---|---|
| `supertonic-3` | 10 | 30 | Fast English-only |
| `pocket-tts` | 112 | 9 | Multilingual, includes the user's clones |
| `omnivoice` | 294 | 49 | Largest voice library, multilingual workhorse |

There is no way to create voice clones over the API — uploads happen
through the OpenVox GUI. Once uploaded, a clone appears in
`/v1/models/{model}/voices` with `tags: ["Custom", "Cloned"]` and can
be used like any preset voice by passing the UUID as `voice`. The
SDK's `find_voice(vox, "omnivoice", name="Michael")` is the easiest
way to look one up.

---

## Error handling

The SDK translates HTTP responses into typed exceptions. Catch them
to fall back gracefully:

```python
from openvox.errors import (
    ServerDown,    # connection refused / timeout — fall back to text
    RateLimited,   # 429 — single-job-in-progress; SDK already retried
    VoiceNotFound, # 500 "Voice not found: X" — voice id rejected
    InvalidRequest, # 400 — malformed body; do not retry
    OpenVoxError,  # base
)

try:
    wav = vox.speak("hello", model="omnivoice", voice="...", language="en")
except ServerDown:
    print("voice server unavailable; showing text reply")
except VoiceNotFound as e:
    print(f"voice id rejected: {e}")
```

`ServerDown` is the one you almost always want to swallow — when
OpenVox isn't running, your application should keep working in text
mode.

---

## API reference

### `OpenVox(base_url, *, timeout=30, max_retries=5, backoff_initial=0.3, backoff_max=10)`

| Method | Returns | Notes |
|---|---|---|
| `health()` | `bool` | quick liveness check |
| `models()` | `list[Model]` | all installed models |
| `languages(model)` | `list[Language]` | codes for a model |
| `voices(model, *, language=None)` | `list[Voice]` | presets + clones |
| `load(model)` | `ModelLoadStatus` | warm; idempotent |
| `speak(text, *, model, voice, language, play=True, speed=None, parameters=None, auto_pick=False)` | `bytes` | complete WAV; auto-chunks long text |
| `stream(text, *, model, voice, language, **params)` | `Iterator[StreamChunk]` | low-latency streaming |
| `stream_synthesis(...)` | `Iterator[StreamChunk]` | lower-level; yields typed chunks |

### Helpers in `openvox.clones`

| Helper | Returns | Notes |
|---|---|---|
| `cloned_voices(client, model)` | `list[Voice]` | user-uploaded clones only |
| `custom_voices(client, model)` | `list[Voice]` | voices tagged Custom |
| `find_voice(client, model, *, name=None, voice_id=None, cloned_only=False)` | `Voice | None` | name match is case-insensitive substring |
| `list_models(client)` | `list[str]` | just the model ids |

### Helpers in `openvox.synthesize`

| Helper | Purpose |
|---|---|
| `speak(client, text, ...)` | High-level: chunk → synth → concat WAV |
| `stream(client, text, ...)` | High-level: yield raw WAV bytes per chunk |
| `WAVConcatenator` | Manually feed WAV chunks and finalize into a valid WAV file |
| `smart_chunk_text(text, max_words=40)` | CJK-aware text chunker (ported from OpenVox backend.py) |

---

## Verified API surface

The HTTP API has been probed live against the running server. The
table below lists what the SDK supports; anything outside this list
returns 404 from the server.

| Endpoint | Method | SDK wrapper |
|---|---|---|
| `/health`, `/v1/health` | GET | `client.health()` |
| `/v1/models` | GET | `client.models()` |
| `/v1/models/{model}/load` | POST | `client.load(model)` |
| `/v1/models/{model}/languages` | GET | `client.languages(model)` |
| `/v1/models/{model}/voices[?language=]` | GET | `client.voices(model, language=...)` |
| `/v1/audio/speech` | POST | `client.speak()` / `client.stream_synthesis()` |

**Not exposed by the server (verified 404):** clone upload endpoint,
voice preview/sample, model unload, voice changer, STT/transcription,
`/openapi.json`, `/docs`, `/redoc`. The SDK cannot create clones —
that's GUI-only.

---

## Development

```bash
# Run the unit test suite (uses the in-process stdlib mock)
python3 -m pytest tests/ -v

# Run the live integration tests against the running OpenVox server
OPENVOX_LIVE=1 python3 -m pytest tests/test_live.py -v
```

The mock server in `tests/fake_server.py` mirrors the verified
surface — every test that runs against the mock should pass against
the real server too (with `OPENVOX_LIVE=1`).

---

## Syncing the skill

After editing this SDK, refresh the vendored copy in the skill:

```bash
bash scripts/sync_to_skill.sh
```

This copies `openvox/` from the repo into
`~/.claude/skills/openvox/scripts/openvox/`. The script runs a sanity
check (`voices.py --json`) at the end.

---

## License

Apache-2.0.