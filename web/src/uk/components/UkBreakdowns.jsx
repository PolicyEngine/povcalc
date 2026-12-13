import React from "react";
import { TrendChart } from "../../components/Charts.jsx";
import {
  BarList,
  Callout,
  ChartCard,
  EmptyState,
  IconBullets,
  InfoChip,
  Legend,
  Note,
  StatusChip,
  SubTabs,
  TableWrap,
  breakdownIcon,
  codeIcon,
  groupIcon,
} from "../ui/index.js";
import {
  UK_BREAKDOWNS,
  UK_GROUPS,
  breakdownRows,
  fmtPct,
  fmtPeople,
  fmtPp,
  isFiniteNumber,
} from "./ukData.jsx";

// Series colours: design tokens, shared by the chart and its legend.
const PUBLISHED_COLOR = "var(--color-gray-400)";
const MODEL_COLOR = "var(--uk-accent-strong)";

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

/** "Highest rate: X (a). Lowest: Y (b)." or null. */
function breakdownTakeaway(rows) {
  const list = rows.filter((r) => r.key !== "all" && isFiniteNumber(r.pct));
  if (list.length < 2) return null;
  let hi = list[0];
  let lo = list[0];
  for (const r of list) {
    if (r.pct > hi.pct) hi = r;
    if (r.pct < lo.pct) lo = r;
  }
  if (hi === lo) return null;
  return `Highest rate: ${hi.label} (${fmtPct(hi.pct)}). Lowest: ${lo.label} (${fmtPct(lo.pct)}).`;
}

function rowIcon(breakdown, key) {
  if (breakdown === "group") return groupIcon(key);
  const icon = codeIcon(key);
  return icon === "fallback" ? breakdownIcon(breakdown) : icon;
}

/**
 * Breakdown of the current result by person group, nation, ITL1 region,
 * tenure, family type or work status, as bars with the full table in a
 * disclosure.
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
  const geo = breakdown === "region" || breakdown === "country";

  const barRows = rows.map((r) => ({
    key: r.key,
    label: r.label,
    icon: rowIcon(breakdown, r.key),
    value: r.suppressed ? null : r.pct,
    valueText: r.suppressed
      ? ""
      : r.approximate
        ? `≈ ${fmtPct(r.pct)}`
        : fmtPct(r.pct),
    muted: Boolean(r.suppressed),
    chips: r.suppressed ? (
      <StatusChip status="withheld" />
    ) : r.approximate ? (
      <InfoChip icon="approximation" tip="Thin survey support: treat as approximate.">
        Approximate
      </InfoChip>
    ) : null,
  }));

  const table = shown.length ? (
    <TableWrap>
      <table className="clean-table uk-table">
        <caption className="uk-visually-hidden">
          Poverty rate by {dim?.label.toLowerCase() || "group"}
        </caption>
        <thead>
          <tr>
            <th scope="col">{dim?.label || "Group"}</th>
            <th scope="col" className="uk-num">Rate</th>
            {showPoor && <th scope="col" className="uk-num">People below the line</th>}
            {showUniverse && <th scope="col" className="uk-num">People in group</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key}>
              <th scope="row">{r.label}</th>
              <td className="uk-num">
                {r.suppressed ? (
                  "Withheld (disclosure control)"
                ) : (
                  <>
                    {fmtPct(r.pct)}
                    {r.approximate && (
                      <span className="uk-hint-inline"> (approximate)</span>
                    )}
                  </>
                )}
              </td>
              {showPoor && <td className="uk-num">{fmtPeople(r.poor_thousands)}</td>}
              {showUniverse && <td className="uk-num">{fmtPeople(r.universe_thousands)}</td>}
            </tr>
          ))}
        </tbody>
      </table>
    </TableWrap>
  ) : null;

  return (
    <ChartCard
      id="uk-bd-title"
      icon="allPeople"
      title="Who is below the line"
      className="uk-breakdowns uk-bd"
      actions={
        <SubTabs
          ariaLabel="Breakdown"
          size="sm"
          value={breakdown}
          onChange={onBreakdown}
          options={UK_BREAKDOWNS.map((b) => ({
            id: b.id,
            label: b.label,
            icon: breakdownIcon(b.id),
          }))}
        />
      }
      takeaway={shown.length ? breakdownTakeaway(shown) : null}
      table={table}
      notes={
        suppressed.length > 0 && (
          <Note icon="withheld">
            {suppressed.length} cell{suppressed.length === 1 ? " is" : "s are"}{" "}
            withheld under disclosure control because too few survey
            households sit behind them.
          </Note>
        )
      }
      about={
        geo ? (
          <IconBullets
            items={[
              {
                key: "single",
                icon: "year",
                text: "Single-year model values.",
              },
              {
                key: "avg",
                icon: "notComparable",
                text: "HBAI and the Scottish Government publish regional and national rates as three-year averages, so published comparators for these cells are not like-for-like.",
              },
              geographyNote && { key: "geo", icon: "geography", text: geographyNote },
            ]}
          />
        ) : null
      }
    >
      {shown.length ? (
        <BarList
          ariaLabel={`Rate by ${dim?.label.toLowerCase() || "group"}`}
          rows={barRows}
          highlightKey="all"
        />
      ) : (
        <EmptyState
          icon="empty"
          role={null}
          title="This breakdown is not in the result for the selected measure."
        />
      )}
    </ChartCard>
  );
}

/** "The model rate is x in FYE b, +y pp against FYE a." or null. */
function trendTakeaway(years, modelValues) {
  const pts = years
    .map((y, i) => [y, modelValues[i]])
    .filter(([, v]) => isFiniteNumber(v));
  if (pts.length < 2) return null;
  const [fy, first] = pts[0];
  const [ly, last] = pts[pts.length - 1];
  return `The model rate is ${fmtPct(last)} in FYE ${ly + 1}, ${fmtPp(last - first)} against FYE ${fy + 1}.`;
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
  const pubName = publishedLabel || "Published HBAI";
  const modelName = `Selected measure (${groupLabel})`;
  if (published) {
    series.push({
      name: pubName,
      color: PUBLISHED_COLOR,
      dashed: true,
      values: allYears.map((y) =>
        isFiniteNumber(published.values[y]) ? published.values[y] : null,
      ),
    });
  }
  series.push({
    name: modelName,
    color: MODEL_COLOR,
    values: allYears.map((y) => {
      const i = years.indexOf(y);
      return i >= 0 && isFiniteNumber(modelValues[i]) ? modelValues[i] : null;
    }),
  });
  return (
    <ChartCard
      id="uk-trend-title"
      icon="chartLine"
      title="Over time"
      className="uk-trend"
      subtitle={
        modelYears.length
          ? `Model years ${modelYears.map((y) => `FYE ${y + 1}`).join(", ")}`
          : "Model years loading"
      }
      takeaway={trendTakeaway(years, modelValues)}
      legend={
        <Legend
          items={[
            published && { label: pubName, color: PUBLISHED_COLOR, shape: "dash" },
            { label: modelName, color: MODEL_COLOR, shape: "line" },
          ]}
        />
      }
      source={published?.source}
      about={
        <IconBullets
          items={[
            {
              key: "proj",
              icon: "projection",
              text: "Years after the latest published HBAI year are projections under current policy.",
            },
            {
              key: "axis",
              icon: "year",
              text: "The axis shows the policyengine-uk year: the calendar year in which the financial year starts.",
            },
            published && {
              key: "dash",
              icon: "published",
              text: "The dashed line is the published series, shown for context; years before the model's base year are not recomputed.",
            },
          ]}
        />
      }
      notes={
        !published || failedYears.length > 0 ? (
          <>
            {!published && (
              <Note icon="projection">
                No published series for this measure is in the reference
                data, so only model years are drawn.
              </Note>
            )}
            {failedYears.length > 0 && (
              <Callout tone="danger" icon="warning">
                Years whose bundle did not download: {failedYears.join(", ")}.
              </Callout>
            )}
          </>
        ) : null
      }
    >
      <TrendChart
        years={allYears}
        series={series}
        selectedYear={selectedYear}
        onSelectYear={onSelectYear}
      />
    </ChartCard>
  );
}
