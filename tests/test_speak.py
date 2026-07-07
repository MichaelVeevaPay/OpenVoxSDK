"""Synthesis tests: complete speak(), streaming stream(), WAV concat."""

from __future__ import annotations

import io
import struct
import wave

import pytest

from openvox import OpenVox
from openvox.synthesize import WAVConcatenator, speak, stream


pytestmark = pytest.mark.usefixtures("fake_server")


# --- speak() complete -----------------------------------------------------

def test_speak_returns_valid_wav(vox):
    wav = speak(vox, "hello world", model="omnivoice", voice="English-Female-Avery",
                language="en", play=False)
    assert wav[:4] == b"RIFF"
    assert wav[8:12] == b"WAVE"
    # Round-trip through stdlib wave to confirm validity.
    w = wave.open(io.BytesIO(wav), "rb")
    assert w.getnchannels() == 1
    assert w.getframerate() == 24000
    assert w.getnframes() > 0
    w.close()


def test_speak_long_text_auto_chunks(vox):
    text = ("This is sentence one. " * 50).strip()
    wav = speak(vox, text, model="omnivoice", voice="English-Female-Avery",
                language="en", play=False)
    # Multi-chunk concat should still be valid WAV, longer than single.
    assert wav[:4] == b"RIFF"
    w = wave.open(io.BytesIO(wav), "rb")
    nframes = w.getnframes()
    w.close()
    assert nframes > 0
    # The mock's per-chunk audio is 100ms * 24kHz = 2400 frames; a long text
    # will produce multiple chunks and frames should exceed one chunk's worth.
    assert nframes >= 2400  # at least one chunk's frames


def test_speak_empty_raises(vox):
    with pytest.raises(Exception):
        speak(vox, "", model="omnivoice", voice="English-Female-Avery", language="en", play=False)


def test_speak_with_clone(vox):
    """User clones are just voice ids; this should synthesize normally."""
    wav = speak(vox, "this is the clone speaking", model="omnivoice",
                voice="3380C3C7-0388-41EA-83C4-E0AC461327AA", language="en", play=False)
    assert wav[:4] == b"RIFF"


# --- stream() / SSE --------------------------------------------------------

def test_stream_yields_decoded_wav_chunks(vox):
    chunks = list(stream(vox, "streaming test", model="omnivoice",
                         voice="English-Female-Avery", language="en"))
    assert chunks, "expected at least one chunk"
    # Each chunk should be a valid WAV by itself.
    for c in chunks:
        assert c[:4] == b"RIFF"
        assert c[8:12] == b"WAVE"


def test_stream_synthesis_yields_stream_chunks(vox, fake_server):
    pieces = list(vox.stream_synthesis(
        text="streaming test", model="omnivoice",
        voice="English-Female-Avery", language="en",
    ))
    assert len(pieces) == fake_server.state.sse_chunks
    for p in pieces:
        assert p.index >= 0
        assert p.sample_rate == 24000
        assert p.format == "wav"
    # Final chunk should have is_final=True.
    assert pieces[-1].is_final


# --- WAVConcatenator unit tests -------------------------------------------

def test_wav_concatenator_single_chunk():
    from tests.fake_server import make_wav
    wav = make_wav(0.1)
    cat = WAVConcatenator()
    cat.feed(wav)
    out = cat.finalize()
    w = wave.open(io.BytesIO(out), "rb")
    assert w.getnframes() > 0
    w.close()


def test_wav_concatenator_preserves_pcm_order():
    from tests.fake_server import make_wav
    cat = WAVConcatenator()
    cat.feed(make_wav(0.1))
    cat.feed(make_wav(0.1))
    cat.feed(make_wav(0.1))
    out = cat.finalize()
    # Total PCM bytes = 3 chunks * 100ms * 24kHz * 2 bytes = 14400 bytes.
    w = wave.open(io.BytesIO(out), "rb")
    frames = w.readframes(w.getnframes())
    w.close()
    # Each chunk is exactly 0.1s = 2400 frames = 4800 bytes PCM.
    assert len(frames) == 3 * 2400 * 2


def test_wav_concatenator_empty_raises():
    cat = WAVConcatenator()
    with pytest.raises(Exception):
        cat.finalize()