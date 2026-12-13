import React from "react";
import { SourceLink } from "./UkHeadline.jsx";
import { fmtPct, fmtPounds, fmtPp } from "./ukData.jsx";
import {
  THRESHOLD_ROLE_LABELS,
  benchmarkCounts,
  thresholdText,
} from "../lib/ukBenchmarks.js";

export { benchmarkRows } from "../lib/ukBenchmarks.js";

function gapText(r) {
  if (!r.comparable) return null;
  if (r.median) {
    return r.gap === null
      ? "–"
      : `${r.gap >= 0 ? "+" : "−"}${fmtPct(Math.abs(r.gap) * 100)}`;
  }
  return fmtPp(r.gap);
}

/** The review thresholds in force, as one sentence. */
export function ThresholdNote({ limits, counts }) {
  const parts = Object.entries(THRESHOLD_ROLE_LABELS)
    .filter(([role]) => limits?.[role] !== undefined)
    .map(([role, label]) => `${thresholdText(role, limits[role])} for ${label}`);
  return (
    <p className="chart-sub uk-threshold-note">
      {parts.length ? (
        <>
          A cell is flagged for review when its gap exceeds{" "}
          {parts.join("; ")}. These thresholds are povcalc method choices
          recorded in methods.json, not published statistics.
        </>
      ) : (
        <>No review thresholds are recorded, so no cell is flagged.</>
      )}{" "}
      {counts && (
        <strong>
          {counts.flagged} of {counts.compared} compared cells flagged
          {counts.flagged
            ? `, ${counts.unexplained} without a written explanation`
            : ""}
          {counts.context ? `; ${counts.context} shown as context only` : ""}.
        </strong>
      )}
    </p>
  );
}

/** Model versus published rates, with the gap and any review flag. */
export function UkBenchmarkTable({
  rows,
  synthetic,
  limits,
  flaggedOnly = false,
  onFlaggedOnly,
}) {
  if (!rows?.length) {
    return (
      <p className="uk-muted">
        No published comparators are in the reference data yet.
      </p>
    );
  }
  const counts = benchmarkCounts(rows);
  const shown = flaggedOnly ? rows.filter((r) => r.flagged) : rows;
  return (
    <>
      {synthetic && (
        <p className="uk-synthetic-note" role="note">
          The model column is computed on synthetic demonstration data, so
          these gaps say nothing about Microcosm UK or PolicyEngine UK. The
          published column is the real published statistic.
        </p>
      )}
      <ThresholdNote limits={limits} counts={counts} />
      {counts.flagged > 0 && onFlaggedOnly && (
        <label className="uk-check">
          <input
            type="checkbox"
            checked={flaggedOnly}
            onChange={(e) => onFlaggedOnly?.(e.target.checked)}
          />{" "}
          Show flagged cells only
        </label>
      )}
      <div className="table-scroll">
        <table className="clean-table uk-bench">
          <caption className="uk-visually-hidden">
            Model versus published poverty rates
          </caption>
          <thead>
            <tr>
              <th scope="col">Measure</th>
              <th scope="col">Group</th>
              <th scope="col">Period</th>
              <th scope="col">Model</th>
              <th scope="col">Published</th>
              <th scope="col">Gap</th>
              <th scope="col">Review at</th>
              <th scope="col">Source</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((r, i) => (
              <tr
                key={`${r.key}-${i}`}
                className={
                  r.flagged ? "uk-flagged" : r.comparable ? "" : "uk-context-row"
                }
              >
                <th scope="row">
                  {r.measure}{" "}
                  {r.flagged && (
                    <span className="uk-badge uk-badge-flag">Review</span>
                  )}
                  {!r.comparable && (
                    <span className="uk-badge">Context only</span>
                  )}
                  {r.differentlyDefined && (
                    <span className="uk-badge">Differently defined</span>
                  )}
                  {r.comparatorLabel && (
                    <div className="uk-hint">{r.comparatorLabel}</div>
                  )}
                  {r.note && <div className="uk-hint">{r.note}</div>}
                  {r.flagged && (
                    <div className="uk-hint">
                      {r.explanation || "No written explanation recorded yet."}
                    </div>
                  )}
                </th>
                <td>{r.group}</td>
                <td>{r.period}</td>
                <td>{r.median ? fmtPounds(r.model) : fmtPct(r.model)}</td>
                <td>{r.median ? fmtPounds(r.published) : fmtPct(r.published)}</td>
                <td>
                  {r.comparable ? (
                    gapText(r)
                  ) : (
                    <span className="uk-muted">{r.contextLabel}</span>
                  )}
                </td>
                <td>
                  {r.comparable
                    ? thresholdText(r.thresholdRole, r.reviewThreshold)
                    : "–"}
                </td>
                <td>
                  <SourceLink source={r.source} prefix="" />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}
