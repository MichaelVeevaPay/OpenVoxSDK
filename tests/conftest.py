"""Pytest fixtures for the OpenVox SDK test suite.

`fake_server` boots a stdlib-only in-process mock on an ephemeral port.
`vox` provides a ready-to-use OpenVox client pointed at that fake.

The mock is the source of truth for the API surface used in tests; the
live server at 127.0.0.1:9876 is exercised only when OPENVOX_LIVE=1
(see tests/test_live.py).
"""

from __future__ import annotations

import os

import pytest

from openvox import OpenVox

from fake_server import FakeServer


@pytest.fixture
def fake_server():
    server = FakeServer()
    server.start()
    yield server
    server.stop()


@pytest.fixture
def vox(fake_server):
    """An OpenVox client wired to the in-process fake."""
    return OpenVox(base_url=fake_server.base_url, timeout=2.0, max_retries=2,
                   backoff_initial=0.01, backoff_max=0.05)