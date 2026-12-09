// Data handling for the Explorer's administrative benchmark table (Table 7).
// Every administrative figure and the note under the heading come from
// data/admin_benchmarks_2024.json, which scripts/build_admin_benchmarks.py
// builds from pinned sources; this file holds no benchmark numbers.

// Table 7 rows, in the order of TABLE_ROWS in scripts/build_admin_benchmarks.py.
export const ADMIN_ROWS = [
  ["SNAP", "snap"],
  ["SSI", "ssi"],
  ["TANF / Cash PA", "tanf"],
  ["WIC", "wic"],
  ["School meals", "school_lunch"],
  ["Housing subsidies (capped)", "housing"],
  ["EITC", "eitc"],
  ["Refundable CTC (ACTC)", "actc"],
  ["Social Security", "social_security"],
];

const REFERENCE_YEAR = 2024;
const PERIODS = new Set([`FY${REFERENCE_YEAR}`, `CY${REFERENCE_YEAR}`]);
const text = (s) => typeof s === "string" && s.trim() !== "";

const isRow = (r) =>
  r !== null &&
  typeof r === "object" &&
  Number.isFinite(r.value_billions) &&
  r.value_billions > 0 &&
  PERIODS.has(r.period) &&
  text(r.concept) &&
  text(r.publisher) &&
  text(r.table);

// True when the benchmark file is the 2024 file with every row in the expected
// shape. No administrative total matches the housing row, so it must be null.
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
  return ADMIN_ROWS.every(([, k]) => (k === "housing" ? b.rows[k] === null : isRow(b.rows[k])));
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

const MONEY = new Intl.NumberFormat("en-US", { minimumFractionDigits: 1, maximumFractionDigits: 1 });
export const money = (x) => (Number.isFinite(x) ? `$${MONEY.format(x)}B` : "—");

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
    return "Administrative benchmarks unavailable: the benchmark file did not load. The CPS ASEC and PolicyEngine US columns are unaffected.";
  }
  return "Loading administrative benchmarks…";
}
