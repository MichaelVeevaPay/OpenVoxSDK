"""Clone discovery tests."""

from __future__ import annotations

import pytest

from openvox.clones import cloned_voices, custom_voices, find_voice, list_models


pytestmark = pytest.mark.usefixtures("fake_server")


def test_cloned_voices_returns_only_clones(vox):
    clones = cloned_voices(vox, "omnivoice")
    assert len(clones) == 1
    assert clones[0].name == "Michael"
    assert clones[0].is_cloned


def test_custom_voices_includes_clones(vox):
    customs = custom_voices(vox, "omnivoice")
    assert any(v.name == "Michael" for v in customs)


def test_find_voice_by_name_case_insensitive(vox):
    v = find_voice(vox, "omnivoice", name="michael")
    assert v is not None
    assert v.is_cloned


def test_find_voice_by_id(vox):
    v = find_voice(vox, "omnivoice", voice_id="3380C3C7-0388-41EA-83C4-E0AC461327AA")
    assert v is not None
    assert v.name == "Michael"


def test_find_voice_cloned_only(vox):
    v = find_voice(vox, "omnivoice", name="Avery", cloned_only=True)
    # Avery is a preset, not a clone; should not be found.
    assert v is None


def test_find_voice_missing(vox):
    assert find_voice(vox, "omnivoice", name="Nobody") is None
    assert find_voice(vox, "omnivoice") is None  # neither name nor id


def test_list_models_returns_ids(vox):
    ids = list_models(vox)
    assert ids == ["pocket-tts", "supertonic-3", "omnivoice"]