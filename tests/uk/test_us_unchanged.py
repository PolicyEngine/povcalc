"""Durable guards that the UK package leaves the US package alone
(design Amendment A2.6)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_importing_povcalc_does_not_import_the_uk_package():
    code = (
        "import sys, povcalc; "
        "bad = [m for m in sys.modules if m.startswith('povcalc.uk')]; "
        "assert not bad, bad; "
        "assert not any(m.startswith('policyengine') for m in sys.modules)"
    )
    done = subprocess.run(
        [sys.executable, "-c", code],
        cwd=ROOT,
        capture_output=True,
        text=True,
    )
    assert done.returncode == 0, done.stderr


def test_us_public_names_do_not_mention_the_uk():
    import povcalc

    assert not [
        n for n in getattr(povcalc, "__all__", []) if "uk" in n.lower()
    ]
