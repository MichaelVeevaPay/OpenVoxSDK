"""Live integration tests against the real OpenVox server.

These are gated on the OPENVOX_LIVE environment variable so the unit
tests don't accidentally depend on the desktop app being up. Run with:

    OPENVOX_LIVE=1 python3 -m pytest tests/test_live.py -v

The tests skip gracefully if the server isn't reachable so they don't
fail in CI. They DO require a server with at least one model loaded
or auto-loadable — `OpenVox.load()` handles warm-up automatically.
"""

from __future__ import annotations

import io
import os
import wave

import pytest

from openvox import OpenVox
from openvox.errors import ServerDown
from openvox.synthesize import speak, stream


LIVE = os.environ.get("OPENVOX_LIVE") == "1"


pytestmark = [
    pytest.mark.skipif(not LIVE, reason="set OPENVOX_LIVE=1 to run live integration tests"),
]


@pytest.fixture
def live_vox():
    vox = OpenVox()  # default http://127.0.0.1:9876
    if not vox.health():
        pytest.skip("OpenVox server not reachable at http://127.0.0.1:9876")
    return vox


def _wav_is_valid(b: bytes) -> tuple[bool, str]:
    if b[:4] != b"RIFF" or b[8:12] != b"WAVE":
        return False, "missing RIFF/WAVE header"
    try:
        w = wave.open(io.BytesIO(b), "rb")
        w.getnframes()
        w.close()
        return True, ""
    except Exception as e:  # noqa: BLE001
        return False, str(e)


def test_live_health(live_vox):
    assert live_vox.health() is True


def test_live_models_returns_at_least_one(live_vox):
    models = live_vox.models()
    assert len(models) >= 1
    for m in models:
        assert m.id
        assert m.display_name


def test_live_languages_for_first_model(live_vox):
    first = live_vox.models()[0]
    langs = live_vox.languages(first.id)
    # At least English should be present.
    assert any(l.code == "en" for l in langs)


def test_live_voices_for_omnivoice_english(live_vox):
    try:
        voices = live_vox.voices("omnivoice", language="en")
    except Exception:
        pytest.skip("omnivoice not available on this server")
    assert voices
    # All have IDs.
    assert all(v.id for v in voices)


def test_live_complete_synthesis_with_preset_voice(live_vox):
    """Synthesize short text with the first available English preset."""
    try:
        voices = live_vox.voices("supertonic-3", language="en")
    except Exception:
        pytest.skip("supertonic-3 not available")
    if not voices:
        pytest.skip("no English voices for supertonic-3")
    voice_id = voices[0].id
    wav = speak(live_vox, "hello from the live integration test",
                model="supertonic-3", voice=voice_id, language="en",
                play=False, auto_pick=False)
    ok, why = _wav_is_valid(wav)
    assert ok, f"invalid WAV: {why}"


def test_live_complete_synthesis_with_clone(live_vox):
    """If the Michael clone exists, use it."""
    try:
        from openvox.clones import find_voice
        clone = find_voice(live_vox, "omnivoice", name="Michael")
    except Exception:
        clone = None
    if clone is None:
        pytest.skip("no Michael clone present (user hasn't uploaded one)")
    wav = speak(live_vox, "this is the clone talking",
                model="omnivoice", voice=clone.id, language="en",
                play=False)
    ok, _ = _wav_is_valid(wav)
    assert ok


def test_live_streaming_emits_chunks(live_vox):
    try:
        voices = live_vox.voices("supertonic-3", language="en")
    except Exception:
        pytest.skip("supertonic-3 not available")
    if not voices:
        pytest.skip("no English voices for supertonic-3")
    chunks = list(stream(live_vox, "streaming test",
                         model="supertonic-3", voice=voices[0].id,
                         language="en"))
    assert chunks
    for c in chunks:
        ok, _ = _wav_is_valid(c)
        assert ok, "streamed chunk is not valid WAV"


def test_live_load_is_idempotent(live_vox):
    status = live_vox.load("supertonic-3")
    assert status.is_ready
    # Second time should still work.
    status2 = live_vox.load("supertonic-3")
    assert status2.is_ready


def test_live_invalid_voice_raises(live_vox):
    from openvox.errors import VoiceNotFound
    try:
        live_vox.voices("supertonic-3")
    except Exception:
        pytest.skip("supertonic-3 not available")
    with pytest.raises(VoiceNotFound):
        speak(live_vox, "this should fail",
              model="supertonic-3", voice="this-voice-does-not-exist-1234",
              language="en", play=False)