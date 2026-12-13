import React from "react";
import { HorizontalBarChart } from "../../components/Charts.jsx";
import { SourceLink } from "./UkHeadline.jsx";
import { fmtPct, fmtPounds, isFiniteNumber } from "./ukData.jsx";

export const INFLATION_ANCHORS = [
  ["fye2011", "FYE 2011 anchor (statutory, legacy HBAI)"],
  ["fye2025", "FYE 2025 anchor (current HBAI)"],
];

/**
 * The absolute line under each uprating index and anchor: the line for a
 * couple with no children in £ per week, and the rates it gives.
 */
export function UkInflation({
  rows,
  anchor,
  onAnchor,
  basis,
  onBasis,
  fyLabel,
  origin,
  relative,
  defaultIndex,
  indexSources = {},
}) {
  const usable = rows.filter((r) => isFiniteNumber(r.all_pct));
  return (
    <div className="uk-inflation">
      <div className="action-bar">
        <div className="segment" role="tablist" aria-label="Anchor">
          {INFLATION_ANCHORS.map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={anchor === id}
              className={anchor === id ? "active" : ""}
              onClick={() => onAnchor(id)}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="segment" role="tablist" aria-label="Housing cost basis">
          {[
            ["bhc", "BHC"],
            ["ahc", "AHC"],
          ].map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={basis === id}
              className={basis === id ? "active" : ""}
              onClick={() => onBasis(id)}
            >
              {label}
            </button>
          ))}
        </div>
      </div>
      <h2 className="uk-h2">
        {fyLabel}: absolute low income {basis.toUpperCase()} under each
        uprating index
      </h2>
      <p className="chart-sub">
        The anchor year's line is carried to {fyLabel} by each index. HBAI
        uses its own deflator (BHC or AHC variant); the others show how much
        the choice of index moves the absolute line and the rate. Years after
        the last outturn use the OBR forecast and are marked as projections.
      </p>
      {usable.length ? (
        <>
          <HorizontalBarChart
            highlightKey={defaultIndex}
            items={usable.map((r) => ({
              key: r.index,
              label: r.label,
              value: r.all_pct,
              category: r.index === defaultIndex ? "aggregate" : "index",
            }))}
          />
          <div className="table-scroll">
            <table className="clean-table">
              <caption className="uk-visually-hidden">
                Absolute line and rates by uprating index
              </caption>
              <thead>
                <tr>
                  <th scope="col">Index</th>
                  <th scope="col">Line (£ per week)</th>
                  <th scope="col">Uprating factor</th>
                  <th scope="col">All people</th>
                  <th scope="col">Children</th>
                  <th scope="col">Pensioners</th>
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.index}>
                    <th scope="row" title={r.title || undefined}>
                      {r.label}
                      {r.index === defaultIndex && (
                        <>
                          {" "}
                          <span className="uk-badge">Official HBAI index</span>
                        </>
                      )}
                      {r.projection && (
                        <>
                          {" "}
                          <span className="uk-badge uk-badge-proj">Projection</span>
                        </>
                      )}
                    </th>
                    <td>{fmtPounds(r.line_week)}</td>
                    <td>{isFiniteNumber(r.factor) ? r.factor.toFixed(4) : "–"}</td>
                    <td>{fmtPct(r.all_pct)}</td>
                    <td>{fmtPct(r.child_pct)}</td>
                    <td>{fmtPct(r.pensioner_pct)}</td>
                  </tr>
                ))}
                {relative && (
                  <tr className="uk-row-ref">
                    <th scope="row">Relative line (contemporary median)</th>
                    <td>{fmtPounds(relative.line_week)}</td>
                    <td>–</td>
                    <td>{fmtPct(relative.all_pct)}</td>
                    <td>{fmtPct(relative.child_pct)}</td>
                    <td>{fmtPct(relative.pensioner_pct)}</td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </>
      ) : (
        <div className="hero-row" role="status">
          The index sweep needs this year's microdata bundle or a published
          sweep in the summary; neither is available yet.
        </div>
      )}
      <ul className="uk-source-list">
        {rows
          .filter((r) => indexSources[r.index])
          .map((r) => (
            <li key={r.index}>
              <strong>{r.label}</strong>
              {r.title && r.title !== r.label ? ` (${r.title})` : ""}:{" "}
              <SourceLink source={indexSources[r.index]} prefix="" />
            </li>
          ))}
      </ul>
      {origin && <p className="pov-pumf-note">{origin}</p>}
    </div>
  );
}
