"""Error-path tests: 429 backoff, voice-not-found, server-down, invalid format."""

from __future__ import annotations

import time

import pytest

from openvox import OpenVox
from openvox.errors import (
    InvalidRequest,
    OpenVoxError,
    RateLimited,
    ServerDown,
    VoiceNotFound,
)
from openvox.synthesize import speak, stream


pytestmark = pytest.mark.usefixtures("fake_server")


# --- 429 backoff -----------------------------------------------------------

def test_rate_limited_retry_then_succeeds(vox, fake_server):
    fake_server.state.fail_next_with_429 = True  # first call 429, second succeeds
    wav = speak(vox, "hi", model="omnivoice", voice="English-Female-Avery",
                language="en", play=False)
    assert wav[:4] == b"RIFF"


def test_rate_limited_eventually_raises(vox, fake_server):
    fake_server.state.fail_next_with_429 = True
    fake_server.state.audio_delay = 0  # no sleep
    vox.max_retries = 2
    vox.backoff_initial = 0.01
    vox.backoff_max = 0.05
    # Keep refilling 429 so the retry budget is exhausted.
    original_call_count = [0]
    real_synth = vox._synthesize_raw

    def flaky(*args, **kwargs):
        original_call_count[0] += 1
        if original_call_count[0] <= 5:
            fake_server.state.fail_next_with_429 = True
        return real_synth(*args, **kwargs)

    vox._synthesize_raw = flaky
    with pytest.raises(RateLimited):
        speak(vox, "hi", model="omnivoice", voice="English-Female-Avery",
              language="en", play=False)


def test_busy_concurrent_request_returns_429(vox, fake_server):
    """When one request is in flight, the server returns 429 — like the real one."""
    fake_server.state.audio_delay = 0.1  # hold the request open
    # Manually mark the server busy BEFORE making the call (simulating another
    # in-flight request). We can't actually run two concurrent threads easily
    # here; instead test the busy flag path directly.
    fake_server.state.busy = True
    try:
        with pytest.raises(RateLimited):
            speak(vox, "hi", model="omnivoice", voice="English-Female-Avery",
                  language="en", play=False)
    finally:
        fake_server.state.busy = False


# --- Voice not found ------------------------------------------------------

def test_voice_not_found_raises_by_default(vox, fake_server):
    fake_server.state.voice_not_found_mode = True
    with pytest.raises(VoiceNotFound):
        speak(vox, "hi", model="omnivoice", voice="English-Female-Avery",
              language="en", play=False)


def test_voice_not_found_auto_pick(vox, fake_server):
    """auto_pick=True should refetch and pick a valid replacement.

    Uses `unknown_voice` (per-request injection) so the replacement
    voice succeeds — `voice_not_found_mode=True` would reject every
    voice including the replacement, which models the wrong scenario.
    """
    fake_server.state.unknown_voice = "nonexistent"
    wav = speak(vox, "hi", model="omnivoice", voice="nonexistent",
                language="en", play=False, auto_pick=True)
    assert wav[:4] == b"RIFF"


# --- Server down ----------------------------------------------------------

def test_server_down_raises_when_unreachable():
    # No fake_server fixture — point at a port nothing is listening on.
    vox = OpenVox(base_url="http://127.0.0.1:1", timeout=0.5,
                  max_retries=0, backoff_initial=0.01, backoff_max=0.05)
    with pytest.raises(ServerDown):
        vox.models()


def test_server_down_in_speak(vox):
    vox.base_url = "http://127.0.0.1:1"
    vox.timeout = 0.5
    vox.max_retries = 0
    with pytest.raises(ServerDown):
        speak(vox, "hi", model="omnivoice", voice="English-Female-Avery",
              language="en", play=False)


# --- Invalid request (400) -------------------------------------------------

def test_invalid_response_format_returns_400(vox, fake_server):
    fake_server.state.invalid_request_message = "response_format mp3 not supported"
    # We can't trigger 400 via speak() because response_format is hardcoded
    # to wav; exercise the client layer directly.
    import pytest as _pytest
    with _pytest.raises(InvalidRequest):
        vox._synthesize_raw(
            text="hi", model="omnivoice", voice="English-Female-Avery",
            language="en", response_format="mp3", play=False,
        )


# --- Backoff timing -------------------------------------------------------

def test_backoff_initial_grows_exponentially(vox):
    """Sleep durations should roughly double (within tolerance)."""
    observed: list[float] = []
    real_sleep = vox._sleep_backoff

    def spy(attempt):
        t0 = time.perf_counter()
        real_sleep(attempt)
        observed.append(time.perf_counter() - t0)

    vox._sleep_backoff = spy
    vox.backoff_initial = 0.05
    vox.backoff_max = 5.0
    for attempt in range(4):
        vox._sleep_backoff(attempt)
    # Each observation should be ~2x the previous (within generous tolerance).
    for prev, curr in zip(observed, observed[1:]):
        assert curr >= prev * 1.5, f"expected backoff to grow: {observed}"