# povcalc

Composable US poverty measurement engine, microdata verifier, OPM→SPM deconstructor, Stata code generator, and zero-backend interactive web workbench.

## What it does

- **Row-by-row `diff == 0` CPS ASEC verification (2018–2025, 1,221,587 person-rows):** Recomputes OPM (`POV_UNIV`, `FTYPE == 3` → `FTYPE == 1` pooling, `FPERSONS`, `FRELU18`, 21-column `FTOTVAL`, 48-cell official Census `FPOVCUT`, and arithmetic poverty status `opm_ftotval < opm_fpovcut`) and SPM (`SPM_TOTVAL` summed from person `PTOTVAL`; `SPM_RESOURCES` from Census's published SPM unit tax, in-kind and expense columns; and `SPM_POOR` against Census's published `SPM_POVTHRESHOLD`) with **0 core mismatches** across all 8 years. The SPM checks cover all 1,221,587 person-rows; the OPM checks cover the 1,219,471 people in the official poverty universe. These checks confirm that `povcalc` reads and combines the public-use columns correctly; they do not independently derive Census's resource or threshold inputs. Census's published `PERLIS` flag differs from arithmetic OPM status for 3 RY2020 persons, whose families' interest income Census top-coded (0 in the other seven years). Explicitly accounts for Census's `$1` break-even sentinel rule.
- **Composable measure-agnostic `PovertyMeasure` grammar:** Start from `opm`, `spm`, `fpl` (official HHS ASPE 48+DC/AK/HI guidelines), or `hipm` (`povcalc`'s public-use approximation of the Health-Inclusive Poverty Measure, using state-by-age ACA SLCSP benchmarks, CMS Medicare Part B/D premiums and the CMS Medicare Advantage OOP cap; within `0.20 pp` of the all-person rates in Census's HIPM working papers for 2022–2024, though it departs from Census's method in benchmark geography, Medicare need and the value of unsubsidized coverage) and toggle any unit, cash source, in-kind transfer, tax, refundable credit, nondiscretionary expense, geographic adjustment (Census NGA), housing tenure split, equivalence scale (3-parameter or 1995 NAS `(A + pK)^f`), threshold anchoring, **23 BLS/BEA inflation indices plus BLS's posted FCSUti price index (`bls_fcsuti`) and an approximate FCSUti composite (`fcsuti_cpi`)**, or multiplier.
- **OPM → SPM decompositions:**
  - Exact 9-step sequential waterfall (`diff == 0` at both ends), separating MOOP from work/childcare and threshold level from tenure and geographic adjustment.
  - Exact **64-coalition Shapley attribution** (`unit_and_universe + sum(6 Shapley values) == SPM - OPM`). The unit and universe step always comes first; the six Shapley values do not depend on order.
  - **Over-time trend divergence** (`ΔSPM − ΔOPM` to 2025 from 2018, 2019, 2021, and 2022).
  - Census P60 marginal element effects (P60-290 Tables 5 and 6; Tables B-6 and B-7 in P60-283 and P60-287).
- **Reproducible Stata `.do` export:** Emits either pure native Stata scripts (with asserts that recomputed resources equal Census's) or `python:` bridge scripts. Both need Stata 16 or later.
- **Zero-backend interactive web app (`web/`):** Evaluates any toggle combination directly in the browser, across every unit in a year (~55,400 SPM units and ~60,000 OPM units in 2025), from gzipped unit bundles of 10–12 MB a year. It loads them only for a custom measure; presets use precomputed rates.

## Install

`povcalc` isn't on PyPI, so install it from GitHub. It needs Python 3.11 or later.

```bash
pip install "git+https://github.com/PolicyEngine/povcalc"
```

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

# Downloads the Census file (about 140 MB) the first time
df = load_asec_microdata(2025, download=True)
assert verify_microdata_identities(df).all_core_zero

# Start from any preset and override individual settings
spm_no_geoadj = PovertyMeasure.from_preset("spm", geographic_adjustment="none")
spm_anchored_pce = PovertyMeasure.from_preset("spm", anchor_year=2021, inflation_index="pce")
hipm = PovertyMeasure.from_preset("hipm")

print(evaluate_measure(df, spm_no_geoadj))
print(compute_shapley_opm_to_spm(df))
open("replicate_2025.do", "w").write(generate_stata_do(spm_anchored_pce, 2025))
```

## Census survey files

Keep CPS ASEC ZIP files and Census's six [corrected SPM extracts](https://www2.census.gov/programs-surveys/supplemental-poverty-measure/extracts/)
(`spm_2019_extract.xlsx` through `spm_2024_extract.xlsx`) in
`~/.cache/spm-calculator/cps-asec` or set `POVCALC_CPS_CACHE`.
`load_asec_microdata(year, download=True)` downloads missing files and
checks their SHA-256 hashes. The harmonized series uses Census's corrected
thresholds and resources for those six years. The original SPM still uses
the survey alone. A full build requires all six extracts.

## Build the PolicyEngine overlays

First run `python scripts/build_taxsim_overlays.py --out TAXSIM_DIR` with
`POVCALC_TAXSIM_BIN` set to the binary built from TAXSIM commit `1e9dc85`.
The PolicyEngine build reads its payment-year state rebates.
With the CPS ASEC ZIP files in the local cache and all changes under
`povcalc/` and `scripts/` committed, run this command from the repository
root. Choose a new or empty directory for `DIR` outside the overlay cache,
`povcalc/` and `scripts/`.

```bash
uv run --no-project --python 3.13 --with-requirements scripts/requirements-policyengine.txt --with-editable . python scripts/build_policyengine_overlays.py --taxsim-overlays TAXSIM_DIR --out DIR
```

Allow about 45 minutes for all five years, based on a timed sample.
The build writes one row per CPS person to `policyengine_tax_<year>.csv.gz`
for 2021–2025 and `policyengine_transfer_<year>.csv.gz` for 2024–2025.
PolicyEngine US calculates SNAP, SSI, TANF, WIC and school lunch. It starts
from the benefits families report in CPS ASEC and checks who is eligible. SSI
that includes payments for a child, cash assistance reported without TANF,
housing subsidies, LIHEAP and broadband keep their CPS ASEC values. So does the
Summer EBT in Census's lunch value, except in 2025 if a child in the household
usually ate school lunches.

Each `year_<year>.json` records that year's inputs, output hashes and checks.
`policyengine_us_build.json` combines the records in `DIR`. If a year fails,
the build records the failure and continues with the remaining years.
A year built from other code or package versions than the run started with
fails too. Repeat the whole run in a new directory after fixing the problem.
A run claims `DIR` with `build.pending` and removes it when done, so a second
run can't write there. If a run leaves `build.pending` but no
`policyengine_us_build.json`, it stopped early, so start again in a new
directory.
Installing the overlays is a separate step.

## Web app

```bash
cd web
npm install
npm run dev
```
