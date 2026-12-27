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
import { SourceTag, TakeawayLine, pointItems, publisherOf } from "./UkHeadline.jsx";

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

/** "Highest: X a · lowest: Y b" or null. */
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
  return `Highest: ${hi.label} ${fmtPct(hi.pct)} · lowest: ${lo.label} ${fmtPct(lo.pct)}`;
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
  projection = false,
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
      <InfoChip icon="approximation" tip="Thin survey support: approximate">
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
            <th scope="col" className="uk-num">
              Rate <SourceTag kind="pe" compact />
            </th>
            {showPoor && (
              <th scope="col" className="uk-num">
                People below the line <SourceTag kind="pe" compact />
              </th>
            )}
            {showUniverse && (
              <th scope="col" className="uk-num">
                People in group <SourceTag kind="pe" compact />
              </th>
            )}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key}>
              <th scope="row">{r.label}</th>
              <td className="uk-num">
                {r.suppressed ? (
                  "Withheld: disclosure control"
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
      badge={<SourceTag kind="pe" />}
      takeaway={
        shown.length ? (
          <TakeawayLine icon="chartBar" tag={<SourceTag kind="pe" compact />}>
            {breakdownTakeaway(shown)}
          </TakeawayLine>
        ) : null
      }
      table={table}
      notes={
        suppressed.length > 0 || projection ? (
          <IconBullets
            items={[
              suppressed.length > 0 && {
                key: "withheld",
                icon: "withheld",
                text: `${suppressed.length} cell${suppressed.length === 1 ? "" : "s"} withheld: disclosure control`,
              },
              suppressed.length > 0 && {
                key: "thin",
                icon: "households",
                text: "Too few survey households behind them",
              },
              projection && {
                key: "proj",
                icon: "projection",
                text: "Projection year: PolicyEngine estimates, no official figures",
              },
            ]}
          />
        ) : null
      }
      about={
        <IconBullets
          items={[
            {
              key: "pe",
              icon: "engineUk",
              text: "Bars and table: PolicyEngine estimates on the data this page names",
            },
            geo && {
              key: "single",
              icon: "year",
              text: "PolicyEngine: single-year values",
            },
            geo && {
              key: "avg",
              icon: "published",
              text: "Official regional and national rates: three-year averages",
            },
            geo && {
              key: "pubs",
              icon: "source",
              text: "Published by DWP (HBAI) and the Scottish Government",
            },
            geo && {
              key: "cmp",
              icon: "notComparable",
              text: "Official comparators for these cells: not like-for-like",
            },
            ...(geo && geographyNote ? pointItems(geographyNote, "geography", "geo") : []),
          ]}
        />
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
          title="Breakdown not in the result for this measure"
        />
      )}
    </ChartCard>
  );
}

/** "x in FYE b, +y pp vs FYE a" or null. */
function trendTakeaway(years, modelValues) {
  const pts = years
    .map((y, i) => [y, modelValues[i]])
    .filter(([, v]) => isFiniteNumber(v));
  if (pts.length < 2) return null;
  const [fy, first] = pts[0];
  const [ly, last] = pts[pts.length - 1];
  return `${fmtPct(last)} in FYE ${ly + 1}, ${fmtPp(last - first)} vs FYE ${fy + 1}`;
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
  projection = false,
}) {
  const modelYears = years.filter((y, i) => isFiniteNumber(modelValues[i]));
  const pubYears = published
    ? Object.keys(published.values).map(Number)
    : [];
  const allYears = [...new Set([...years, ...pubYears])].sort((a, b) => a - b);
  const series = [];
  // UkApp passes publishedLabel="Published"; the series is always named
  // by its source kind, with the publisher in the legend tooltip.
  const pubPublisher = publisherOf(
    published ? { source: published.source } : null,
    publishedLabel && !/^published/i.test(publishedLabel) ? publishedLabel : "DWP HBAI",
  );
  const pubName = "Official";
  const modelName = `PolicyEngine (${groupLabel})`;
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
          ? `PolicyEngine years: ${modelYears.map((y) => `FYE ${y + 1}`).join(", ")}`
          : "PolicyEngine years loading"
      }
      takeaway={
        <TakeawayLine icon="chartLine" tag={<SourceTag kind="pe" compact />}>
          {trendTakeaway(years, modelValues)}
        </TakeawayLine>
      }
      legend={
        <Legend
          items={[
            published && {
              label: `${pubName} (${pubPublisher})`,
              color: PUBLISHED_COLOR,
              shape: "dash",
            },
            { label: modelName, color: MODEL_COLOR, shape: "line" },
          ]}
        />
      }
      source={published?.source}
      about={
        <IconBullets
          items={[
            {
              key: "pe",
              icon: "engineUk",
              text: "Solid line: PolicyEngine estimates on the data this page names",
            },
            published && {
              key: "dash",
              icon: "published",
              text: `Dashed line: official series (${pubPublisher}), for context`,
            },
            published && {
              key: "base",
              icon: "persistence",
              text: "Years before the PolicyEngine base year: not recomputed",
            },
            {
              key: "proj",
              icon: "projection",
              text: "After the latest official HBAI year: projections under current policy",
            },
            {
              key: "axis",
              icon: "year",
              text: "Axis: financial year ending (FYE), e.g. FYE 2027 = 2026-27",
            },
          ]}
        />
      }
      notes={
        !published || failedYears.length > 0 || projection ? (
          <>
            <IconBullets
              items={[
                !published && {
                  key: "nopub",
                  icon: "notComputed",
                  text: "No official series for this measure in the reference data",
                },
                !published && {
                  key: "only",
                  icon: "engineUk",
                  text: "PolicyEngine years only",
                },
                projection && {
                  key: "proj",
                  icon: "projection",
                  text: "Selected year: projection, no official figure",
                },
              ]}
            />
            {failedYears.length > 0 && (
              <Callout tone="danger" icon="warning">
                Bundles not downloaded: {failedYears.join(", ")}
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
        formatYear={(y) => `FYE ${y + 1}`}
        tickEvery={5}
        pointLabels={false}
        showLegend={false}
      />
    </ChartCard>
  );
}
