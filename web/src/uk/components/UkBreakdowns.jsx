import React from "react";
import { HorizontalBarChart, TrendChart } from "../../components/Charts.jsx";
import { SourceLink } from "./UkHeadline.jsx";
import {
  UK_BREAKDOWNS,
  UK_GROUPS,
  breakdownRows,
  fmtPct,
  fmtPeople,
  isFiniteNumber,
} from "./ukData.jsx";

/** Rows for one breakdown of a result. */
export function rowsFor(result, breakdownId, codes, headGroup = "all") {
  if (!result) return [];
  if (breakdownId === "group") {
    // poor_thousands and universe_thousands count the headline group.
    return UK_GROUPS.map((g) => ({
      key: g.id,
      label: g.label,
      pct: isFiniteNumber(result[g.key]) ? result[g.key] : null,
      poor_thousands:
        g.id === headGroup
          ? result.poor_thousands
          : g.id === "child"
            ? result.child_poor_thousands
            : null,
      universe_thousands: g.id === headGroup ? result.universe_thousands : null,
      suppressed: false,
    })).filter((r) => r.pct !== null);
  }
  const dim = UK_BREAKDOWNS.find((b) => b.id === breakdownId);
  if (!dim) return [];
  return breakdownRows(result[dim.key], codes?.[dim.codes] || null);
}

/**
 * Breakdown of the current result by person group, nation, ITL1 region,
 * tenure, family type or work status, as bars and an accessible table.
 */
export function UkBreakdowns({
  result,
  breakdown,
  onBreakdown,
  codes,
  geographyNote,
  headGroup = "all",
}) {
  const rows = rowsFor(result, breakdown, codes, headGroup);
  const shown = rows.filter((r) => !r.suppressed && r.pct !== null);
  const suppressed = rows.filter((r) => r.suppressed);
  const dim = UK_BREAKDOWNS.find((b) => b.id === breakdown);
  // Count columns only where most rows have counts (the person-group view
  // knows the people in a group only for the headline group).
  const most = (key) =>
    rows.filter((r) => isFiniteNumber(r[key])).length * 2 > rows.length;
  const showPoor = most("poor_thousands");
  const showUniverse = most("universe_thousands");
  return (
    <section className="chart-block uk-breakdowns" aria-labelledby="uk-bd-title">
      <div className="uk-section-head">
        <h3 id="uk-bd-title" className="uk-h3">
          Who is below the line
        </h3>
        <div className="segment" role="tablist" aria-label="Breakdown">
          {UK_BREAKDOWNS.map((b) => (
            <button
              key={b.id}
              type="button"
              role="tab"
              aria-selected={breakdown === b.id}
              className={breakdown === b.id ? "active" : ""}
              onClick={() => onBreakdown(b.id)}
            >
              {b.label}
            </button>
          ))}
        </div>
      </div>
      {shown.length ? (
        <>
          <HorizontalBarChart
            items={shown.map((r) => ({
              key: r.key,
              label: r.label,
              value: r.pct,
              category: r.key === "all" ? "aggregate" : "group",
            }))}
            highlightKey="all"
          />
          <div className="table-scroll">
            <table className="clean-table">
              <caption className="uk-visually-hidden">
                Poverty rate by {dim?.label.toLowerCase() || "group"}
              </caption>
              <thead>
                <tr>
                  <th scope="col">{dim?.label || "Group"}</th>
                  <th scope="col">Rate</th>
                  {showPoor && <th scope="col">People below the line</th>}
                  {showUniverse && <th scope="col">People in group</th>}
                </tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.key}>
                    <th scope="row">{r.label}</th>
                    <td>
                      {r.suppressed ? (
                        "Withheld (disclosure control)"
                      ) : (
                        <>
                          {fmtPct(r.pct)}
                          {r.approximate && (
                            <span className="uk-hint-inline" title="Thin survey support: treat as approximate">
                              {" "}(approximate)
                            </span>
                          )}
                        </>
                      )}
                    </td>
                    {showPoor && <td>{fmtPeople(r.poor_thousands)}</td>}
                    {showUniverse && <td>{fmtPeople(r.universe_thousands)}</td>}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      ) : (
        <p className="uk-muted">
          This breakdown is not in the result for the selected measure.
        </p>
      )}
      {suppressed.length > 0 && (
        <p className="pov-pumf-note">
          {suppressed.length} cell{suppressed.length === 1 ? " is" : "s are"}{" "}
          withheld under disclosure control because too few survey
          households sit behind them.
        </p>
      )}
      {(breakdown === "region" || breakdown === "country") && (
        <p className="pov-pumf-note">
          Single-year model values. HBAI and the Scottish Government publish
          regional and national rates as three-year averages, so published
          comparators for these cells are not like-for-like.
          {geographyNote ? ` ${geographyNote}` : ""}
        </p>
      )}
    </section>
  );
}

/**
 * The selected measure across bundle years, with the published HBAI series
 * (when the reference data has one for this preset) drawn behind it.
 */
export function UkTrend({
  years,
  modelValues,
  published,
  publishedLabel,
  selectedYear,
  onSelectYear,
  groupLabel,
  failedYears = [],
}) {
  const modelYears = years.filter((y, i) => isFiniteNumber(modelValues[i]));
  const pubYears = published
    ? Object.keys(published.values).map(Number)
    : [];
  const allYears = [...new Set([...years, ...pubYears])].sort((a, b) => a - b);
  const series = [];
  if (published) {
    series.push({
      name: publishedLabel || "Published HBAI",
      color: "#94a3b8",
      dashed: true,
      values: allYears.map((y) =>
        isFiniteNumber(published.values[y]) ? published.values[y] : null,
      ),
    });
  }
  series.push({
    name: `Selected measure (${groupLabel})`,
    color: "#2c7a7b",
    values: allYears.map((y) => {
      const i = years.indexOf(y);
      return i >= 0 && isFiniteNumber(modelValues[i]) ? modelValues[i] : null;
    }),
  });
  return (
    <section className="chart-block" aria-labelledby="uk-trend-title">
      <div className="uk-section-head">
        <h3 id="uk-trend-title" className="uk-h3">
          Over time
        </h3>
        <span className="chart-sub">
          Model years{" "}
          {modelYears.length
            ? modelYears.map((y) => `FYE ${y + 1}`).join(", ")
            : "loading"}
          ; years after the latest published HBAI year are projections under
          current policy. The axis shows the policyengine-uk year, the
          calendar year in which the financial year starts.
        </span>
      </div>
      <TrendChart
        years={allYears}
        series={series}
        selectedYear={selectedYear}
        onSelectYear={onSelectYear}
      />
      <p className="pov-pumf-note">
        {published ? (
          <>
            The dashed line is the published series, shown for context; years
            before the model's base year are not recomputed.{" "}
            <SourceLink source={published.source} />
          </>
        ) : (
          "No published series for this measure is in the reference data, so only model years are drawn."
        )}
        {failedYears.length > 0 &&
          ` Years whose bundle did not download: ${failedYears.join(", ")}.`}
      </p>
    </section>
  );
}
