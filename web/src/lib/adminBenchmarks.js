// Data handling for the Explorer's administrative benchmark table (Table 7).
// Every administrative figure and the note under the heading come from
// data/admin_benchmarks_2024.json, which scripts/build_admin_benchmarks.py
// builds from pinned sources; this file holds no benchmark numbers.

// Table 7 rows, in the order of TABLE_ROWS in scripts/build_admin_benchmarks.py,
// with the period each administrative total covers (null: no benchmark).
const REFERENCE_YEAR = 2024;
const FY = `FY${REFERENCE_YEAR}`;
const CY = `CY${REFERENCE_YEAR}`;
// The CPS ASEC asks about the previous year's income, so reference year N
// comes from the survey year N + 1 release.
export const HEADING = `Administrative Benchmark Comparison (Reference Year ${REFERENCE_YEAR}, CPS ASEC Survey Year ${REFERENCE_YEAR + 1}, $ Billions)`;
export const ADMIN_ROWS = [
  ["SNAP", "snap", FY],
  ["SSI", "ssi", CY],
  ["TANF / Cash PA", "tanf", FY],
  ["WIC", "wic", FY],
  ["School meals", "school_lunch", FY],
  ["Housing subsidies (capped)", "housing", null],
  ["EITC", "eitc", FY],
  ["Refundable CTC (ACTC)", "actc", FY],
  ["Social Security", "social_security", CY],
];

const text = (s) => typeof s === "string" && s.trim() !== "";

const isRow = (r, period) =>
  r !== null &&
  typeof r === "object" &&
  Number.isFinite(r.value_billions) &&
  r.value_billions > 0 &&
  r.period === period &&
  text(r.concept) &&
  text(r.publisher) &&
  text(r.table);

// True when the benchmark file is the 2024 file with every row in the expected
// shape and period. No administrative total matches the housing row, so it
// must be null.
export function isValidBenchmarks(b) {
  if (
    !b ||
    typeof b !== "object" ||
    b.reference_year !== REFERENCE_YEAR ||
    !b.rows ||
    typeof b.rows !== "object" ||
    !text(b.explorer_note)
  ) {
    return false;
  }
  return ADMIN_ROWS.every(([, k, period]) =>
    period === null ? b.rows[k] === null : isRow(b.rows[k], period),
  );
}

// Loads the benchmark file. Resolves to {status: "ok", data} or {status: "error"}.
export function loadBenchmarks(url, fetchImpl = fetch) {
  return fetchImpl(url)
    .then((r) => {
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return r.json();
    })
    .then((b) => (isValidBenchmarks(b) ? { status: "ok", data: b } : { status: "error" }))
    .catch(() => ({ status: "error" }));
}

// Formats billions as Table 7 does (Python's f"{x:,.1f}"): rounds the stored
// double to one decimal and breaks exact ties (n.25, n.75) to the even digit,
// so 33.65, stored as 33.6499..., shows $33.6B as in the paper.
export function money(x) {
  if (!Number.isFinite(x)) return "—";
  let s = x.toFixed(1);
  if (Math.abs(x * 4) % 2 === 1 && Number(s.slice(-1)) % 2 === 1) {
    // toFixed rounded an exact tie away from zero onto an odd digit.
    s = (x < 0 ? x + 0.05 : x - 0.05).toFixed(1);
  }
  const [whole, frac] = s.split(".");
  return `$${whole.replace(/\B(?=(\d{3})+$)/g, ",")}.${frac}B`;
}

// The table's rows as display strings.
// summary: summary.json; bench: {status: "loading" | "ok" | "error", data?}.
export function tableRows(summary, bench) {
  const agg = summary.transfer_aggregates_billions[String(REFERENCE_YEAR)];
  const rows = bench.status === "ok" ? bench.data.rows : null;
  return ADMIN_ROWS.map(([label, key]) => {
    const admin = rows ? rows[key] : null;
    let adminText = "n/a";
    if (bench.status === "loading") adminText = "…";
    else if (bench.status === "error") adminText = "unavailable";
    else if (admin) adminText = money(admin.value_billions);
    return {
      key,
      label,
      cps: money(agg.cps_reported[key]),
      pe: money(agg.pe_statutory[key]),
      admin: adminText,
      period: admin ? admin.period : "—",
      title: admin ? `${admin.concept}. ${admin.publisher}, ${admin.table}.` : undefined,
    };
  });
}

export function noteText(bench) {
  if (bench.status === "ok") return bench.data.explorer_note;
  if (bench.status === "error") {
    return "Administrative benchmarks unavailable: the benchmark file did not load. The CPS ASEC Estimates and PolicyEngine US on CPS ASEC columns are unaffected.";
  }
  return "Loading administrative benchmarks…";
}
