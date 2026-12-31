"""Compare split-family outputs with the base commit on synthetic data."""

import json
from dataclasses import replace
from hashlib import sha256

import numpy as np
import pandas as pd
from test_povcalc import _synthetic_asec

from povcalc import (
    PRESETS,
    build_web_unit_bundle,
    compute_resources,
    compute_thresholds,
)
from povcalc.engine import _unit_context


def test_split_family_outputs_match_base_with_related_subfamilies():
    rng = np.random.default_rng(24)
    frame = _synthetic_asec()
    frame = frame.assign(
        A_FAMTYP=frame["FTYPE"],
        A_FAMREL=[1, 1, 3, 0, 0, 0],
        weight=rng.integers(50, 150, size=len(frame)),
    )
    # The older spouse checks the head rule, the minor relative checks #34.
    spouse = frame.iloc[[0]].assign(
        P_SEQ=4,
        PPPOS=41,
        A_FAMREL=2,
        A_AGE=rng.integers(65, 86),
        raw21_income=0,
    )
    other_minor = frame.iloc[[2]].assign(
        P_SEQ=5,
        PPPOS=51,
        A_FAMREL=4,
        A_AGE=rng.integers(6, 18),
    )
    frame = pd.concat([frame, spouse, other_minor], ignore_index=True)
    assert ((frame["A_FAMTYP"] == 3) & (frame["POV_UNIV"] == 1)).any()

    spec = replace(PRESETS["opm"], pool_related_subfamilies=False)
    context = _unit_context(frame, spec)
    resources = compute_resources(frame, spec, ctx=context, overlays={})
    thresholds, _ = compute_thresholds(frame, spec, ctx=context)
    bundle = build_web_unit_bundle(frame, overlays={})
    # The original digest predates the links. Both parts of the split
    # family must still point to the same cohabiting unit.
    assert bundle["related"].pop("spm_index") == [0, 1, 2]
    assert bundle["split_related"].pop("spm_index") == [0, 0, 1, 2]
    # It also predates the column for infants without a coverage answer, and
    # nobody in this frame is one.
    for table in ("cohabiting", "related", "split_related"):
        assert not any(bundle[table].pop("w_cov0"))
    # Check the three corrections for the subfamily with a minor relative,
    # then compare all other fields and positions to the original digest.
    split = bundle["split_related"]
    for field, corrected, original in (
        ("kids", 2, 1),
        ("adults", 1, 2),
        ("orsh_thresh", 25938, 25913),
    ):
        assert split[field][1] == corrected
        split[field][1] = original
    # Census's health rules changed these columns; test_hipm_rules.py checks them.
    for table in ("cohabiting", "related", "split_related"):
        for field in ("hin", "hib", "prem", "nonprem"):
            del bundle[table][field]
    bundle_json = json.dumps(bundle, sort_keys=True, separators=(",", ":"))

    actual = {
        "head_age": context["hage"].tolist(),
        "kids": context["kids"].tolist(),
        "adults": context["adults"].tolist(),
        "resources": resources.tolist(),
        "thresholds": thresholds.tolist(),
        "poor": (resources < thresholds).tolist(),
        "bundle_sha256": sha256(bundle_json.encode()).hexdigest(),
    }
    # Captured on 114bee6, except for the corrected subfamily above. The digest
    # without the health columns is the same at 8c97c2c, before their new rules.
    assert actual == {
        "head_age": [40, 20, 20, 70, 10, 35, 40, 20],
        "kids": [0, 2, 2, 0, 0, 0, 0, 2],
        "adults": [2, 1, 1, 1, 1, 1, 2, 1],
        "resources": [22000.0, 0.0, 0.0, 17000.0, 0.0, 80000.0, 22000.0, 0.0],
        "thresholds": [
            21558.0,
            25938.0,
            25938.0,
            15440.0,
            16749.0,
            16749.0,
            21558.0,
            25938.0,
        ],
        "poor": [False, True, True, False, True, False, False, True],
        "bundle_sha256": (
            "72d4ed2aa123d47276cea0ddda34df8aeab1d0db3207ac13d92b29bc56443717"
        ),
    }
