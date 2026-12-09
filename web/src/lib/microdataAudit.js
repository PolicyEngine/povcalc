// Totals for the Verification tab's row-by-row audit, read from summary.json.

// The arithmetic checks the audit table shows, one column each.
export const AUDIT_DIFF_KEYS = [
  "opm_ftotval_vs_raw21_mismatches",
  "opm_poor_mismatches",
  "spm_resources_mismatches",
  "spm_poor_mismatches",
];

// Arithmetic mismatches across `years`, and the reference years in which
// Census's published PERLIS flag differs from the recomputed OPM status
// because of public-use disclosure rounding (not an arithmetic mismatch).
export function auditTotals(audits, years) {
  let arithmetic = 0;
  const perlis = [];
  for (const yr of years) {
    const a = audits[String(yr)];
    for (const k of AUDIT_DIFF_KEYS) arithmetic += a[k];
    const d = a.opm_pumf_perlis_disclosure_diffs || 0;
    if (d) perlis.push({ year: yr, persons: d, of: a.n_persons });
  }
  return { arithmetic, perlis };
}

export function perlisSentence(perlis) {
  if (!perlis.length) return "";
  const parts = perlis.map(
    (p) => `${p.persons.toLocaleString("en-US")} of ${p.of.toLocaleString("en-US")} persons in reference year ${p.year}`,
  );
  return ` Public-use INT_VAL disclosure rounding makes Census's published PERLIS flag differ from the recomputed OPM status for ${parts.join(" and ")}.`;
}
