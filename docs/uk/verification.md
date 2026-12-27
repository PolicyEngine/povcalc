# UK verification

`povcalc.uk` verifies its results in two tiers, as the US side does. Tier 1
checks that povcalc reconstructs the model's own outputs exactly. Tier 2
compares the model with published statistics and reports the gaps. Only
tier 1 is a pass-or-fail check.

## Tier 1: exact reconstruction of the model

The builder runs these checks in floating point before rounding, and again
on the integer bundle. Bundles are written only after every requested year
and the policyengine.py cross-check (item 8) pass. A build that skips the
cross-check is recorded as not having passed tier 1. The artifact build
then checks each bundle's hash and the tier-1 result in the build record,
and refuses bundles that do not match.

1. **Income before the zero reset.** The HBAI adds minus the HBAI
   subtracts equal `hbai_household_net_income_before_reset_to_zero` for
   every household, to the penny in floating point and exactly on the
   integer bundle through `resid_bhc`. The audit reports the largest
   difference and the largest residual, and fails if a residual is larger
   than rounding the unit's columns can produce.
2. **Zero reset.** `max(0, bhc_pre)` equals `hbai_household_net_income`.
3. **After housing costs.** BHC income minus the five HBAI housing costs
   equals `hbai_household_net_income_ahc`.
4. **Equivalisation.** The factor recomputed from the unit's adults and
   children and the `policyengine-uk` weights equals
   `household_equivalisation_bhc` and `household_equivalisation_ahc` for
   every household.
5. **Absolute low income.** Flags recomputed from bundle columns and the
   parameter lines equal `in_poverty_bhc`, `in_poverty_ahc`,
   `in_absolute_poverty_fye2011_bhc` and `in_absolute_poverty_fye2011_ahc`,
   with no mismatch on floating-point values. On the integer bundle a
   mismatch is allowed only within one pound of the line, and is counted.
6. **Relative low income.** The engine's median equals the model's
   person-weighted median, and the flags equal `in_relative_poverty_bhc`
   and `in_relative_poverty_ahc`, with no mismatch on floating-point
   values. On the integer bundle the audit reports both medians and the
   households whose flag differs because of rounding, allowed only within
   one pound of the line.
7. **Weight conservation.** Person weights sum to the model's person
   weights; children, working-age adults and pensioners sum to all people
   in every unit; benefit-unit totals sum to household totals for every
   money column.
8. **policyengine.py cross-check.** policyengine.py's own headline poverty
   outputs equal the bundle's, within a small tolerance set in the
   builder. A larger difference stops the build.

Two further tests hold the engines to the same standard on the committed
synthetic fixture. The engine tests require the absolute presets to
reproduce the fixture's `pe` flags with no mismatch. The parity test
(`tests/uk/test_uk_python_js_parity.py`) requires Python and JavaScript to
classify every fixture unit identically and to agree on rates to 1e-9,
for every preset and for 200 seeded random specs. Both engines are also held
to the committed file `tests/fixtures/uk/expected_results.json`.

## Tier 2: comparison with published statistics

Tier 2 reports gaps between the model and published figures. It is not a
CI gate: Microcosm UK is not calibrated to poverty, and PolicyEngine models
entitlement and take-up where HBAI uses administrative records linked to
the survey for most benefits.

- **Comparators.** The comparison covers HBAI percentages and medians. They
  come from the HBAI FYE 2025 data tables (pinned with a sha256 in
  `data/uk_benchmark_sources/`): rates for
  children, working-age adults, pensioners and all people, relative BHC and
  AHC at each published share of the median, absolute BHC and AHC, and
  breakdowns by region and nation (3-year averages, shown as context only
  until the bundles hold the same three years), tenure and family
  type. Counts, persistent low income, the Scottish Government's child
  poverty statistics and CRSP's below-MIS series are not compared.
  Other published series, such as the Social Metrics Commission's rates and
  the fuel poverty statistics, are shown for context on the Targets and
  reference tab, with no gap. Each entry records its value, unit,
  period, source, table and retrieval date in
  `povcalc/uk/data/hbai_benchmarks.json` and its companions.
- **What is reported.** For each headline cell, the model value, the
  published value and the gap in percentage points, and the model median
  against the published median.
- **Review thresholds.** `receipt_uk.json` flags a cell for investigation
  when its gap exceeds a review threshold. The thresholds are povcalc
  method choices, not published statistics, recorded with their rationale
  in `povcalc/uk/data/methods.json` (status `povcalc_choice`):
  `benchmark_review_overall_pp` for all-people rates,
  `benchmark_review_group_pp` for children, working-age and pensioner
  rates, `benchmark_review_breakdown_pp` for nation, region, tenure and
  family-type categories (nations and regions are three-year averages),
  and
  `benchmark_review_median_share` for medians (a relative gap). A flagged
  cell needs a written explanation, passed to the build with
  `--explanations`; the Verification tab says when none is recorded.
  Typical causes are modelled take-up against HBAI's administrative benefit
  records, HBAI's top-income adjustment, and the
  SPI component of Microcosm UK.
- **Combined low income and material deprivation.** The
  `cpa2010_combined_low_income` and `scotland2017_combined_low_income`
  presets compute only the low-income leg (the `broad_median_share_70`
  line). The published
  combined rate is listed as context, labelled "Not comparable: model has
  no material deprivation items", with no gap and no flag, and is never
  set against the target as a gap. Where the published low-income series
  at that share of the median is pinned (HBAI table 4.5db for children,
  BHC), the
  low-income leg is compared with it
  (`povcalc.uk.spec.UK_PRESET_PUBLISHED_COMPARISON`).
- **Projection years.** The 2025 and 2026 bundles have no published
  comparator and are labelled projections.

The review thresholds do not use DWP's confidence intervals, which are not
yet pinned. A cell that rests on few survey households carries a "thin
support" label.

The tier-2 table appears in the Verification tab and in the paper once
real-data aggregates are approved for publication. Until then it is
visible only in local builds; the committed receipt is synthetic, and its
tables describe no real population. The published HBAI side of the table
is public and committed.

## Rebuilding

All commands run from the repository root. Committed tests need neither
`policyengine-uk` nor a network; tests that need the model skip without
it.

```bash
# Tests
python -m pytest -q tests/uk
python -I -m pytest -q tests/test_no_policy_literals.py
cd web && npm test && cd ..   # the test script lists the UK test files

# Synthetic fixture and bundles (no model, no microdata)
python scripts/uk/make_uk_fixture.py

# Parameters generated from policyengine-uk (needs the model)
python scripts/uk/build_pe_uk_parameters.py --check

# Real bundles into ~/.cache/povcalc/uk/ (needs the model and a token)
pip install -r scripts/uk/requirements-policyengine-uk.txt
python scripts/uk/build_uk_bundles.py

# Aggregates: synthetic (committed) or real (local only)
python scripts/uk/build_uk_artifacts.py --synthetic
python scripts/uk/build_uk_artifacts.py

# Paper tables from the committed synthetic receipt, then the paper
python paper/_generate_uk_tables.py
quarto render paper/uk-poverty-measurement.qmd
```

To render the paper against a local real-data receipt without touching the
committed tables, pass `--receipt` and `--out`:

```bash
python paper/_generate_uk_tables.py \
  --receipt ~/.cache/povcalc/uk/receipt_uk.json --out /tmp/uk_tables
```

`tests/uk/test_uk_docs.py` checks that `methodology.md` names every preset
and every spec field, that every external link in the UK docs and paper is
a source recorded in the reference JSON, that the docs type no result
into prose, and that the committed tables in `paper/_generated/uk_*.md`
match a fresh render of the committed receipt.
