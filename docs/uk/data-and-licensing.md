# UK data and licensing

This document describes the data behind `povcalc.uk`, how the unit bundles
are built, what the repository and the public site contain, and why.

## Model and dataset

- **Model.** The UK build runs through `policyengine` (policyengine.py)
  6.28.0, installed as `policyengine[uk]==6.28.0`
  (`scripts/uk/requirements-policyengine-uk.txt`). That release pins
  `policyengine-uk` 3.0.1 and `policyengine-core` 3.43.0 and certifies
  them for the dataset build below. Newer `policyengine-uk` releases are
  not used until a `policyengine` release certifies them.
- **Dataset.** The Microcosm UK national release for 2024-25
  (`microcosm-uk-2024-25-national`), the UK default that policyengine.py
  6.28.0 certifies. The builder does not resolve "latest" itself: it uses
  the dataset the installed `policyengine` bundle certifies and records the
  build id, revision and sha256 it was given. The dataset's base period is
  `policyengine-uk` period 2024 (FYE 2025). As of 2026-12-14 this is also
  the newest released national build on the Microcosm UK data repository;
  a later build exists only under `staged/` and is not released or
  certified, so it is not used.
- **Provenance record.** `povcalc/uk/data/policyengine_uk_build.json`
  records the `policyengine` version and bundle id, the resolved
  `policyengine-uk` and `policyengine-core` versions, the dataset release,
  build, revision and sha256, the build date, and whether the step 0
  compatibility gate and the tier-1 audit passed. It holds nothing computed
  from the microdata: household counts, aggregate gaps, cross-check
  differences, medians and the hashes of the real bundles stay in the
  local record `~/.cache/povcalc/uk/policyengine_uk_build.local.json`
  (and, for the dev server, in the gitignored `web/public/data/uk/local/`).

Microcosm UK is calibrated to administrative and survey totals (benefit
caseloads and spending, income tax, demographics and others). It is not
calibrated to any poverty rate or income-distribution target, so model
poverty rates are estimates to compare with HBAI, not reproductions of it
(see [Verification](verification.md)).

## How bundles are built

`scripts/uk/build_uk_bundles.py` runs locally, never in CI:

1. Step 0 checks that the dataset loads on the installed model, that every
   variable the builder reads exists, and that a few weighted aggregates
   sit near the release's own diagnostics. A failure stops the build.
2. `policyengine.uk.managed_microsimulation()` materialises the certified
   dataset and returns a `policyengine-uk` microsimulation with its
   provenance attached. The builder never passes an unmanaged dataset or a
   raw Hugging Face path.
3. For each bundle year the builder computes every HBAI add and subtract,
   the five AHC housing costs, the extra costs and assets, the HBAI person
   classifications and the model's own poverty outputs, and aggregates them
   to households and benefit units.
4. It runs the tier-1 audit and writes `units_uk_{year}.json.gz` to
   `~/.cache/povcalc/uk/`, outside the repository.

A cross-check runs policyengine.py's own poverty outputs through
`policyengine.uk.ensure_datasets` and compares their headline rates with
the bundle's. Bundles are written only if every year passes the tier-1
audit and this check.

The Hugging Face token is read from the `HUGGING_FACE_TOKEN` environment
variable. Nothing prints, logs or writes it.

## Unit bundle schema

Bundles follow the schema `povcalc-uk-units/2`: UTF-8 JSON, columnar, with
money in whole pounds per year and weights as integers scaled by
`weight_scale`. The same schema serves the real bundles, the synthetic
bundles and the test fixture.

| Part | Content |
|---|---|
| Header | `schema`, `country`, `year` (the `policyengine-uk` period), `fiscal_year_label`, `dataset`, `release`, `build`, `policyengine_uk_version`, `synthetic`, `calculated_only`, `weight_scale`, `base_year` |
| `codes` | Label lists for `region`, `country`, `tenure`, `famtype`, `work` and `mis_type`; a unit's code is the index into the list |
| `household` | One row per household with positive weight |
| `benefit_unit` | The same columns per benefit unit, plus `hh`, the index of its household |
| `pe` | The model's own outputs per household, for verification |
| `audit` | The tier-1 audit |

Unit table columns, identical in `household` and `benefit_unit`:

| Group | Columns |
|---|---|
| Person weights | `w_all`, `w_child`, `w_wa`, `w_pen`, `w_dis` (people in units with a disabled member), `w_inwork` (people in units with an adult in work) |
| Counts | `nper`, `n_adult`, `n_ch_u14`, `n_ch_14p`, `n_pen`, `hage` (head's age) |
| Codes | `region`, `country`, `tenure`, `famtype`, `work`, `any_dis`, `mis_type` (−1 when no MIS type covers the unit) |
| Market and private income | `emp`, `semp`, `tloss`, `inv`, `ppen`, `ptrans` |
| State support | `sp`, `uc`, `legacy`, `pc`, `cb`, `scp`, `disab`, `carer`, `contrib`, `othben`, `cts`, `inkind`, `oth_add` |
| Deductions | `it`, `ni`, `ct`, `pencon`, `slr`, `maint`, `oth_sub` |
| Housing | `rent`, `water`, `mortint`, `strins`, `svc`, `mortcap` |
| Other costs and assets | `childcare`, `energy`, `liquid` |
| Reported benefits (base year only) | one `rep_*` and one `mod_*` column for each benefit group |
| Integer residual | `resid_bhc` |

The `pe` block holds, per household, `bhc_pre`, `bhc`, `ahc`, the
equivalisation factors times 10,000 (`eq_bhc_1e4`, `eq_ahc_1e4`) and the
model's poverty flags (`abs_poor_bhc`, `abs_poor_ahc`, `abs11_poor_bhc`,
`abs11_poor_ahc`, `rel_poor_bhc`, `rel_poor_ahc`), plus the model's medians
and lines as scalars.

[Methodology](methodology.md) maps each column to its spec flag.

## Licensing and publication

The dataset is held in a private repository. It derives from the Family
Resources Survey, which the UK Data Service distributes under its End User
Licence, and from the HMRC Survey of Personal Incomes public use tape. The
release manifest records an HMRC condition that analyses of the tape go to
HMRC before they are distributed or published.

povcalc therefore keeps three kinds of output apart:

| Output | Where it lives | Committed or deployed |
|---|---|---|
| Real unit bundles | `~/.cache/povcalc/uk/`, and `web/public/data/uk/local/` for the local demo | Never |
| Real aggregates (receipt, summary, reference for the real build) | `~/.cache/povcalc/uk/` and `web/public/data/uk/local/` | Not until a named person at PolicyEngine approves publication |
| Synthetic bundles, the test fixture, and aggregates built from them | `tests/fixtures/uk/`, `web/public/data/uk/`, `povcalc/uk/data/receipt_uk.json` | Committed, each marked `synthetic: true` |

The builder refuses to write under `web/public/` without
`--i-have-publication-approval`, except into the gitignored local demo
folder. `paper/_generate_uk_tables.py` refuses to write real-data tables
into `paper/_generated/` without the same flag. The committed paper and
docs are rendered against the synthetic receipt and say so.

Before the UK mode shows real figures in public, a named person at
PolicyEngine confirms whether aggregate outputs from Microcosm UK need the
HMRC notice, and whether any disclosure-controlled unit bundle may ever be
published. Area tables (by nation and region) follow the disclosure rules
in `policyengine.disclosure`, which count distinct source households
rather than rows.

### Published-aggregates mode

Until real bundles are approved, the app runs the live toggle workbench on
synthetic bundles behind a persistent banner. Figures for the named
measures come from the summary built at artefact build time. When real
bundles are approved, only `reference.json` changes: it lists them under
`published_bundles`.

### Local demo with real data

For local development only:

```bash
python scripts/uk/build_uk_bundles.py --local-demo
python scripts/uk/build_uk_artifacts.py --local-demo
cd web && npm run dev    # then open ?country=uk
```

These write real bundles, `summary.json` and `reference.json` into
`web/public/data/uk/local/`, which `.gitignore` excludes. Only the
development server reads that folder, and the app shows a "Local Microcosm
UK data (not published)" badge while it does.

**Do not deploy a local `vite build`.** A local build copies `public/`,
including `data/uk/local/`, into `web/dist/`. Deploy only builds made in a
clean checkout, where that folder does not exist.

## Synthetic data

`scripts/uk/make_uk_fixture.py` draws a seeded synthetic population with no
model and no microdata, and writes the test fixture
(`tests/fixtures/uk/units_uk_fixture.json`) and the synthetic bundles
(`web/public/data/uk/units_uk_synthetic_{year}.json.gz`). The fixture
carries its own `fixture_ref` block of clearly synthetic equivalence
weights, lines, indices and budgets, so tests never depend on real policy
values. Its `pe` block is computed from that block by the formulas in
[Methodology](methodology.md). Synthetic figures describe no real
population.
