# povcalc

Composable US poverty measurement engine, microdata verifier, OPM→SPM deconstructor, Stata code generator, and zero-backend interactive web workbench.

## What it does

- **Row-by-row `diff == 0` CPS ASEC verification (2018–2025, 1,221,587 person-rows):** Recomputes OPM (`POV_UNIV`, `FTYPE == 3` → `FTYPE == 1` pooling, `FPERSONS`, `FRELU18`, 21-column `FTOTVAL`, 48-cell official Census `FPOVCUT`, and arithmetic poverty status `opm_ftotval < opm_fpovcut`) and SPM (`SPM_TOTVAL` summed from person `PTOTVAL`; `SPM_RESOURCES` from Census's published SPM unit tax, in-kind and expense columns; `SPM_POOR` against Census's published `SPM_POVTHRESHOLD`; and `SPM_MEDXPNS == sum(PHIP_VAL + PEMCPREM + PMED_VAL + POTC_VAL)`) with **0 core mismatches** across all 8 years. These checks confirm that `povcalc` reads and combines the public-use columns correctly; they do not independently derive Census's resource or threshold inputs. Census's published `PERLIS` flag differs from arithmetic OPM status for 3 RY2020 persons because of public-use `INT_VAL` disclosure rounding (0 in the other seven years). Explicitly accounts for Census's `$1` break-even sentinel rule.
- **Composable measure-agnostic `PovertyMeasure` grammar:** Start from `opm`, `spm`, `fpl` (official HHS ASPE 48+DC/AK/HI guidelines), or `hipm` (`povcalc`'s public-use approximation of the Health-Inclusive Poverty Measure, using state-by-age ACA SLCSP benchmarks, statutory CMS Medicare Part B/D premiums and the CMS Medicare Advantage OOP cap; within `0.20 pp` of the rates in Census's HIPM working papers for 2022–2024, though it departs from Census's method in benchmark geography, Medicare need and the value of unsubsidized coverage) and toggle any unit, cash source, in-kind transfer, tax, refundable credit, nondiscretionary expense, geographic adjustment (Census NGA), housing tenure split, equivalence scale (3-parameter or 1995 NAS `(A + pK)^f`), threshold anchoring, **23 BLS/BEA inflation indices plus BLS's posted FCSUti price index (`bls_fcsuti`) and an approximate FCSUti composite (`fcsuti_cpi`)**, or multiplier.
- **OPM → SPM decompositions:**
  - Exact 10-step sequential waterfall (`diff == 0` at both ends), separating MOOP from work/childcare and threshold level from tenure and geographic adjustment.
  - Exact order-independent **64-coalition Shapley attribution** (`unit_and_universe + sum(6 Shapley values) == SPM - OPM`).
  - **Over-time trend divergence** (`ΔSPM − ΔOPM` over `2021→2025` and `2022→2025`).
  - Census P60 marginal element effects (P60-290 Tables 5 and 6; Tables B-6 and B-7 in P60-283 and P60-287).
- **Reproducible Stata `.do` export:** Emits either pure native Stata scripts (with `assert ... == 0` guards) or Stata 16+ `python:` bridge scripts.
- **Zero-backend interactive web app (`web/`):** Evaluates any toggle combination across all ~55,400 SPM units (~60,000 OPM units) directly in the browser in **<5 ms** from compact ~3.2 MB gzipped unit bundles.

## Quickstart

```python
from povcalc import (
    PRESETS,
    PovertyMeasure,
    compute_opm_to_spm_bridge,
    compute_shapley_opm_to_spm,
    evaluate_inflation_index_sweep,
    evaluate_measure,
    generate_stata_do,
    load_asec_microdata,
    verify_microdata_identities,
)

df = load_asec_microdata(2025)
assert verify_microdata_identities(df).all_core_zero

# Start from any base and override individual toggles
spm_no_geoadj = PovertyMeasure.from_base("spm", geographic_adjustment=False)
spm_anchored_pce = PovertyMeasure.from_base("spm", anchor_year=2021, inflation_index="pce")
hipm = PovertyMeasure.from_base("hipm")

print(evaluate_measure(df, spm_no_geoadj))
print(compute_shapley_opm_to_spm(df))
open("replicate_2025.do", "w").write(generate_stata_do(spm_anchored_pce, 2025))
```

## Web app

```bash
cd web
npm install
npm run dev
```

### Updating the web data

When changing any versioned web data files, choose a new `DATA_VERSION` in
`web/src/App.jsx`. The artifact builder records the new version and file
hashes in `web/public/data/summary.json`. After rebuilding the administrative
benchmarks or Microcosm bundles separately, run the same record and version
check from the repository root:

```bash
python scripts/record_web_data.py
```

Commit the data files, summary and version together. CI checks that the
summary describes the exact bytes that ship with it.
