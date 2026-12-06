# povcalc

Composable US poverty measurement engine, microdata verifier, OPM→SPM deconstructor, Stata code generator, and zero-backend interactive web workbench.

## What it does

- **Row-by-row `diff == 0` CPS ASEC verification (2021–2025, 719,984 person-rows):** Reconstructs OPM (`POV_UNIV`, `FTYPE == 3` → `FTYPE == 1` pooling, `FPERSONS`, `FRELU18`, 21-column `FTOTVAL`, 48-cell official Census `FPOVCUT`, `PERLIS == 1`) and SPM (`SPM_TOTVAL`, `SPM_FEDTAX`, `SPM_STTAX`, `SPM_FICA`, `SPM_RESOURCES`, `SPM_POOR`) with **0 core mismatches** across all 5 years. Explicitly accounts for Census's `$1` break-even sentinel rule.
- **Composable `PovertyMeasure` grammar:** Start from `opm`, `spm`, `fpl` (official HHS ASPE 48+DC/AK/HI guidelines), or `ppm` (Pilot Principal Poverty Measure following NASEM 2023 and Hyson, Korenman, & Ellen) and toggle any unit, cash source, in-kind transfer, tax, refundable credit, nondiscretionary expense, geographic adjustment (Census NGA), housing tenure split, equivalence scale (SPM 3-parameter or 1995 NAS `(A + pK)^f`), threshold anchoring, **24 BLS/BEA inflation indices**, or multiplier.
- **OPM → SPM decompositions:**
  - Exact 10-step sequential waterfall (`diff == 0` at both ends), separating MOOP from work/childcare and threshold level from tenure and geographic adjustment.
  - Exact order-independent **64-coalition Shapley attribution** (`unit_and_universe + sum(6 Shapley values) == SPM - OPM`).
  - **Over-time trend divergence** (`ΔSPM − ΔOPM` over `2021→2025` and `2022→2025`).
  - Census P60 Table 5 marginal element effects.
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
ppm = PovertyMeasure.from_base("ppm")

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
