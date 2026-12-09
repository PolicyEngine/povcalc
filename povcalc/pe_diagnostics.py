"""Participation diagnostics and disclosures for PolicyEngine US overlays.

This module has no PolicyEngine import, so it can be tested offline.
``scripts/build_policyengine_overlays.py`` records these diagnostics for
every transfer run, ``merge`` sums them over chunks, ``publish`` copies
them into the manifest, and ``scripts/build_all_artifacts.py`` copies them
into summary.json and uses the same weights in its program-dollar audit.

Joins. An overlay is joined to CPS ASEC persons by (PH_SEQ, P_SEQ), never
by row position: merged overlays keep chunk order, not CPS order. Every
CPS person must have exactly one overlay row, and every requested value
must be finite.

Weights. Person amounts use MARSUPWT / 100, the person weight engine.py
reads as ``weight`` (povcalc/asec.py sets it). engine.py has no SPM unit
weight of its own: it adds person amounts within a unit and gives the
total to every member. So SPM unit amounts take the unit weight that the
program-dollar audit in scripts/build_all_artifacts.py already used: each
unit counts once, with the MARSUPWT / 100 of its head (SPM_HEAD == 1). A
unit without exactly one head uses its first member by (PH_SEQ, P_SEQ),
and the diagnostics count such units. A unit amount is the sum of the
overlay column over the unit's members (the overlay puts PolicyEngine
US's SNAP, TANF and school meals on one member), and a CPS SPM unit
column is read once per unit.

Participation. For SNAP, TANF, WIC and school lunch (SPM units) and SSI
(persons), the diagnostics give the weighted and unweighted count with
CPS-reported receipt > 0, with a PolicyEngine US amount > 0, the 2x2
cross-tab of the two, and weighted dollars both ways: each side's total
and its dollars in each cell. Counts and cells are by unit, with the unit
weight. Dollars keep each amount's own weight, so they match the
program-dollar audit and ``overlay_billions``: a person amount summed
within a unit (PolicyEngine US's WIC, which it pays to each person, and
CPS PAW_VAL) weights each member's amount with that member's MARSUPWT /
100, and a unit amount takes the unit weight
(``PARTICIPATION_DOLLAR_LEVELS``). TANF compares like with like: CPS
PAW_VAL with PAW_TYP 1 or 3 against PolicyEngine US's TANF alone
(``pe_tanf_only``), leaving other assistance (PAW_TYP 2) out of both. WIC
is compared by SPM unit because CPS reports WIC dollars (SPM_WICVAL) only
for the unit.

Disclosures (``DISCLOSURES``): SSI is federal only; CPS ASEC has no rent
or utility amounts, so PolicyEngine US's SNAP shelter deduction is zero
except for the standard utility allowance in states that always grant it
(from July 4, 2025 only to units with an elderly or disabled member);
school meals are lunch only, with Census's remaining scope differences; a
PAW_TYP 3 amount counts wholly as TANF; other assistance (PAW_TYP 2)
stays in resources and enters PolicyEngine US as general assistance,
and the transfer runs set the state and county grants that PolicyEngine
US computes and counts in SNAP to 0 as inputs, so SNAP counts reported
other assistance once; children under the WIC age limit in a
WIC-reporting unit are assumed enrolled; designated Roth 401(k) and
403(b) distributions count as taxable; and the run compares Census's
DBTN_VAL with DST_VAL1 + DST_VAL2 and records any difference.
``publish`` adds the year-by-year result of that comparison to the
manifest's disclosures.
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import numpy as np
import pandas as pd

from .pe_inputs import INPUT_NOTES, cps_tanf_assistance

OVERLAY_KEY: Tuple[str, str] = ("PH_SEQ", "P_SEQ")
PERSON_WEIGHT_RULE = "MARSUPWT / 100"
SPM_UNIT_WEIGHT_RULE = (
    "MARSUPWT / 100 of the SPM unit's head (SPM_HEAD == 1), once per unit; "
    "the first member by (PH_SEQ, P_SEQ) when a unit has no single head"
)
JOIN_RULE = "overlay rows joined to CPS ASEC persons by (PH_SEQ, P_SEQ)"
PARTICIPATION_DOLLAR_RULE = (
    "counts and cells by unit with the unit weight; dollars weight person "
    "amounts with each person's MARSUPWT / 100 and SPM unit amounts with "
    "the unit weight (each program's dollar_levels)"
)

# Transfer overlay columns by where PolicyEngine US or CPS puts them: SPM
# unit amounts sit on one member, person amounts on each person. ``tanf``
# is pe_tanf_only (unit) plus cps_other_assistance (person).
TRANSFER_UNIT_COLUMNS: Tuple[str, ...] = (
    "snap",
    "pe_tanf_only",
    "school_lunch",
    "housing",
    "liheap",
    "broadband",
)
TRANSFER_PERSON_COLUMNS: Tuple[str, ...] = (
    "ssi",
    "wic",
    "cps_other_assistance",
)

# (program, level, CPS receipt, PolicyEngine US amount). A CPS name is a
# CPS column, except "cps_tanf_assistance" (PAW_VAL with PAW_TYP 1 or 3).
PARTICIPATION_PROGRAMS: Tuple[Tuple[str, str, str, str], ...] = (
    ("snap", "spm_unit", "SPM_SNAPSUB", "snap"),
    ("tanf", "spm_unit", "cps_tanf_assistance", "pe_tanf_only"),
    ("ssi", "person", "SSI_VAL", "ssi"),
    ("wic", "spm_unit", "SPM_WICVAL", "wic"),
    ("school_lunch", "spm_unit", "SPM_SCHLUNCH", "school_lunch"),
)
# Whether each side's amount is a person amount (weighted with each
# person's MARSUPWT / 100) or an SPM unit amount (weighted once per unit
# with the unit weight) when the diagnostics add up its dollars (D6).
PARTICIPATION_DOLLAR_LEVELS: Dict[str, Dict[str, str]] = {
    "snap": {"cps": "spm_unit", "pe": "spm_unit"},
    "tanf": {"cps": "person", "pe": "spm_unit"},
    "ssi": {"cps": "person", "pe": "person"},
    "wic": {"cps": "spm_unit", "pe": "person"},
    "school_lunch": {"cps": "spm_unit", "pe": "spm_unit"},
}
PARTICIPATION_NOTES: Dict[str, Dict[str, str]] = {
    "snap": {
        "cps": "SPM_SNAPSUB > 0 (the unit's SNAP value)",
        "pe": "snap summed over the unit",
    },
    "tanf": {
        "cps": (
            "PAW_VAL with PAW_TYP 1 or 3, summed over the unit's members, "
            "> 0 (other assistance, PAW_TYP 2, left out); dollars weight "
            "each member's PAW_VAL with that member's MARSUPWT / 100"
        ),
        "pe": "pe_tanf_only summed over the unit (TANF only)",
    },
    "ssi": {
        "cps": "SSI_VAL > 0",
        "pe": "ssi (federal only; see the ssi_federal_only disclosure)",
    },
    "wic": {
        "cps": "SPM_WICVAL > 0 (CPS gives WIC dollars only by unit)",
        "pe": (
            "wic summed over the unit's members; dollars weight each "
            "member's wic with that member's MARSUPWT / 100"
        ),
    },
    "school_lunch": {
        "cps": "SPM_SCHLUNCH > 0 (the unit's school lunch value)",
        "pe": "school_lunch summed over the unit (lunch only)",
    },
}

# Why the transfer runs leave tanf on SNAP's SPM unit income list as
# PolicyEngine US computes it. Runs in both take-up modes record the same
# reason, so it names what each mode does.
SNAP_KEPT_TANF_REASON = (
    "PolicyEngine US computes it with the run's TANF take-up: reported "
    "TANF receipt in reported mode, its default full take-up in full mode"
)

DISCLOSURES: Dict[str, str] = {
    "ssi_federal_only": (
        "PolicyEngine US's ssi is the federal SSI payment only. State "
        "supplementary payments are left out until PolicyEngine US adds an "
        "aggregate of SSI with state supplements."
    ),
    "snap_shelter_utilities_only": (
        "CPS ASEC has no rent or utility amounts, and the overlay maps no "
        "housing cost (rent, mortgage, property tax, insurance or fees) and "
        "no utility expense. So PolicyEngine US's SNAP excess shelter "
        "deduction counts no housing cost, and it gives the standard "
        "utility allowance only in states that always grant it "
        "(gov.usda.snap.income.deductions.utility.always_standard). From "
        "July 4, 2025 (August 2025 is the first full model month), those "
        "states grant it only to units with an elderly or disabled member "
        "(gov.usda.snap.income.deductions.utility."
        "heat_and_eat_requires_elderly_disabled; P.L. 119-21 section "
        "10103). Every other unit's shelter deduction is zero."
    ),
    "school_meals_scope": (
        "school_lunch is lunch only: the transfer run sets every School "
        "Breakfast Program rate (gov.usda.school_meals.amount.sbp) to 0. "
        "Census also adds the value of USDA Foods (commodities) and imputes "
        "Summer EBT; PolicyEngine US values each free or reduced-price "
        "lunch at the federal reimbursement rate for its tier less the "
        "paid-meal rate."
    ),
    "tanf_paw_typ_3": (
        INPUT_NOTES["tanf_receipt"]
        + " PolicyEngine US's TANF replaces it in the transfer overlay, "
        "while other assistance only (PAW_TYP 2) stays in SPM resources "
        "and enters PolicyEngine US as general_assistance."
    ),
    "general_assistance": (
        INPUT_NOTES["general_assistance"]
        + " PolicyEngine US also computes some state and county cash "
        "grants itself and counts them in full as SNAP unearned income: "
        "the programs listed in "
        "gov.usda.snap.income.sources.unearned_spm_unit, such as DC GAC "
        "and POWER, Massachusetts EAEDC, Washington SFA, Los Angeles "
        "General Relief and other California county general assistance. "
        "In both take-up modes, each transfer run reads that list from the "
        "loaded PolicyEngine US system and sets every program on it that "
        "PolicyEngine US computes to 0 as an input for the whole year, "
        f"except tanf ({SNAP_KEPT_TANF_REASON}) and "
        "snap_reported_unit_cash_assistance (which only passes through "
        "unit-level CAPI and AABD inputs, and the overlay gives none). A "
        "check after each simulation stops the run unless every zeroed "
        "program reads 0 in every month. So SNAP counts reported other "
        "assistance once, as general_assistance, and counts no modeled "
        "grant from that list. Programs on the list that PolicyEngine US "
        "takes only as inputs get no input and keep their defaults (0 for "
        "New York Safety Net Assistance). The person-level entries in "
        "SNAP's income "
        "list (California CAPI, Illinois AABD and state SSI supplements) "
        "stay as PolicyEngine US computes them; they fall under the state "
        "supplement limit in ssi_federal_only. The tax runs leave every "
        "grant as PolicyEngine US computes it."
    ),
    "wic_children": INPUT_NOTES["wic_receipt"],
    "designated_roth": INPUT_NOTES["designated_roth"],
    "retirement_source_totals": INPUT_NOTES["retirement_source_totals"],
}


def person_weights(pp: pd.DataFrame) -> np.ndarray:
    """Each person's weight, MARSUPWT / 100."""
    return pp["MARSUPWT"].to_numpy(dtype=np.float64) / 100.0


def align_by_key(
    pp: pd.DataFrame, overlay: pd.DataFrame, columns: Sequence[str]
) -> pd.DataFrame:
    """The overlay's ``columns`` in ``pp``'s row order, joined by key.

    Fails if a column is absent, a key repeats on either side, a CPS
    person has no overlay row, or a value is missing or non-finite. Extra
    overlay rows are ignored, as ``povcalc.engine`` allows them.
    """
    key = list(OVERLAY_KEY)
    absent = [c for c in (*key, *columns) if c not in overlay.columns]
    if absent:
        raise ValueError(f"The overlay lacks columns {absent}")
    left = pp[key].astype(np.int64).reset_index(drop=True)
    right = overlay[[*key, *columns]].copy()
    right[key] = right[key].astype(np.int64)
    merged = left.merge(
        right,
        on=key,
        how="left",
        validate="one_to_one",
        indicator="_povcalc_row",
    )
    missing = (merged["_povcalc_row"] != "both").to_numpy()
    if missing.any():
        first = merged.loc[missing, key].head(3).to_dict("records")
        raise ValueError(
            f"The overlay has no row for {int(missing.sum())} of "
            f"{len(left)} persons (first: {first})"
        )
    out = merged[list(columns)].astype(np.float64)
    bad = [c for c in columns if not np.isfinite(out[c].to_numpy()).all()]
    if bad:
        raise ValueError(f"Overlay columns {bad} have non-finite values")
    return out


def spm_unit_rows(pp: pd.DataFrame) -> Tuple[np.ndarray, int]:
    """One row position per SPM unit, in SPM_ID order, and a count.

    The row is the unit's head (SPM_HEAD == 1) when the unit has exactly
    one; otherwise its first member by (PH_SEQ, P_SEQ). The count is the
    number of units without exactly one head.
    """
    ids = pp["SPM_ID"].to_numpy(dtype=np.int64)
    head = pp["SPM_HEAD"].to_numpy() == 1
    heads = pd.Series(head.astype(np.int64)).groupby(ids).transform("sum")
    single = heads.to_numpy() == 1
    order = pd.DataFrame(
        {
            "pos": np.arange(len(pp), dtype=np.int64),
            "id": ids,
            "not_head": ~(head & single),
            "ph": pp["PH_SEQ"].to_numpy(dtype=np.int64),
            "p": pp["P_SEQ"].to_numpy(dtype=np.int64),
        }
    ).sort_values(["id", "not_head", "ph", "p"], kind="mergesort")
    picked = order.drop_duplicates("id")
    without = int((~single[picked["pos"].to_numpy()]).sum())
    return picked["pos"].to_numpy(dtype=np.int64), without


def unit_totals(
    pp: pd.DataFrame, values: np.ndarray, rows: np.ndarray
) -> np.ndarray:
    """Sum of ``values`` over each unit's members, in ``rows``' order."""
    ids = pp["SPM_ID"].to_numpy(dtype=np.int64)
    sums = pd.Series(np.asarray(values, dtype=np.float64)).groupby(ids).sum()
    return sums.reindex(ids[rows]).to_numpy(dtype=np.float64)


def unit_weights(pp: pd.DataFrame, rows: np.ndarray) -> np.ndarray:
    """The SPM unit weight of each unit in ``rows`` (module docstring)."""
    return person_weights(pp)[rows]


def person_weighted_unit_totals(
    pp: pd.DataFrame, values: np.ndarray, rows: np.ndarray
) -> np.ndarray:
    """Each unit's weighted dollars of a person amount, in ``rows``' order.

    Every member's amount takes that member's own weight (MARSUPWT / 100),
    as ``overlay_billions`` weights person columns.
    """
    weighted = np.asarray(values, dtype=np.float64) * person_weights(pp)
    return unit_totals(pp, weighted, rows)


def overlay_billions(
    pp: pd.DataFrame,
    overlay: pd.DataFrame,
    unit_columns: Iterable[str] = (),
    person_columns: Iterable[str] = (),
) -> Dict[str, float]:
    """Weighted totals ($ billions) of overlay columns, joined by key.

    ``unit_columns`` are summed over each SPM unit and weighted once per
    unit; ``person_columns`` are weighted by each person's weight.
    """
    unit_columns, person_columns = list(unit_columns), list(person_columns)
    aligned = align_by_key(pp, overlay, unit_columns + person_columns)
    rows, _ = spm_unit_rows(pp)
    uw, pw = unit_weights(pp, rows), person_weights(pp)
    out: Dict[str, float] = {}
    for col in unit_columns:
        totals = unit_totals(pp, aligned[col].to_numpy(), rows)
        out[col] = float(np.dot(totals, uw) / 1e9)
    for col in person_columns:
        out[col] = float(np.dot(aligned[col].to_numpy(), pw) / 1e9)
    return out


def cps_unit_values(
    pp: pd.DataFrame, column: str, rows: np.ndarray
) -> Tuple[np.ndarray, int]:
    """A CPS SPM unit column read once per unit, and a count of units
    whose members disagree on it (Census repeats it on every member)."""
    values = pp[column].to_numpy(dtype=np.float64)
    ids = pp["SPM_ID"].to_numpy(dtype=np.int64)
    differing = int((pd.Series(values).groupby(ids).nunique() > 1).sum())
    return values[rows], differing


def cross_tab(
    cps: np.ndarray,
    pe: np.ndarray,
    weights: np.ndarray,
    cps_weighted: Optional[np.ndarray] = None,
    pe_weighted: Optional[np.ndarray] = None,
) -> Dict[str, dict]:
    """Receipt > 0 on each side, the 2x2 cells and dollars both ways.

    Counts take ``weights``. A side's dollars are its values times
    ``weights``, unless ``cps_weighted`` or ``pe_weighted`` gives each
    row's dollars already weighted (a person amount summed over a unit
    with each member's own weight).
    """
    cps = np.asarray(cps, dtype=np.float64)
    pe = np.asarray(pe, dtype=np.float64)
    weights = np.asarray(weights, dtype=np.float64)
    cw = (
        cps * weights
        if cps_weighted is None
        else np.asarray(cps_weighted, dtype=np.float64)
    )
    pw = (
        pe * weights
        if pe_weighted is None
        else np.asarray(pe_weighted, dtype=np.float64)
    )
    c, p = cps > 0, pe > 0
    cells = {
        "cps_positive": c,
        "pe_positive": p,
        "both": c & p,
        "cps_only": c & ~p,
        "pe_only": ~c & p,
        "neither": ~c & ~p,
    }
    return {
        "weighted": {k: float(weights[m].sum()) for k, m in cells.items()},
        "unweighted": {k: int(m.sum()) for k, m in cells.items()},
        "dollars_billions": {
            "cps": float(cw.sum() / 1e9),
            "pe": float(pw.sum() / 1e9),
            "cps_both": float(cw[c & p].sum() / 1e9),
            "cps_only": float(cw[c & ~p].sum() / 1e9),
            "pe_both": float(pw[c & p].sum() / 1e9),
            "pe_only": float(pw[~c & p].sum() / 1e9),
        },
    }


def participation_diagnostics(pp: pd.DataFrame, overlay: pd.DataFrame) -> dict:
    """CPS-reported receipt against PolicyEngine US amounts, by program.

    ``pp`` holds CPS ASEC persons (PH_SEQ, P_SEQ, SPM_ID, SPM_HEAD,
    MARSUPWT and the receipt columns); ``overlay`` is a transfer overlay.
    The two are joined by key; see the module docstring for weights.
    """
    pe_cols = [pe for _, _, _, pe in PARTICIPATION_PROGRAMS]
    aligned = align_by_key(pp, overlay, pe_cols)
    rows, without_head = spm_unit_rows(pp)
    uw, pw = unit_weights(pp, rows), person_weights(pp)
    programs: Dict[str, dict] = {}
    for name, level, cps_name, pe_col in PARTICIPATION_PROGRAMS:
        pe = aligned[pe_col].to_numpy()
        levels = PARTICIPATION_DOLLAR_LEVELS[name]
        entry: dict = {
            "level": level,
            "cps_receipt": PARTICIPATION_NOTES[name]["cps"],
            "pe_amount": PARTICIPATION_NOTES[name]["pe"],
            "dollar_levels": dict(levels),
        }
        if level == "person":
            cps = pp[cps_name].to_numpy(dtype=np.float64)
            entry.update(cross_tab(cps, pe, pw))
            programs[name] = entry
            continue
        if cps_name == "cps_tanf_assistance":
            cps_person = cps_tanf_assistance(pp)
            cps = unit_totals(pp, cps_person, rows)
        else:
            cps_person = None
            cps, differing = cps_unit_values(pp, cps_name, rows)
            entry["units_whose_members_differ_on_cps_value"] = differing
        cps_weighted = pe_weighted = None
        if levels["cps"] == "person":
            if cps_person is None:
                raise ValueError(f"{name}: CPS {cps_name} is a unit column")
            cps_weighted = person_weighted_unit_totals(pp, cps_person, rows)
        if levels["pe"] == "person":
            pe_weighted = person_weighted_unit_totals(pp, pe, rows)
        entry.update(
            cross_tab(
                cps,
                unit_totals(pp, pe, rows),
                uw,
                cps_weighted=cps_weighted,
                pe_weighted=pe_weighted,
            )
        )
        programs[name] = entry
    return {
        "join": JOIN_RULE,
        "weights": {
            "person": PERSON_WEIGHT_RULE,
            "spm_unit": SPM_UNIT_WEIGHT_RULE,
            "participation": PARTICIPATION_DOLLAR_RULE,
        },
        "persons": int(len(pp)),
        "weighted_persons": float(pw.sum()),
        "spm_units": int(len(rows)),
        "weighted_spm_units": float(uw.sum()),
        "spm_units_without_one_head": without_head,
        "programs": programs,
    }


def sum_chunks(
    parts: Sequence[Optional[Mapping]], what: str
) -> Optional[dict]:
    """Add chunk diagnostics into one year's (counts and dollars add).

    Household chunks hold whole SPM units, so every count and dollar total
    adds across chunks. Text fields must agree. Returns None when no chunk
    has the diagnostics and fails when only some do.
    """
    present = [p for p in parts if p is not None]
    if not present:
        return None
    if len(present) != len(parts):
        raise ValueError(
            f"{len(parts) - len(present)} of {len(parts)} chunks have no "
            f"{what}"
        )
    return _add_all(present, what)


def _add_all(values: List, where: str):
    first = values[0]
    if isinstance(first, Mapping):
        keys = list(first)
        if any(not isinstance(v, Mapping) or list(v) != keys for v in values):
            raise ValueError(f"{where}: the chunks' fields differ")
        return {
            k: _add_all([v[k] for v in values], f"{where}.{k}") for k in keys
        }
    if isinstance(first, bool) or not isinstance(first, (int, float)):
        if any(v != first for v in values):
            raise ValueError(f"{where}: the chunks disagree ({values[:3]})")
        return first
    if any(
        isinstance(v, bool) or not isinstance(v, (int, float)) for v in values
    ):
        raise ValueError(f"{where}: the chunks' values are not all numbers")
    if all(isinstance(v, int) for v in values):
        return int(sum(values))
    return float(sum(values))
