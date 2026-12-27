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

## Build the PolicyEngine overlays

With the CPS ASEC ZIP files in the local cache and all changes under
`povcalc/` and `scripts/` committed, run this command from the repository
root. Choose a new or empty directory for `DIR` outside the overlay cache,
`povcalc/` and `scripts/`.

```bash
uv run --no-project --python 3.13 --with-requirements scripts/requirements-policyengine.txt --with-editable . python scripts/build_policyengine_overlays.py --out DIR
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

## United Kingdom

`povcalc.uk` applies the same approach to UK low-income and poverty
measures. One grammar, `UKPovertyMeasure`, expresses DWP's Households Below
Average Income (HBAI) relative and absolute measures before and after
housing costs (FYE 2025 and FYE 2011 anchors), the Child Poverty Act 2010
and Child Poverty (Scotland) Act 2017 measures, and labelled approximations
of the Social Metrics Commission measure, the Minimum Income Standard,
destitution income and energy cost burden. Every tax and benefit comes from
PolicyEngine UK (`policyengine[uk]==6.28.0`, which pins `policyengine-uk`
3.0.1) run on the Microcosm UK national release for 2024-25.

- Toggle the unit, each income component, each deduction, housing costs,
  the share of the median, the anchor, the inflation index, the
  equivalence scale and the median's source and geography.
- Decompose BHC to AHC, HBAI to SMC-style (64-coalition Shapley), and
  market income to HBAI net income.
- Verify in two tiers: exact reconstruction of the model's own HBAI income
  and poverty flags, then reported gaps against published HBAI tables.
- Open the UK workbench with `?country=uk`. US links are unchanged.

Real unit-level UK data is never committed or deployed. The repository
ships a synthetic fixture and synthetic bundles, and aggregates built from
them, all marked `synthetic: true`. See
[data and licensing](docs/uk/data-and-licensing.md).

Quickstart on the synthetic fixture (no model, no microdata):

```py
from pathlib import Path

from povcalc.uk import (
    UKPovertyMeasure,
    compute_bhc_to_ahc_bridge,
    evaluate_uk_measure,
    load_uk_bundle,
)
from povcalc.uk.spec import build_uk_presets

fixture = Path("tests/fixtures/uk/units_uk_fixture.json")
bundle = load_uk_bundle(2024, bundle_path=fixture)
ref = bundle["fixture_ref"]  # synthetic reference values for the fixture

ahc = UKPovertyMeasure.from_preset("hbai_relative_ahc", ref=ref)
without_uc = UKPovertyMeasure.from_preset(
    "hbai_relative_ahc", ref=ref, include_universal_credit=False
)
anchored = UKPovertyMeasure.from_preset("hbai_absolute_ahc", ref=ref)

for spec in (ahc, without_uc, anchored):
    result = evaluate_uk_measure(bundle, spec, ref=ref)
    print(spec.name, result["all_pct"], result["child_pct"])

presets = build_uk_presets(ref["methods"])
print(compute_bhc_to_ahc_bridge(bundle, ref=ref, presets=presets))
```

To run on Microcosm UK instead, build the bundles locally
(`scripts/uk/build_uk_bundles.py`), then call `load_uk_bundle(year)` and
omit `ref` to use the packaged reference data.

Documentation:

- [Methodology](docs/uk/methodology.md): the grammar, resources, median and
  line, every preset, and where each measure departs from the published one.
- [Data and licensing](docs/uk/data-and-licensing.md): model and dataset
  pins, the bundle schema, and the publication position.
- [Verification](docs/uk/verification.md): the two tiers and how to rebuild
  every artefact.
- Methods paper: `paper/uk-poverty-measurement.qmd`.
