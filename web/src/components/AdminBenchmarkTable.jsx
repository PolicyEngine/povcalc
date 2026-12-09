import React from "react";

// Table 7 rows, in the order of TABLE_ROWS in scripts/build_admin_benchmarks.py.
// Every administrative figure and the note under the heading come from
// data/admin_benchmarks_2024.json, which that script builds from pinned
// sources; this file holds no benchmark numbers of its own.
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

const isRow = (r) =>
  r !== null &&
  typeof r === "object" &&
  Number.isFinite(r.value_billions) &&
  typeof r.period === "string";

// True when the benchmark file has every row in the expected shape. Only the
// housing row may be null (no administrative total matches it).
export function isValidBenchmarks(b) {
  if (!b || typeof b !== "object" || !b.rows || typeof b.explorer_note !== "string") {
    return false;
  }
  return ADMIN_ROWS.every(([, k]) =>
    k === "housing" ? b.rows[k] === null || isRow(b.rows[k]) : isRow(b.rows[k]),
  );
}

// Loads the benchmark file. Resolves to {status: "ok", data} or {status: "error"}.
export function loadBenchmarks(url) {
  return fetch(url)
    .then((r) => {
      if (!r.ok) throw new Error(`HTTP ${r.status}`);
      return r.json();
    })
    .then((b) => (isValidBenchmarks(b) ? { status: "ok", data: b } : { status: "error" }))
    .catch(() => ({ status: "error" }));
}

const muted = { color: "var(--muted-foreground)" };
const money = (x) => `$${x.toFixed(1)}B`;

// bench: {status: "loading" | "ok" | "error", data?}
export function AdminBenchmarkTable({ summary, bench }) {
  const cps24 = summary.transfer_aggregates_billions["2024"].cps_reported;
  const pe24 = summary.transfer_aggregates_billions["2024"].pe_statutory;
  const rows = bench.status === "ok" ? bench.data.rows : null;
  const adminCell = (k) => {
    if (bench.status === "loading") return "…";
    if (bench.status === "error") return "unavailable";
    return rows[k] ? money(rows[k].value_billions) : "n/a";
  };
  return (
    <div className="section-gap">
      <h2 style={{ margin: "0 0 4px", fontSize: "1.1rem" }}>
        Administrative Benchmark Comparison (CPS ASEC 2024, $ Billions)
      </h2>
      <p className="chart-sub">
        {bench.status === "ok"
          ? bench.data.explorer_note
          : bench.status === "error"
            ? "Administrative benchmarks unavailable: the benchmark file did not load. The CPS ASEC and PolicyEngine US columns are unaffected."
            : "Loading administrative benchmarks…"}
      </p>
      <div className="table-scroll">
        <table className="clean-table">
          <thead>
            <tr>
              <th>Program</th>
              <th className="num">CPS ASEC Estimates</th>
              <th className="num">PE US Simulated (CPS)</th>
              <th className="num">Administrative Benchmark</th>
              <th>Period</th>
            </tr>
          </thead>
          <tbody>
            {ADMIN_ROWS.map(([lbl, k]) => {
              const admin = rows ? rows[k] : null;
              return (
                <tr key={k}>
                  <td>{lbl}</td>
                  <td className="num">{money(cps24[k] ?? 0)}</td>
                  <td className="num">{money(pe24[k] ?? 0)}</td>
                  <td
                    className="num"
                    style={muted}
                    title={admin ? `${admin.concept}. ${admin.publisher}, ${admin.table}.` : undefined}
                  >
                    {adminCell(k)}
                  </td>
                  <td style={muted}>{admin ? admin.period : "—"}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
    </div>
  );
}
