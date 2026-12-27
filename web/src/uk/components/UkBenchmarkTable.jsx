import React from "react";
import { UK_GROUPS, fmtPct, fmtPounds, fmtPp, isFiniteNumber } from "./ukData.jsx";
import {
  THRESHOLD_ROLE_LABELS,
  benchmarkCounts,
  thresholdText,
} from "../lib/ukBenchmarks.js";
import {
  Callout,
  Chip,
  DeltaChip,
  DetailLayout,
  DetailPanel,
  Disclosure,
  EmptyState,
  FilterPills,
  GapBar,
  Icon,
  IconBullets,
  InfoChip,
  MetaList,
  Note,
  SourceChip,
  SourceTag,
  StatusChip,
  TableWrap,
  codeIcon,
  dimensionIcon,
  groupIcon,
  shortSource,
} from "../ui/index.js";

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

const valueText = (r, v) => (r.median ? fmtPounds(v) : fmtPct(v));

// The shared source tag, re-exported for the tabs that import it here.
export { SourceTag };

/** The two source tags, each with what it means: one line each. */
export function SourceLegend({ publisher, approx = false }) {
  return (
    <ul className="uk-source-legend" aria-label="Sources">
      <li>
        <SourceTag kind={approx ? "pe-approx" : "pe"} />
        <span>Estimated by PolicyEngine on the data this page names</span>
      </li>
      <li>
        <SourceTag kind="official" publisher={publisher} />
        <span>Published official statistic{publisher ? `, ${publisher}` : ""}</span>
      </li>
    </ul>
  );
}

/** The review thresholds in force and the flag counts, one bullet each. */
export function ThresholdNote({ limits, counts }) {
  const parts = Object.entries(THRESHOLD_ROLE_LABELS)
    .filter(([role]) => limits?.[role] !== undefined)
    .map(([role, label]) => ({
      key: `lim-${role}`,
      icon: "threshold",
      text: `Flagged when the gap exceeds ${thresholdText(role, limits[role])} for ${label}`,
    }));
  const items = parts.length
    ? [
        ...parts,
        {
          key: "choice",
          icon: "methods",
          text: "Thresholds: povcalc method choices in methods.json, not official statistics",
        },
      ]
    : [{ key: "none", icon: "threshold", text: "No review thresholds recorded, so no cell is flagged" }];
  if (counts) {
    items.push({
      key: "flagged",
      icon: "flag",
      text: `${counts.flagged} of ${counts.compared} compared cells flagged`,
    });
    if (counts.flagged) {
      items.push({
        key: "unexpl",
        icon: "unexplained",
        text: `${counts.unexplained} without a written explanation`,
      });
    }
    if (counts.context) {
      items.push({
        key: "ctx",
        icon: "contextOnly",
        text: `${counts.context} shown as context only`,
      });
    }
  }
  return <IconBullets items={items} className="uk-threshold-note" />;
}

// Dimensions of the tier-2 table, in display order. A row's dimension is
// derived from fields it already has (rowDimension below).
const DIMENSIONS = Object.freeze([
  { id: "headline", label: "Headline" },
  { id: "thresholds", label: "Thresholds" },
  { id: "children", label: "Children" },
  { id: "tenure", label: "Tenure" },
  { id: "region", label: "Regions" },
  { id: "family", label: "Family type" },
  { id: "median", label: "Medians" },
]);

const CHILD_LABEL = UK_GROUPS.find((g) => g.id === "child")?.label;
const ALL_LABEL = UK_GROUPS.find((g) => g.id === "all")?.label;
const HEADLINE_PRESET = "hbai_relative_bhc";

function rowDimension(r, presetMeta) {
  if (r.median) return "median";
  if (r.breakdown === "tenure") return "tenure";
  if (r.breakdown === "region" || r.breakdown === "country") return "region";
  if (r.breakdown === "family_type") return "family";
  if (r.breakdown) return "headline";
  if (r.group === CHILD_LABEL) return "children";
  if (r.group === ALL_LABEL && r.preset) {
    if (presetMeta) {
      const meta = presetMeta(r.preset);
      const head = presetMeta(HEADLINE_PRESET);
      if (meta?.family === "relative" && meta.share != null && meta.share !== head?.share) {
        return "thresholds";
      }
    } else if (/_\d+$/.test(r.preset)) {
      return "thresholds";
    }
  }
  return "headline";
}

const BREAKDOWN_ICONS = {
  region: "region",
  country: "nation",
  tenure: "tenure",
  family_type: "familyType",
  work_status: "inWork",
};

function groupIconFor(r) {
  if (r.median) return "medians";
  if (r.breakdown) {
    const category = String(r.group).split(":").pop().trim().replace(/\s+/g, "_");
    const icon = codeIcon(category);
    return icon !== "fallback" ? icon : BREAKDOWN_ICONS[r.breakdown] || "geography";
  }
  const g = UK_GROUPS.find((x) => x.label === r.group);
  return g ? groupIcon(g.id) : "allPeople";
}

const AVERAGE_SUFFIX = /\s*\(three-year average\)$/;

/** A row's group: the category alone under its dimension, with the
 * averaging period as a hint. */
function GroupName({ r }) {
  const text = r.breakdown ? String(r.group).replace(/^[^:]*:\s*/, "") : String(r.group);
  const averaged = AVERAGE_SUFFIX.test(text);
  return (
    <span>
      {text.replace(AVERAGE_SUFFIX, "")}
      {averaged && <span className="uk-hint">three-year average</span>}
    </span>
  );
}

/** The one status chip of a row. */
function RowStatus({ r, full = false }) {
  if (!r.comparable) {
    // In the table the reason is printed under the measure (a popover in
    // the last row would be cut off by the scrolling wrapper).
    return full ? (
      <StatusChip status="context">{r.contextLabel}</StatusChip>
    ) : (
      <StatusChip status="context" />
    );
  }
  if (r.flagged) {
    return r.explanation ? (
      <StatusChip status="explained" tip={r.explanation}>
        {full ? undefined : "Explained"}
      </StatusChip>
    ) : (
      <StatusChip status="unexplained" title="Flagged, no written explanation recorded yet">
        {full ? undefined : "No explanation"}
      </StatusChip>
    );
  }
  if (isFiniteNumber(r.gap)) return <StatusChip status="pass" />;
  return <StatusChip status="pending" />;
}

/** The single value shared by every row, or null. */
function shared(values) {
  const list = values.filter((v) => v != null && v !== "");
  if (!list.length) return null;
  return list.every((v) => v === list[0]) ? list[0] : null;
}

function maxGap(rows) {
  const vals = rows
    .flatMap((r) => [r.gap, r.reviewThreshold])
    .filter(isFiniteNumber)
    .map(Math.abs);
  return vals.length ? Math.max(...vals) : null;
}

function labelFor(r, presetMeta) {
  const short = r.preset && presetMeta ? presetMeta(r.preset)?.short : null;
  return short || r.measure;
}

function BenchGroup({
  dim,
  rows,
  presetMeta,
  period,
  roleLimits,
  selectedBenchmark,
  onSelectBenchmark,
}) {
  // Each distinct source is stated once, in the group header; a row's own
  // source title is on its measure label when the group cites several.
  const sources = [];
  const seen = new Set();
  for (const r of rows) {
    // Sources that shorten to the same label are stated once.
    const k = r.source ? shortSource(r.source) : "";
    if (r.source && !seen.has(k)) {
      seen.add(k);
      sources.push(r.source);
    }
  }
  // Medians are judged on a share gap; every other dimension in pp. Each
  // group is its own table, so each scales its own bars.
  const top = maxGap(rows);
  const publisherText = sources.map((s) => shortSource(s)).join(", ") || undefined;
  const headId = `uk-bench-${dim.id}`;
  return (
    <section className="uk-bench-group" aria-labelledby={headId}>
      <header className="uk-bench-group-head">
        <Icon icon={dimensionIcon(dim.id)} size="md" className="uk-bench-group-icon" />
        <h3 id={headId} className="uk-bench-group-title">
          {dim.label}
        </h3>
        <span className="uk-bench-group-count uk-num">
          {rows.length} {rows.length === 1 ? "cell" : "cells"}
        </span>
        {sources.length > 0 && (
          <span className="uk-bench-group-source">
            {sources.map((s) => (
              <SourceChip key={shortSource(s)} source={s} />
            ))}
          </span>
        )}
      </header>
      <TableWrap>
        <table className="clean-table uk-table uk-bench">
          <caption className="uk-visually-hidden">
            PolicyEngine versus official: {dim.label.toLowerCase()}
          </caption>
          <thead>
            <tr>
              <th scope="col">Status</th>
              <th scope="col">Measure</th>
              <th scope="col">Group</th>
              <th scope="col" className="uk-num">
                <SourceTag kind="pe" />
              </th>
              <th scope="col" className="uk-num">
                <SourceTag kind="official" publisher={publisherText} />
              </th>
              <th scope="col" className="uk-num">PolicyEngine minus official</th>
            </tr>
          </thead>
          <tbody>
            {rows.map((r, i) => {
              const selected = selectedBenchmark === r.key;
              const ownLimit =
                r.comparable &&
                isFiniteNumber(r.reviewThreshold) &&
                r.reviewThreshold !== roleLimits[r.thresholdRole];
              const notes = [r.comparatorLabel, r.note].filter(Boolean);
              const gt = gapText(r);
              const fullName =
                sources.length > 1 || (r.source?.title && r.source.title !== sources[0]?.title)
                  ? `${r.measure}. Source: ${r.source?.title || ""}`
                  : r.measure;
              return (
                <tr
                  key={`${r.key}-${i}`}
                  className={[
                    r.flagged ? "uk-flagged" : r.comparable ? "" : "uk-context-row",
                    selected ? "uk-row-selected" : "",
                  ]
                    .filter(Boolean)
                    .join(" ") || undefined}
                >
                  <td className="uk-bench-status">
                    <RowStatus r={r} />
                  </td>
                  <th scope="row" className="uk-bench-measure">
                    {onSelectBenchmark ? (
                      <button
                        type="button"
                        className="uk-row-btn uk-bench-select"
                        aria-pressed={selected}
                        title={fullName}
                        onClick={() => onSelectBenchmark(selected ? null : r.key)}
                      >
                        <span>{labelFor(r, presetMeta)}</span>
                        <Icon icon="chevronRight" size="xs" />
                      </button>
                    ) : (
                      <span title={fullName}>{labelFor(r, presetMeta)}</span>
                    )}
                    {!r.comparable && r.contextLabel && (
                      <span className="uk-hint uk-bench-context">{r.contextLabel}</span>
                    )}
                    <span className="uk-bench-chips">
                      {r.approximate && (
                        <StatusChip status="approximation" tip="Few survey households behind this PolicyEngine figure">
                          Thin support
                        </StatusChip>
                      )}
                      {r.differentlyDefined && <StatusChip status="differentlyDefined" />}
                      {notes.length > 0 && (
                        <InfoChip icon="about" tip={notes}>
                          Note
                        </InfoChip>
                      )}
                      {period == null && r.period && <Chip icon="year">{r.period}</Chip>}
                      {ownLimit && (
                        <Chip icon="threshold">
                          Review at ±{thresholdText(r.thresholdRole, r.reviewThreshold)}
                        </Chip>
                      )}
                    </span>
                  </th>
                  <td className="uk-bench-group-cell">
                    <span className="uk-bench-groupname" title={r.group}>
                      <Icon icon={groupIconFor(r)} size="sm" />
                      <GroupName r={r} />
                    </span>
                  </td>
                  <td className="uk-num">{r.comparable ? valueText(r, r.model) : "–"}</td>
                  <td className="uk-num">{valueText(r, r.published)}</td>
                  <td className="uk-num uk-bench-gap">
                    {r.comparable ? (
                      <span className="uk-bench-gap-inner">
                        <span>{gt}</span>
                        {isFiniteNumber(r.gap) && (
                          <GapBar
                            value={r.gap}
                            limit={r.reviewThreshold}
                            max={top}
                            title={
                              isFiniteNumber(r.reviewThreshold)
                                ? `${gt}, review at ±${thresholdText(r.thresholdRole, r.reviewThreshold)}`
                                : gt
                            }
                          />
                        )}
                      </span>
                    ) : (
                      <span className="uk-muted">–</span>
                    )}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </TableWrap>
    </section>
  );
}

function BenchDetail({ r, presetMeta }) {
  if (!r) return null;
  const gt = gapText(r);
  return (
    <>
      <div className="uk-bench-detail-values">
        <div className="uk-bench-detail-value">
          <span className="uk-bench-detail-label">
            <SourceTag kind="pe" />
          </span>
          <span className="uk-num">{r.comparable ? valueText(r, r.model) : "–"}</span>
        </div>
        <div className="uk-bench-detail-value">
          <span className="uk-bench-detail-label">
            <SourceTag
              kind="official"
              publisher={r.source ? shortSource(r.source) : undefined}
            />
          </span>
          <span className="uk-num">{valueText(r, r.published)}</span>
        </div>
      </div>
      {r.comparable && isFiniteNumber(r.gap) && (
        <DeltaChip value={r.gap} text={gt} label="PolicyEngine minus official" />
      )}
      <MetaList
        items={[
          { icon: "allPeople", label: "Group", value: r.group },
          r.period ? { icon: "year", label: "Period", value: r.period } : null,
          r.comparable
            ? {
                icon: "threshold",
                label: "Review at",
                value: isFiniteNumber(r.reviewThreshold)
                  ? `±${thresholdText(r.thresholdRole, r.reviewThreshold)}`
                  : "Not set",
              }
            : null,
          r.comparatorLabel ? { icon: "published", label: "Official comparator", value: r.comparatorLabel } : null,
          labelFor(r, presetMeta) !== r.measure
            ? { icon: "measure", label: "Full name", value: r.measure }
            : null,
        ]}
      />
      {isFiniteNumber(r.relativeGap) && isFiniteNumber(r.medianEffect) && (
        <Note icon="median">
          {`Gap in the relative rate ${fmtPp(r.relativeGap)}, plus ${fmtPp(r.medianEffect)} from the published line sitting apart from the model's median`}
        </Note>
      )}
      {r.note && <Note icon="about">{r.note}</Note>}
      {r.flagged && (
        <Note icon={r.explanation ? "explained" : "unexplained"}>
          {r.explanation || "No written explanation recorded yet"}
        </Note>
      )}
      {r.source && <SourceChip source={r.source} prefix="Source: " />}
    </>
  );
}

/**
 * Model versus published rates, grouped by dimension, with the gap as a
 * small diverging bar against the review threshold and a status chip per
 * row. Filters only hide rows; every value stays reachable.
 */
export function UkBenchmarkTable({
  rows,
  synthetic,
  limits,
  flaggedOnly = false,
  onFlaggedOnly,
  dimension = "all",
  onDimension,
  presetMeta,
  selectedBenchmark = null,
  onSelectBenchmark,
  projection = false,
}) {
  if (!rows?.length) {
    return (
      <EmptyState
        icon="benchmark"
        title="No official comparators in the reference data yet"
      />
    );
  }
  const counts = benchmarkCounts(rows);
  const dims = rows.map((r) => rowDimension(r, presetMeta));
  const countBy = (id) => dims.filter((d) => d === id).length;
  const activeDims = DIMENSIONS.filter((d) => countBy(d.id) > 0);
  // A dimension with no rows (for example after a year change) reads as All.
  const dim =
    onDimension && dimension !== "all" && countBy(dimension) > 0 ? dimension : "all";
  const visible = rows
    .map((r, i) => ({ r, d: dims[i] }))
    .filter(({ r, d }) => (dim === "all" || d === dim) && (!flaggedOnly || r.flagged));
  const period = shared(rows.map((r) => r.period));
  const roleLimits = {};
  for (const role of Object.keys(THRESHOLD_ROLE_LABELS)) {
    roleLimits[role] = isFiniteNumber(limits?.[role]) ? limits[role] : undefined;
  }
  const thresholdChips = Object.entries(THRESHOLD_ROLE_LABELS)
    .filter(([role]) => isFiniteNumber(limits?.[role]))
    .map(([role, label]) => (
      <Chip key={role} icon="threshold" title={`Review threshold for ${label}`}>
        ±{thresholdText(role, limits[role])} {label}
      </Chip>
    ));
  const flaggedRows = rows.filter((r) => r.flagged);
  const selected = onSelectBenchmark
    ? rows.find((r) => r.key === selectedBenchmark) || null
    : null;

  const groups = (dim === "all" ? activeDims : DIMENSIONS.filter((d) => d.id === dim))
    .map((d) => ({ d, rows: visible.filter((v) => v.d === d.id).map((v) => v.r) }))
    .filter((g) => g.rows.length);

  const tables = groups.length ? (
    <div className="uk-bench-groups">
      {groups.map(({ d, rows: groupRows }) => (
        <BenchGroup
          key={d.id}
          dim={d}
          rows={groupRows}
          presetMeta={presetMeta}
          period={period}
          roleLimits={roleLimits}
          selectedBenchmark={selected ? selected.key : null}
          onSelectBenchmark={onSelectBenchmark}
        />
      ))}
    </div>
  ) : (
    <EmptyState icon="filter" title="No cells match these filters" />
  );

  return (
    <div className="uk-bench-wrap">
      {synthetic && (
        <Callout
          tone="safeguard"
          icon="dataSynthetic"
          role="note"
          className="uk-synthetic-note"
        >
          <IconBullets
            items={[
              { key: "pe", icon: "dataSynthetic", text: "PolicyEngine column: synthetic demonstration data" },
              { key: "gap", icon: "info", text: "Gaps say nothing about Microcosm UK or PolicyEngine UK" },
              { key: "off", icon: "published", text: "Official column: the real published statistic" },
            ]}
          />
        </Callout>
      )}

      <div className="uk-bench-meta">
        {period && <Chip icon="year">Period {period}</Chip>}
        {projection && <StatusChip status="noPublished" />}
        {thresholdChips.length > 0 ? (
          <span className="uk-bench-meta-group">
            <span className="uk-bench-meta-label">
              <Icon icon="flag" size="sm" />
              Review at
            </span>
            {thresholdChips}
          </span>
        ) : (
          <StatusChip status="pending">No review thresholds recorded</StatusChip>
        )}
      </div>

      <SourceLegend />

      <div className="uk-bench-filters">
        {onDimension && activeDims.length > 1 && (
          <FilterPills
            ariaLabel="Dimension"
            value={dim}
            onChange={onDimension}
            options={[
              { id: "all", label: "All", icon: dimensionIcon("all"), count: rows.length },
              ...activeDims.map((d) => ({
                id: d.id,
                label: d.label,
                icon: dimensionIcon(d.id),
                count: countBy(d.id),
              })),
            ]}
          />
        )}
        {counts.flagged > 0 && onFlaggedOnly && (
          <label className="uk-check uk-chip uk-bench-flagged-toggle">
            <input
              type="checkbox"
              checked={flaggedOnly}
              onChange={(e) => onFlaggedOnly?.(e.target.checked)}
            />
            <Icon icon="filter" size="xs" />
            <span>Show flagged cells only</span>
          </label>
        )}
      </div>

      {onSelectBenchmark ? (
        <DetailLayout
          className="uk-bench-layout"
          panel={
            <DetailPanel
              icon="benchmark"
              eyebrow={selected ? selected.group : "Cell detail"}
              title={selected ? labelFor(selected, presetMeta) : "Select a cell"}
              badges={selected ? <RowStatus r={selected} full /> : null}
              empty="Select a measure for its values, threshold and source"
            >
              {selected ? <BenchDetail r={selected} presetMeta={presetMeta} /> : null}
            </DetailPanel>
          }
        >
          {tables}
        </DetailLayout>
      ) : (
        tables
      )}

      {flaggedRows.length > 0 && (
        <Disclosure
          icon="flag"
          title="Show explanations"
          preview={`${flaggedRows.length} flagged, ${counts.unexplained} without an explanation`}
          className="uk-bench-explanations"
        >
          <ul className="uk-bench-expl-list">
            {flaggedRows.map((r, i) => (
              <li key={`${r.key}-${i}`} className="uk-bench-expl">
                <span className="uk-bench-expl-head">
                  <Icon icon={r.explanation ? "explained" : "unexplained"} size="sm" />
                  <strong title={r.measure}>{labelFor(r, presetMeta)}</strong>
                  <span className="uk-muted">{r.group}</span>
                  <span className="uk-num" title="PolicyEngine minus official">{gapText(r)}</span>
                  {!r.explanation && (
                    <StatusChip status="unexplained">No written explanation recorded yet</StatusChip>
                  )}
                </span>
                {r.explanation && (
                  <span className="uk-bench-expl-text">{r.explanation}</span>
                )}
              </li>
            ))}
          </ul>
        </Disclosure>
      )}
    </div>
  );
}
