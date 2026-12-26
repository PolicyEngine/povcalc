# Changelog

What changed in the Poverty Explorer, the `povcalc` package and the working
paper, newest first.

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
