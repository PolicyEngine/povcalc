import React from "react";
import { noteText, tableRows } from "../lib/adminBenchmarks.js";

export { loadBenchmarks } from "../lib/adminBenchmarks.js";

// Table 7 in the Explorer. All figures come from ../lib/adminBenchmarks.js,
// which reads summary.json and the generated benchmark file.
const muted = { color: "var(--muted-foreground)" };

// bench: {status: "loading" | "ok" | "error", data?}
export function AdminBenchmarkTable({ summary, bench }) {
  return (
    <div className="section-gap">
      <h2 style={{ margin: "0 0 4px", fontSize: "1.1rem" }}>
        Administrative Benchmark Comparison (CPS ASEC 2024, $ Billions)
      </h2>
      <p className="chart-sub">{noteText(bench)}</p>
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
            {tableRows(summary, bench).map((r) => (
              <tr key={r.key}>
                <td>{r.label}</td>
                <td className="num">{r.cps}</td>
                <td className="num">{r.pe}</td>
                <td className="num" style={muted} title={r.title}>
                  {r.admin}
                </td>
                <td style={muted}>{r.period}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
