# Changelog

What changed in the Poverty Explorer, the `povcalc` package and the working
paper, newest first.

## 30 December 2026, second update

The official poverty rate and the Supplemental Poverty Measure (SPM) rate as
published stay the same.

- **Health-inclusive poverty measure:** It now follows the rules in Census's
  papers more closely. For all people, our rates come within about 0.09
  percentage points of Census's current rates for 2022 to 2024.

  | Year | Before | Now |
  |---|---:|---:|
  | 2018 | 15.42% | 15.67% |
  | 2019 | 14.12% | 14.43% |
  | 2020 | 11.34% | 11.64% |
  | 2021 | 9.53% | 9.69% |
  | 2022 | 14.20% | 14.31% |
  | 2023 | 14.72% | 14.89% |
  | 2024 | 14.66% | 14.88% |
  | 2025 | 14.75% | 14.92% |

  - **Prices:** The benchmark plan comes from the rating area, not a state
    average. We price it at the age in the year before the survey. New York and Vermont
    use their family tiers. The need covers average Medicare spending
    for people whose main coverage is Medicare, and leaves out newborns.
  - **Main coverage:** For people with more than one kind of coverage, these
    rules follow the main one. People whose main coverage is Medicare and who
    also have Medicaid get the Medicaid cap below.
  - **Value of coverage:** Medicaid for part of the year counts for half a
    year. For people who buy coverage, it is the premium tax credit if their
    tax unit's income qualifies and nobody in the household has employer
    coverage or TRICARE. The credit can be zero. Otherwise they get nothing.
  - **Premiums and other costs:** Premiums count up to the value of the
    coverage. Other costs count up to the benchmark plan's limit, or a lower
    one for some people with low incomes. With Medicaid, each counts up to 5%
    of household income at most. With Medicare alone, we count the Part B premium and
    all other costs.
  - **Base years:** They are available for this measure again. The need and the value of
    coverage now move together.
- **TAXSIM taxes:** The Explorer uses a newer version of TAXSIM with several hundred
  corrections. The rate with its taxes changes by 0.02 percentage points at
  most for all people, from 2009 to 2025.
- **Students and survivors:** Supplemental Security Income leaves out some earnings
  of students under 22. PolicyEngine's calculation now also does so for full-time
  high school students who file a tax return. Survivor income that the survey
  doesn't assign to a source counts as a pension in both tax options.

## 30 December 2026

Rates for all people change by at most 0.22 percentage points. The official
poverty rate, the Supplemental Poverty Measure (SPM) rate as published and
the health-inclusive poverty rate stay the same.

- **One threshold for renters and owners.** The Explorer uses the Bureau of
  Labor Statistics' national amount for all three housing groups. This lowers
  the 2019 rate from 12.33% to 12.11% and changes how much of the difference
  between the official measure and the SPM the chart attributes to the
  threshold level and to separate thresholds for renters and owners.
- **Corrected thresholds.** The harmonized SPM uses Census's corrected
  thresholds and resources for 2019 to 2024. It matches the SPM as published
  in 2018 and 2025. The baskets without home internet or without imputed
  in-kind benefits also use the corrected resources. The Explorer rounds
  housing shares to three decimal places. This also changes the 2025 poverty
  gap under the National Academy of Sciences scale from 5.0973% to 5.0972%.
- **SPM without home internet:** The difference printed beside this measure
  changes in four years, in percentage points: -0.43 to -0.42 in 2019, -0.35 to
  -0.36 in 2021, -0.51 to -0.50 in 2022 and -0.65 to -0.64 in 2024.
- **Tax options.** The PolicyEngine tax option counts one-time state rebates
  in the year families receive them, including New York's extra child payment
  in 2024. This affects the SPM with PolicyEngine taxes alone and with
  PolicyEngine taxes and transfers. For income tax, TAXSIM counts strike pay
  and employer disability pay before retirement age as earnings. Both options
  now require survey evidence that an adult dependent who isn't a student
  can't work before counting that person as disabled.
- **Prices.** Five older levels of the fixed-weight FCSUti index now match
  spm-calculator 1.1.0. The Explorer uses none of them in the results it shows.

## 29 December 2026

No published rate changed.

- **Accessibility:** Keyboard and screen reader users can choose a measure,
  hear the headline rate and read the charts as tables. Verification tables
  wrap on phones.

## 26 December 2026

No published rate changed.

- **Base year:** A base year now changes only a custom measure's threshold. It
  had also switched off the housing subsidy adjustment, which lowered the rate
  for all people by up to 0.26 percentage points in the measures the Explorer
  names. Choosing the year shown now gives the same result as leaving the base
  year blank.

## 25 December 2026

No published rate changed.

- **Paper, metropolitan and non-metropolitan poverty:** The paper now says that
  non-metropolitan poverty is well above metropolitan poverty under the official
  measure and that the excess disappears under the Supplemental Poverty Measure
  (SPM). This replaces the statement that the gap reverses. The paper gives
  Census's 2025 rates beside ours.
- **How our rates compare with Census's:** The note on the page now covers official
  and SPM rates for all people, and says that rates for groups can differ by more.
  We have not established what causes the group difference it gives.
- **By metro chart:** The lines now break between 2024 and 2025. Census says the
  metropolitan and non-metropolitan estimates for those two years aren't
  comparable.
- **Depth rates under the headline:** For a measure at 50%, 130%, 200% or any other
  multiple of a threshold, the two labels now give each line as a share of the
  threshold before it is multiplied. For the measure at 200% of the SPM
  threshold, they read "Below 100% of the SPM threshold" and "Below 400% of the
  SPM threshold", in place of "Deep (<50%)" and "Below 200%". For the
  health-inclusive measure (HIPM), they now say that each line takes 50% or 200%
  of the non-health threshold and adds the full health need. The Verification
  tab says the same of its HIPM column.
- **Base years for health-inclusive measures:** The Explorer no longer offers a
  base year for a measure that counts health insurance. A base year moves the
  insurance need with prices but not the insurance benefit. A link to a custom
  measure with both opens without the base year and says so. The Python package
  still accepts both.
- **SPM labels:** The page and the paper no longer call the SPM "official", a word
  Census keeps for the official measure. The page's trend line is now "SPM as
  published", and comparisons with the 2020 to 2024 rates say "SPM as first
  published". Census's corrected rates for all people appear under the chart (2020
  to 2024) and in a new column on the Verification tab (2019 to 2024).
- **Change from 2024 to 2025:** The notes now say that the 2025 rates also use newer
  population estimates.
- **Sampling error:** A sentence under the chart gives Census's margin of error.
- **SPM without home internet:** For 2019 to 2024, the page now compares this
  measure with the SPM on corrected thresholds, which it starts from, rather than
  the SPM as first published. The measure's own rates are the same. The difference
  printed beside them changes, in percentage points:

  | Year | Before | Now |
  |---|---:|---:|
  | 2019 | -0.50 | -0.43 |
  | 2020 | -0.39 | -0.33 |
  | 2021 | -0.44 | -0.35 |
  | 2022 | -0.78 | -0.51 |
  | 2023 | -0.70 | -0.56 |
  | 2024 | -0.60 | -0.65 |

- **Groups:** The page now says who its race groups hold and how they differ from
  Census's, and that "Owners (no mortgage)" includes people who live rent-free.
- **Stimulus payments:** Both control panels and the decompositions now give these
  payments (EIP) as 2020–21 and the refundable child and dependent care credit
  (CDCC) as 2021. Some places read 2021 for both. The decomposition charts show
  long labels in full.
- **Custom measures:** A notice appears when adding a benefit or an expense also
  widens the sharing unit. You can choose an equivalence scale only where it
  changes the thresholds. A measure with only the health insurance need, or only
  the benefit, is no longer labeled health-inclusive, and the warning that medical
  costs count twice appears only when they do.
- **Health-inclusive measure (HIPM):** The page now compares our rates for people 65
  and over with Census's. It also says that each state's premium is an unweighted
  average of premiums that PolicyEngine US derives from KFF's data, and which three
  rating areas the average leaves out.
- **Downloads and code:** The CSV names its measure and links to it. The exported
  code and the README say how to install `povcalc` from GitHub.
