"""Shared test setup: no test reads the machine's overlay cache."""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def isolated_overlay_cache(tmp_path_factory, monkeypatch):
    """Point the overlay cache at an empty folder for every test.

    Without this, any call that reads the cache implicitly (for example
    ``build_web_unit_bundle(df)``) reads ~/.cache/povcalc/overlays, whose
    CURRENT set this checkout's policyengine_us_build.json may not name
    after a publish from another checkout. Tests that need a cache build
    their own and point POVCALC_OVERLAY_CACHE at it. The local-run
    switches of scripts/build_all_artifacts.py are cleared too.
    """
    empty = tmp_path_factory.mktemp("overlay-cache")
    monkeypatch.setenv("POVCALC_OVERLAY_CACHE", str(empty))
    monkeypatch.delenv("POVCALC_ALLOW_MISSING_OVERLAYS", raising=False)
    monkeypatch.delenv("POVCALC_USE_DIRTY_OVERLAYS", raising=False)
    return empty
