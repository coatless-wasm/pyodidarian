"""Shared set-up for the e2e and browser suites: the network, and one download cache for the
whole session.

These suites talk to the Pyodide CDN, npm and PyPI, so this directory turns off the unit
suites' network guard. The cache is a fresh session directory, or ``PYODIDARIAN_TEST_CACHE``
when set, so CI can keep it between runs.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest


@pytest.fixture(scope="session")
def shared_cache(tmp_path_factory: pytest.TempPathFactory) -> Path:
    configured = os.environ.get("PYODIDARIAN_TEST_CACHE", "").strip()
    if configured:
        path = Path(configured)
        path.mkdir(parents=True, exist_ok=True)
        return path
    return tmp_path_factory.mktemp("shared-cache")


@pytest.fixture(autouse=True)
def _isolated_cache(monkeypatch: pytest.MonkeyPatch, shared_cache: Path) -> Path:
    """Overrides the unit suites' per-test cache with the session's shared one."""
    monkeypatch.setenv("PYODIDARIAN_CACHE_DIR", str(shared_cache))
    return shared_cache


@pytest.fixture(autouse=True)
def _no_network() -> None:
    """Overrides the unit suites' guard: building a real site needs the network."""
