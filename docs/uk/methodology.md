# UK poverty measurement in povcalc: methodology

This document describes how `povcalc.uk` defines and computes UK low-income
and poverty measures. It covers the measure grammar, how resources, the
median and the line are computed, every named preset, and where each
computed measure departs from the official or published one.

Companion documents:

- [Data and licensing](data-and-licensing.md): the dataset, the model pin,
  the unit bundle schema and the publication position.
- [Verification](verification.md): the two verification tiers and how to
  rebuild every artefact.

## Principles

- **One grammar, no measure-named fields.** As on the US side, every
  measure is a point in one space of atomic choices
  (`povcalc.uk.UKPovertyMeasure`). A preset is a set of overrides from the
  defaults, and any preset can be modified one field at a time.
- **PolicyEngine UK computes every tax and benefit.** Unit bundles hold the
  income components that `policyengine-uk` computes for each household and
  benefit unit, run through `policyengine` (policyengine.py) on the
  Microcosm UK dataset that policyengine.py certifies. The engine never
  recomputes behaviour: switching off an income source is a static
  "without this income" counterfactual.
- **No value in code.** Equivalence weights, median shares, published
  medians, absolute lines, inflation indices and budget standards live in
  `povcalc/uk/data/*.json`, each with a source, and reach the browser
  through `web/public/data/uk/reference.json`. Engine code reads them
  through a `ref` dictionary, which tests can replace.
- **Approximations are labelled.** A result whose definition departs from
  the published measure carries `approximation: true` and a notice that
  says why.

This document states no results. Figures appear only in the tables that
`paper/_generate_uk_tables.py` renders from `receipt_uk.json`.

## Periods

`policyengine-uk` period `2024` denotes the financial year ending (FYE) in
2025, that is 2024-25. Bundles exist for periods 2024 (FYE 2025, the
validation year), 2025 (FYE 2026) and 2026 (FYE 2027). The 2025 and 2026
bundles are projections under current policy, uprated with the forecasts
`policyengine-uk` carries. Years before FYE 2025 appear only as published
HBAI series; povcalc does not recompute them.

## The measure grammar

`UKPovertyMeasure` is a frozen dataclass in `povcalc/uk/spec.py`. The
browser spec object uses the same keys. The defaults reproduce DWP's
Households Below Average Income (HBAI) relative low-income measure before
housing costs.

### Identity

| Field | Meaning |
|---|---|
| `name` | Preset key, or `<preset>_custom` after an override. |
| `label` | Display label. |

### Axis 1: unit and universe

| Field | Values | Default | Meaning |
|---|---|---|---|
| `unit` | `household`, `benefit_unit` | `household` | The income-sharing unit. HBAI assumes the household shares income. The benefit unit is experimental: household-level items (council tax, housing costs, household-level in-kind benefits) go to the benefit unit of the household head, under the allocation rule recorded in `methods.json`. |
| `universe` | `all`, `children`, `working_age`, `pensioners` | `all` | Reporting group for the headline. Every group is always returned. |
| `geography` | `uk`, a nation (`england`, `scotland`, `wales`, `northern_ireland`), or one of the 12 ITL1 `Region` names | `uk` | Restricts the universe. The median stays UK-wide unless `median_geography` says otherwise. |

### Axis 2a: market and private income

All are on in HBAI.

| Field | Bundle columns | Covers |
|---|---|---|
| `include_employment_income` | `emp` | Employment income. |
| `include_self_employment_income` | `semp`, minus `tloss` | Self-employment income net of trading losses. |
| `include_investment_income` | `inv` | Savings interest (including tax-free savings), dividends (including ISA dividends), property income after finance costs, sublet income and miscellaneous income. |
| `include_private_pension_income` | `ppen` | Private pension income. |
| `include_private_transfers` | `ptrans` | Maintenance received (including spousal maintenance) and private transfers. |

### Axis 2b: state support

All are on in HBAI.

| Field | Bundle column | Covers |
|---|---|---|
| `include_state_pension` | `sp` | State Pension. |
| `include_universal_credit` | `uc` | Universal Credit. |
| `include_legacy_means_tested` | `legacy` | Housing Benefit, Child Tax Credit, Working Tax Credit, Income Support, income-based Jobseeker's Allowance and income-related Employment and Support Allowance. |
| `include_pension_credit` | `pc` | Pension Credit. |
| `include_child_benefit` | `cb` | Child Benefit. |
| `include_scottish_child_payment` | `scp` | Scottish Child Payment. |
| `include_disability_benefits` | `disab` | Extra-costs disability benefits: PIP, DLA, Attendance Allowance, Adult Disability Payment and Child Disability Payment. |
| `include_carer_benefits` | `carer` | Carer's Allowance, Carer Support Payment and the Scottish carer supplement. |
| `include_contributory_benefits` | `contrib` | Contributory JSA and ESA, Incapacity Benefit, Bereavement Support Payment, Widowed Parent's Allowance, Maternity Allowance, and statutory sick, maternity and paternity pay. |
| `include_other_benefits` | `othben` | Winter Fuel Payment and Pension Age Winter Heating Payment, cost of living payments, Armed Forces Compensation Scheme payments, war widow's pensions, Industrial Injuries Disablement Benefit, Severe Disablement Allowance, Sure Start Maternity Grant, Best Start Grant, and one-off energy support (Warm Home Discount, Winter Heating Payment, Energy Bills Rebate, Household Energy Payment). |
| `include_council_tax_support` | `cts` | Council tax support (`council_tax_benefit`). |
| `include_inkind_benefits` | `inkind` | Free school meals, school milk and fruit, the free TV licence, Healthy Start, Best Start Foods and Tax-Free Childcare. |

### Axis 2c: direct taxes and other HBAI deductions

All are on in HBAI.

| Field | Bundle column | Covers |
|---|---|---|
| `deduct_income_tax` | `it` | Income tax. |
| `deduct_national_insurance` | `ni` | National Insurance contributions. |
| `deduct_council_tax` | `ct` | Council tax, the Scottish high-value council tax and Northern Ireland domestic rates. |
| `deduct_pension_contributions` | `pencon` | Employee and personal pension contributions. |
| `deduct_student_loan_repayments` | `slr` | Student loan repayments. |
| `deduct_maintenance_paid` | `maint` | Maintenance paid and child payments to other households. |
| `reset_negative_bhc_to_zero` | | The HBAI rule that sets negative income before housing costs to zero. |

The columns `oth_add` and `oth_sub` hold any HBAI add or subtract that the
component map does not assign to a named column. They are always included,
so a component that `policyengine-uk` adds later stays in the total as a
coarser toggle rather than dropping out.

The component map is data, not code:
`povcalc/uk/data/hbai_component_groups.json` maps every `policyengine-uk` HBAI add and subtract to a bundle column, and
each column to its flag and sign. The builder imports the add and subtract
lists from `policyengine-uk` rather than copying them.

### Axis 2d: costs

| Field | Values | Default | Meaning |
|---|---|---|---|
| `housing_costs` | `none` (before housing costs, BHC), `hbai` (after housing costs, AHC), `hbai_plus_mortgage_capital` | `none` | AHC deducts the five housing costs HBAI deducts: rent, water and sewerage charges, mortgage interest, structural insurance and service charges (bundle columns `rent`, `water`, `mortint`, `strins`, `svc`). The third value also deducts mortgage capital repayments (`mortcap`), as the Social Metrics Commission (SMC) approach does. |
| `deduct_childcare` | bool | False | Deducts childcare costs (`childcare`). State childcare support already counts as income where HBAI counts it. |
| `deduct_energy_costs` | bool | False | Deducts domestic energy spending (`energy`), for the low-income leg of LILEE. |
| `add_liquid_assets` | bool | False | Adds liquid savings (`liquid`), as the SMC approach does. |

### Axis 3: threshold

| Field | Values | Default | Meaning |
|---|---|---|---|
| `threshold_structure` | `median_share`, `budget_standard`, `expenditure_share` | `median_share` | A share of a median, a family-type budget, or an expenditure-share limit. |
| `median_share` | any number in (0, 2] | the headline share in `methods.json` | Share of the median that sets the line. |
| `anchor` | `contemporary`, `fye2025`, `fye2011`, `bundle_year` | `contemporary` | `contemporary` is relative low income. `fye2025` is HBAI's current absolute measure. `fye2011` is the legacy HBAI absolute measure and the anchor the Child Poverty Act 2010 and the Child Poverty (Scotland) Act 2017 use. `bundle_year` holds the model's own median from another bundle year fixed in real terms. |
| `anchor_year` | a bundle year | None | Required when `anchor` is `bundle_year`, and allowed only then. |
| `median_source` | `model`, `published` | `model` | `model` recomputes the median on the bundle. `published` uses the HBAI median, and requires an HBAI-comparable income definition (see validation rules). |
| `median_geography` | `uk`, `same_as_geography` | `uk` | Whether the median covers the UK or only the chosen geography. |
| `median_smoothing_years` | 1, 3 | 1 | 3 averages the medians of the bundle years up to three years back that exist, each in the current year's prices. Applies only to a contemporary model median. |
| `inflation_index` | `hbai_deflator`, `cpi`, `cpih`, `rpi`, `hci`, `awe` | `hbai_deflator` | Index that carries an anchored line across years. `hbai_deflator` takes HBAI's BHC or AHC deflator according to `housing_costs`. The others are CPI, CPIH, RPI, the Household Costs Index and average weekly earnings, as financial-year averages. `hci` has no data yet: the app does not list it, and the engine refuses it. Values after the last outturn year are flagged as projections. |
| `equivalence_scale` | `modified_oecd`, `modified_oecd_bhc`, `modified_oecd_ahc`, `oecd_original`, `square_root`, `per_capita`, `none`, `smc` | `modified_oecd` | `modified_oecd` takes the BHC or AHC companion scale according to `housing_costs`; the `_bhc` and `_ahc` variants force one. The modified OECD weights come from `policyengine-uk` parameters through the generated `pe_uk_parameters.json`; the others come from `equivalence_scales.json`. |
| `budget_standard` | `mis`, `destitution` | `mis` | Budget table used when `threshold_structure` is `budget_standard`. |
| `budget_share` | positive number | 1.0 | Share of the budget that sets the line (1.0 is the full budget). |
| `expenditure_share_limit` | number in (0, 1] | the energy burden share in `methods.json` | Limit used when `threshold_structure` is `expenditure_share`. |
| `threshold_multiplier` | finite, nonnegative | 1.0 | Scales every line. |

### Axis 4: data provenance

| Field | Values | Default | Meaning |
|---|---|---|---|
| `benefit_source` | `policyengine`, `reported` | `policyengine` | `reported` replaces the modelled amounts of the benefits the FRS records (`mod_*`) with the reported amounts (`rep_*`), one benefit group at a time and only for groups the spec includes. Valid only in the bundle's base year. |

### Validation rules

`UKPovertyMeasure` raises `ValueError` when:

- `threshold_multiplier` is not finite and nonnegative (the US wording);
- a string field takes a value outside its list;
- `anchor` is `bundle_year` and `anchor_year` is not a bundle year, or
  `anchor_year` is set under another anchor;
- `median_smoothing_years` is 3 under an anchored or published median;
- `median_source` is `published` and the income definition is not
  HBAI-comparable: an axis 2 flag or cost flag differs from HBAI, `unit` is
  not `household`, `equivalence_scale` is not modified OECD (or forces the
  wrong companion), `housing_costs` is `hbai_plus_mortgage_capital`, or
  `median_geography` is not `uk`. A published median does not describe an
  income it was not computed on.

`benefit_source="reported"` is refused at evaluation for years other than
the bundle's base year. The browser applies the same rules as notices
rather than exceptions, as the US browser does.

`from_preset(preset, **overrides)` mirrors the US method: an override
renames the spec `<preset>_custom`.

## Resources

For the chosen unit, in whole pounds per year:

```
bhc_pre = Σ(included income and support columns)
          − tloss·[include_self_employment_income]
          − Σ(active deduction columns)
          + resid_bhc
bhc     = max(0, bhc_pre) if reset_negative_bhc_to_zero else bhc_pre
res     = bhc
          − (rent + water + mortint + strins + svc)·[housing_costs != "none"]
          − mortcap·[housing_costs == "hbai_plus_mortgage_capital"]
          − childcare·[deduct_childcare]
          − energy·[deduct_energy_costs]
          + liquid·[add_liquid_assets]
```

The sums include `oth_add` and `oth_sub`. `resid_bhc` is the integer
residual that makes the rounded columns add up exactly to the model's
rounded income before the zero reset. It is a rounding term of a few
pounds and always stays in, so that switching one component off changes
income by that component alone. AHC income is derived from
BHC income after the zero reset, so it can be negative, as in HBAI.

## Equivalisation, median and line

- **Equivalisation.** The factor comes from the chosen scale and the unit's
  HBAI adults (`n_adult`), children under 14 (`n_ch_u14`) and children aged
  14 or over (`n_ch_14p`). The reference household, with factor 1, is a
  couple with no children. Equivalised resources are `res / factor`.
- **Median.** One algorithm in both engines: over units inside
  `median_geography`, weighted by people (`w_all`), drop zero-weight units,
  sort by equivalised resources, and take the smallest value whose
  cumulative weight reaches half the total (inverse CDF, no
  interpolation). This is the convention `policyengine-uk` uses through
  microdf's `MicroSeries.median`; `methods.json` records it as
  `median_convention` with its source. The comparison runs on integer
  scaled weights so Python and JavaScript agree exactly.
- **Line for the reference household** (annual £, then times
  `threshold_multiplier`):
  - `contemporary` with a model median: `median_share × median`.
  - `contemporary` with the published median: `median_share ×
    published median for the year`, only for years with a published
    median.
  - `fye2025` and `fye2011`: `median_share × published anchor median ×
    index[year] / index[anchor]`. At the headline share with the HBAI
    deflator, the line is read from the `policyengine-uk` absolute poverty
    parameters, so the engine and the model agree exactly.
  - `bundle_year`: `median_share × model median[anchor_year] ×
    index[year] / index[anchor_year]`.
  - `budget_standard`: the family-type budget (`mis_type`) from the MIS or
    destitution table, weekly amounts times the weeks per year in
    `methods.json`, times `budget_share`, compared with unequivalised
    resources.
  - `expenditure_share`: a unit is poor when energy spending exceeds
    `expenditure_share_limit` times its income on the chosen housing basis.
    A unit whose income is zero or negative counts as poor, as in DESNZ's
    after-housing-costs energy burden measure.
- **Poor** means equivalised resources strictly below the line, as in HBAI
  and `policyengine-uk`. Incomes reset to zero count as poor while the line
  is positive.

## Results

`evaluate_uk_measure` (Python) and `evaluateUkBundle` (JavaScript) return
the same keys: `reference_year`, `fiscal_year_label`, `n_units`,
`approximation`, `notices`, `median_week` and `line_week` (£ per week for
the reference household, as HBAI reports), `all_pct`, `child_pct`,
`working_age_pct`, `pensioner_pct`, `poor_thousands`,
`child_poor_thousands`, `universe_thousands`, `deep_50_pct` and
`near_200_pct` (rates below half and below twice the line), `fgt1_pct` and
`fgt2_pct` (poverty gap and squared gap), `by_country`, `by_region`,
`by_tenure`, `by_family_type`, `by_work_status`, `disabled_household_pct`,
`in_work_pct`, `covered_share` (budget-standard measures), and optionally
`unit_results`. The browser adds `elapsed_ms`.

Person types follow HBAI: children, working-age adults and pensioners. The
disability breakdown uses `is_disabled_for_benefits`, which is not the FRS
Equality Act flag HBAI uses, so it is labelled "household with a member
who is disabled for benefit purposes".

## Fixed and floating lines

Removing an income source moves the median, so every counterfactual states
which line it uses (`line_mode`):

- **Fixed** (the default for marginal element effects and the tax-benefit
  waterfall): the line stays at the baseline measure's line and only
  resources change. This mirrors the US marginal effects.
- **Floating** (the default for definitional bridges): the line is
  recomputed under each definition, so a bridge ends exactly at its target
  measure.

## Presets

Feasibility: **C** computed from PolicyEngine UK and Microcosm UK; **A**
computed and labelled an approximation; **R** reference-only (the
published series is shown, not computed). Shares, budget shares and limits
come from `methods.json`; the preset keys name them but the code holds no
value.

### HBAI low income

| Preset | Overrides from the defaults | Feas. | What povcalc computes |
|---|---|---|---|
| `hbai_relative_bhc` | none | C | Relative low income before housing costs: below the headline share of the contemporary median. |
| `hbai_relative_ahc` | `housing_costs="hbai"` | C | The same after housing costs, with the AHC companion scale. The UK app opens on this preset. |
| `hbai_absolute_bhc` | `anchor="fye2025"` | C | HBAI's current absolute low-income measure, anchored at FYE 2025. Reproduces `policyengine-uk`'s `in_poverty_bhc`. |
| `hbai_absolute_ahc` | `anchor="fye2025"`, `housing_costs="hbai"` | C | As above after housing costs; reproduces `in_poverty_ahc`. |
| `hbai_absolute_fye2011_bhc` | `anchor="fye2011"` | C | The legacy absolute measure, anchored at FYE 2011. Reproduces `in_absolute_poverty_fye2011_bhc`. |
| `hbai_absolute_fye2011_ahc` | `anchor="fye2011"`, `housing_costs="hbai"` | C | As above after housing costs; reproduces `in_absolute_poverty_fye2011_ahc`. |
| `hbai_relative_bhc_40` | `median_share` from `deep_median_share_40` | C | A lower line before housing costs. Very low incomes are poorly measured, so results carry a data-quality caveat. |
| `hbai_relative_ahc_40` | as above, `housing_costs="hbai"` | C | The same after housing costs. |
| `hbai_relative_bhc_50` | `median_share` from `deep_median_share_50` | C | Deep low income before housing costs. |
| `hbai_relative_ahc_50` | as above, `housing_costs="hbai"` | C | The same after housing costs. |
| `hbai_relative_bhc_70` | `median_share` from `broad_median_share_70` | C | A higher line before housing costs. |
| `hbai_relative_ahc_70` | as above, `housing_costs="hbai"` | C | The same after housing costs. |

### Statutory child poverty measures

| Preset | Overrides | Feas. | What povcalc computes |
|---|---|---|---|
| `cpa2010_relative` | `universe="children"` | C | Child Poverty Act 2010 relative measure: children below the headline line. |
| `cpa2010_absolute` | `universe="children"`, `anchor="fye2011"` | C | Child Poverty Act 2010 absolute measure, FYE 2011 anchor. |
| `cpa2010_combined_low_income` | `universe="children"`, `median_share` from `broad_median_share_70` | A | Only the low-income leg of the combined low income and material deprivation measure. The published combined rate is shown beside it. |
| `scotland2017_relative` | `universe="children"`, `geography="scotland"`, `housing_costs="hbai"` | C | Child Poverty (Scotland) Act 2017 relative measure for children in Scotland, with a UK-wide median. |
| `scotland2017_absolute` | as above, `anchor="fye2011"` | C | The Scottish absolute measure, FYE 2011 anchor. |
| `scotland2017_combined_low_income` | as relative, `median_share` from `broad_median_share_70` | A | Only the low-income leg of the Scottish combined measure. |

The statutory definitions, the housing-cost basis of each Act's measures,
the targets and their status (including the repeal of the 2010 Act's
targets and the Act's renaming) are recorded with legislation.gov.uk and
Scottish Government sources in `statutory_targets.json`. Where that file
does not yet hold a sourced record, the docs and the app mark the
statutory detail as pending verification rather than stating it. Persistent
poverty, the fourth measure in both Acts, is reference-only. Scottish
samples are small; the Scottish Government publishes most breakdowns as
3-year averages, while povcalc shows single-year model values.

### Alternative measures

| Preset | Overrides | Feas. | What povcalc computes |
|---|---|---|---|
| `smc_style` | `housing_costs="hbai_plus_mortgage_capital"`, `deduct_childcare=True`, `include_disability_benefits=False`, `add_liquid_assets=True`, `equivalence_scale="smc"`, `median_share` from `smc_median_share`, `median_smoothing_years` from `smc_smoothing_years` | A | A measure in the style of the Social Metrics Commission's: total resources available after childcare and housing costs, including mortgage capital, plus liquid assets, excluding extra-costs disability benefits as a proxy for inescapable disability costs. |
| `mis_below` | `threshold_structure="budget_standard"`, `budget_standard="mis"`, `housing_costs="hbai"`, `deduct_childcare=True`, `equivalence_scale="none"` | A | Households below the Minimum Income Standard for their family type, after housing and childcare costs. Reports `covered_share`, the share of people in household types the MIS budgets cover. |
| `mis_below_75` | as above, `budget_share` from `mis_below_75_budget_share` | A | Households well below the MIS. |
| `destitution_income` | `threshold_structure="budget_standard"`, `budget_standard="destitution"`, `housing_costs="hbai"`, `equivalence_scale="none"` | A | The income criterion of destitution only. |
| `energy_burden_10pct` | `threshold_structure="expenditure_share"` | A | Households whose energy spending exceeds the expenditure-share limit in `methods.json`. |
| `lilee_low_income_leg` | `housing_costs="hbai_plus_mortgage_capital"`, `include_disability_benefits=False`, `deduct_energy_costs=True` | A | The low-income leg of Low Income Low Energy Efficiency (LILEE): income after housing and energy costs below a line set before energy costs are taken off. |
| `pre_tax_benefit` | every axis 2b flag off, every axis 2c deduction off; evaluated at the `hbai_relative_bhc` line | C | Market-income poverty at a fixed line; the start of the tax-benefit waterfall. |

## Where povcalc departs from the published measures

Each item below marks the result `approximation: true`, shows a label in
the app, and sits beside the published figure where one exists.

- **SMC-style measure.** The SMC uses a sharing unit; povcalc uses the
  household. Inescapable disability costs are proxied by extra-costs
  disability benefit receipt. Liquid assets come from Microcosm UK's
  imputed savings, not survey-reported assets. The SMC threshold share,
  smoothing and equivalence scale come from `methods.json` and
  `equivalence_scales.json`, each with its SMC source. The SMC's estimates
  are its own, not official statistics. DWP's Below Average Resources
  statistics are the nearest official series, and are official statistics
  in development.
- **Minimum Income Standard.** MIS budgets cover specific household
  compositions. povcalc assigns each household a `mis_type` from its
  composition and restricts the universe to the types the budgets cover;
  `covered_share` reports the coverage. The family-type labels follow the
  bundle's `codes.mis_type`; `mis_budgets.json` records any mapping from
  the published types. CRSP's published below-MIS rates and its
  conventions are not yet pinned (`pending` in `mis_budgets.json`), so the
  app shows no published rate beside these measures.
- **Destitution.** JRF's definition also counts going without essentials,
  measured in a survey of service users that no household survey
  reproduces. povcalc computes only the income criterion, for every
  household, from JRF's published rule for the first adult, each later
  adult and each child.
- **Energy burden and LILEE.** Fuel poverty definitions based on an
  expenditure share use the energy a home requires, from a housing
  condition survey. povcalc uses imputed actual spending
  (`domestic_energy_consumption`). The LILEE low-income leg follows DESNZ's
  income definition: mortgage capital is deducted as well as the HBAI
  housing costs, and disability benefits are left out. DESNZ sets the line
  at a share of median income after housing costs plus the home's own
  equivalised fuel cost, so povcalc fixes the line before energy costs and
  then compares income after energy costs with it. LILEE also needs a home's energy
  efficiency rating, which the data do not hold, so the full LILEE rate is
  reference-only.
- **Combined low income and material deprivation.** The data hold no
  material deprivation items, so only the low-income leg is computed.
- **Benefit unit.** HBAI uses the household; the benefit-unit option
  allocates household-level items under a documented rule and is labelled
  experimental.
- **Modelled benefits.** PolicyEngine UK computes entitlement with take-up
  assumptions; HBAI takes most benefits from administrative records linked
  to the survey, for FYE 2022 onwards. `benefit_source="reported"` substitutes FRS-reported
  amounts for the benefits the FRS records, in the base year only.

## Reference-only measures

The app shows these published series with sources and computes none of
them: material deprivation (children, working-age adults and pensioners),
persistent low income (DWP Income Dynamics), the LILEE headline rate, and
food insecurity. The model and the dataset hold no deprivation items, no
panel dimension and no energy efficiency rating.

## Decompositions

`povcalc.uk` mirrors the US decompositions:

- `compute_bhc_to_ahc_bridge`: a floating-line waterfall from relative BHC
  to relative AHC in three steps (deduct housing costs, switch to the AHC
  companion scale, recompute the median on the AHC distribution), exact at
  both ends.
- `compute_shapley_hbai_to_smc`: exact Shapley values over six factors
  (childcare deduction, disability-cost exclusion, liquid assets, mortgage
  capital, threshold share and smoothing, equivalence scale), 64
  coalitions, summing to the difference between `smc_style` and
  `hbai_relative_ahc`.
- `compute_tax_benefit_waterfall`: a fixed-line sequence from market income
  to HBAI net income, exact at both ends.
- `compute_uk_marginal_element_effects`: the change in rate and in people
  when one income element alone is removed, under fixed and floating lines.
- `compute_uk_trend_divergence`: the change in relative against absolute
  rates between bundle years, split into income growth and line movement.

## Out of scope

Eurostat's at-risk-of-poverty rate (a different income concept),
consumption poverty, local-area estimates (a natural next step from the
dense Microcosm UK release), historical recomputation before FYE 2025, and
any breakdown by ethnicity, which the model does not hold.
