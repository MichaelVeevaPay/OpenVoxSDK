"""Discovery tests: health, models, languages, voices, load."""

from __future__ import annotations

import pytest

from openvox import OpenVox


pytestmark = pytest.mark.usefixtures("fake_server")


def test_health_default_endpoint(vox):
    assert vox.health() is True


def test_health_v1(vox):
    assert vox.health(v1=True) is True


def test_models_returns_all_three(vox):
    models = vox.models()
    ids = {m.id for m in models}
    assert ids == {"pocket-tts", "supertonic-3", "omnivoice"}
    assert all(m.voice_count > 0 for m in models)
    assert all(m.supports_streaming for m in models)


def test_models_have_required_fields(vox):
    for m in vox.models():
        assert m.id
        assert m.display_name
        assert m.model_key


def test_languages_for_omnivoice(vox):
    langs = vox.languages("omnivoice")
    assert {l.code for l in langs} >= {"en", "es", "fr"}


def test_languages_for_unknown_model_returns_empty(vox):
    assert vox.languages("no-such-model") == []


def test_voices_returns_full_set(vox):
    voices = vox.voices("omnivoice")
    assert len(voices) >= 3
    michael = next((v for v in voices if v.name == "Michael"), None)
    assert michael is not None
    assert michael.is_cloned
    assert michael.is_custom
    assert michael.id == "3380C3C7-0388-41EA-83C4-E0AC461327AA"


def test_voices_filtered_by_language(vox):
    voices = vox.voices("omnivoice", language="en")
    assert voices  # the fixture has English voices
    for v in voices:
        assert v.language == "English"


def test_load_marks_model_ready(vox):
    status = vox.load("omnivoice")
    assert status.is_ready
    assert status.model == "omnivoice"


def test_load_is_idempotent(vox):
    vox.load("omnivoice")
    status = vox.load("omnivoice")  # second time
    assert status.is_ready