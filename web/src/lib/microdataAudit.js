// How the page's rates compare with Census's: totals for the Verification
// tab's row-by-row audit, read from summary.json, and the note on groups.

// The arithmetic checks the audit table shows, one column each.
export const AUDIT_DIFF_KEYS = [
  "opm_ftotval_vs_raw21_mismatches",
  "opm_poor_mismatches",
  "spm_resources_mismatches",
  "spm_poor_mismatches",
];

// Arithmetic mismatches across `years`, and the reference years in which
// Census's published PERLIS flag differs from the recomputed OPM status
// (not an arithmetic mismatch).
export function auditTotals(audits, years) {
  let arithmetic = 0;
  const perlis = [];
  for (const yr of years) {
    const a = audits[String(yr)];
    for (const k of AUDIT_DIFF_KEYS) arithmetic += a[k];
    const d = a.opm_pumf_perlis_disclosure_diffs || 0;
    if (d) perlis.push({ year: yr, persons: d, of: a.n_opm_universe });
  }
  return { arithmetic, perlis };
}

export function perlisSentence(perlis) {
  if (!perlis.length) return "";
  const parts = perlis.map(
    (p) => `${p.persons.toLocaleString("en-US")} of ${p.of.toLocaleString("en-US")} people in the official poverty universe in reference year ${p.year}`,
  );
  return ` Census's published PERLIS flag differs from the recomputed OPM status for ${parts.join(" and ")}.`;
}

// The 2025 SPM rate outside metropolitan statistical areas in Census's P60-290,
// Table 4.
export const CENSUS_NONMETRO_SPM_2025 = 12.8;

// Group rates can sit further from Census's than the all-person rates do. The
// text before the note gives a reason for all people only, so the note says that
// this difference has none established.
export function groupRateNote(summary) {
  const ours = summary.presets["2025"].spm.nonmetro_pct;
  return "Rates for groups can differ by more: the 2025 SPM rate outside metropolitan areas is " +
    `${ours.toFixed(2)}% here and ${CENSUS_NONMETRO_SPM_2025.toFixed(1)}% in Census's report (P60-290, Table 4). ` +
    "We have not established what causes that difference.";
}
