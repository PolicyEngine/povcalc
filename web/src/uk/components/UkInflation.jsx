import React from "react";
import { fmtPct, fmtPounds, isFiniteNumber } from "./ukData.jsx";
import { SourcedTh, sourceLegendItem } from "./UkDecompose.jsx";
import {
  BarList,
  Card,
  ChartCard,
  Chip,
  DetailLayout,
  DetailPanel,
  Disclosure,
  EmptyState,
  Icon,
  IconBullets,
  Legend,
  Note,
  SourceChip,
  SourceTag,
  StatGrid,
  StatTile,
  StatusChip,
  StoryStep,
  SubTabs,
  TableWrap,
  Takeaway,
  basisIcon,
  groupIcon,
  indexIcon,
  shortSource,
} from "../ui/index.js";

export const INFLATION_ANCHORS = [
  ["fye2011", "FYE 2011 anchor (statutory, legacy HBAI)"],
  ["fye2025", "FYE 2025 anchor (current HBAI)"],
];

/** Key of the reference row (the relative line); never an index key. */
const RELATIVE_KEY = "__relative_line";

const BASIS_OPTIONS = [
  { id: "bhc", label: "BHC", icon: basisIcon("bhc"), title: "Before housing costs" },
  { id: "ahc", label: "AHC", icon: basisIcon("ahc"), title: "After housing costs" },
];

/** "FYE 2011 anchor (statutory, legacy HBAI)" -> "FYE 2011 anchor". */
function shortAnchorLabel(label) {
  const cut = String(label).indexOf(" (");
  return cut > 0 ? String(label).slice(0, cut) : String(label);
}

function rangeTakeaway(usable, fyLabel, anchorLabel) {
  const lines = usable.map((r) => r.line_week).filter(isFiniteNumber);
  const rates = usable.map((r) => r.all_pct).filter(isFiniteNumber);
  if (usable.length < 2 || lines.length < 2 || rates.length < 2 || !fyLabel) return null;
  const anchorPart = anchorLabel ? ` (${anchorLabel})` : "";
  return `${fyLabel} absolute line${anchorPart} across indices: ${fmtPounds(Math.min(...lines))} to ${fmtPounds(Math.max(...lines))} a week; rate ${fmtPct(Math.min(...rates))} to ${fmtPct(Math.max(...rates))}`;
}

/** "Computed at build time on X." -> "Computed at build time on X". */
function fragment(text) {
  return String(text ?? "").trim().replace(/\.$/, "");
}

function originNote(origin) {
  if (!origin) return null;
  return (
    <div className="uk-inf-origin">
      <StatusChip status={/live/i.test(origin) ? "live" : "buildTime"}>{fragment(origin)}</StatusChip>
    </div>
  );
}

/** Tooltip publisher for an index's uprating factor. */
function factorPublisher(source, projection) {
  const name = source ? shortSource(source) : "published price and earnings indices";
  return projection ? `${name}, OBR forecast for later years` : name;
}

const LINE_PUBLISHER = "published anchor-year median uprated by each index";

/** Status chips for one index row. */
function rowChips(r, defaultIndex) {
  const official = r.index === defaultIndex;
  if (!official && !r.projection) return null;
  return (
    <>
      {official && <StatusChip status="official">HBAI's own index</StatusChip>}
      {r.projection && <StatusChip status="projection" />}
    </>
  );
}

function DetailTiles({ row, isRelative, source }) {
  return (
    <>
      <StatGrid columns="2" className="uk-inf-tiles">
        <StatTile
          size="sm"
          icon="poundWeek"
          label="Line a week"
          value={fmtPounds(row.line_week)}
          sub="couple, no children"
          badge={
            <SourceTag
              kind="pe"
              publisher={isRelative ? "share of PolicyEngine's own median" : LINE_PUBLISHER}
              compact
            />
          }
        />
        {!isRelative && (
          <StatTile
            size="sm"
            icon="upratingFactor"
            label="Uprating factor"
            value={isFiniteNumber(row.factor) ? row.factor.toFixed(4) : "–"}
            sub="anchor year to this year"
            badge={
              <SourceTag
                kind="official"
                publisher={factorPublisher(source, row.projection)}
                compact
              />
            }
          />
        )}
        <StatTile
          size="sm"
          icon={groupIcon("all")}
          label="All people"
          value={fmtPct(row.all_pct)}
          badge={<SourceTag kind="pe" compact />}
        />
        <StatTile
          size="sm"
          icon={groupIcon("child")}
          label="Children"
          value={fmtPct(row.child_pct)}
          badge={<SourceTag kind="pe" compact />}
        />
        <StatTile
          size="sm"
          icon={groupIcon("pensioner")}
          label="Pensioners"
          value={fmtPct(row.pensioner_pct)}
          badge={<SourceTag kind="pe" compact />}
        />
      </StatGrid>
      {source && (
        <div className="uk-inf-detail-source">
          <SourceChip source={source} />
        </div>
      )}
    </>
  );
}

/**
 * The absolute line under each uprating index and anchor: the line for a
 * couple with no children in £ per week, and the rates it gives.
 * ``selectedIndex``, ``onSelectIndex`` and ``projection`` are optional.
 */
export function UkInflation({
  rows = [],
  anchor,
  onAnchor,
  basis,
  onBasis,
  fyLabel,
  origin,
  relative,
  defaultIndex,
  indexSources = {},
  selectedIndex = null,
  onSelectIndex,
  projection = false,
}) {
  const list = Array.isArray(rows) ? rows : [];
  const sources = indexSources || {};
  const usable = list.filter((r) => isFiniteNumber(r.all_pct));
  const anyProjection = projection || list.some((r) => r.projection);
  const basisText = basis === "ahc" ? "AHC" : "BHC";
  const select = typeof onSelectIndex === "function" ? onSelectIndex : undefined;

  const relRow =
    relative && (isFiniteNumber(relative.line_week) || isFiniteNumber(relative.all_pct))
      ? {
          key: RELATIVE_KEY,
          label: "Relative line, contemporary median",
          icon: "relative",
          muted: true,
        }
      : null;

  const lineRows = [
    ...usable.map((r) => ({
      key: r.index,
      label: r.label,
      title: r.title || undefined,
      icon: indexIcon(r.index),
      value: r.line_week,
      valueText: fmtPounds(r.line_week),
      chips: rowChips(r, defaultIndex),
    })),
    relRow && { ...relRow, value: relative.line_week, valueText: fmtPounds(relative.line_week) },
  ].filter(Boolean);

  const rateRows = [
    ...usable.map((r) => ({
      key: r.index,
      label: r.label,
      title: r.title || undefined,
      icon: indexIcon(r.index),
      value: r.all_pct,
      valueText: fmtPct(r.all_pct),
      chips: rowChips(r, defaultIndex),
    })),
    relRow && { ...relRow, value: relative.all_pct, valueText: fmtPct(relative.all_pct) },
  ].filter(Boolean);

  // The panel: the selected row, else the official index, else nothing.
  const selKey = selectedIndex ?? defaultIndex;
  const isRelative = selKey === RELATIVE_KEY && Boolean(relRow);
  const selected = isRelative
    ? relative
    : usable.find((r) => r.index === selKey) ||
      usable.find((r) => r.index === defaultIndex) ||
      null;
  const selectedKey = isRelative ? RELATIVE_KEY : selected?.index ?? null;

  const sourceRows = list.filter((r) => sources[r.index]);

  return (
    <div className="uk-inflation">
      <Card accent className="uk-inf-intro" aria-labelledby="uk-inf-title">
        <div className="uk-inf-kicker">
          <span className="uk-inf-kicker-name">
            <Icon icon="tabInflation" size="sm" />
            <span>Inflation and anchors</span>
          </span>
          {fyLabel && <Chip icon="year">{fyLabel}</Chip>}
          <Chip icon={basisIcon(basis)}>{basisText}</Chip>
          {anyProjection && <StatusChip status="projection" />}
          <SourceTag kind="pe" />
        </div>
        <h2 id="uk-inf-title" className="uk-h2 uk-inf-title">
          How the choice of index moves the absolute line
        </h2>
        <div className="uk-inf-controls">
          <div className="uk-inf-control">
            <span className="uk-inf-control-label">
              <Icon icon="anchor" size="sm" />
              <span>Anchor year</span>
            </span>
            <SubTabs
              ariaLabel="Anchor"
              value={anchor}
              onChange={onAnchor}
              options={INFLATION_ANCHORS.map(([id, label]) => ({
                id,
                label: shortAnchorLabel(label),
                title: label,
                icon: "anchor",
              }))}
            />
          </div>
          <div className="uk-inf-control">
            <span className="uk-inf-control-label">
              <Icon icon="ahc" size="sm" />
              <span>Housing costs</span>
            </span>
            <SubTabs
              ariaLabel="Housing cost basis"
              value={basis}
              onChange={onBasis}
              options={BASIS_OPTIONS}
            />
          </div>
        </div>
        <Takeaway chips={<SourceTag kind="pe" />}>{rangeTakeaway(
            usable,
            fyLabel,
            shortAnchorLabel(Object.fromEntries(INFLATION_ANCHORS)[anchor] ?? ""),
          )}</Takeaway>
        <IconBullets
          items={[
            {
              key: "anchor",
              icon: "anchor",
              text: `Anchor year's line carried to ${fyLabel || "this year"} by each index`,
            },
            { key: "official", icon: "official", text: "HBAI: its own deflator, BHC or AHC variant" },
            {
              key: "others",
              icon: "inflation",
              text: "Other indices: how far the index choice moves the line and the rate",
            },
            anyProjection && {
              key: "projection",
              icon: "projection",
              text: "Years after the last outturn: OBR forecast, marked as projections",
            },
          ]}
        />
        <Disclosure compact icon="about" title="About this page">
          <IconBullets
            items={[
              {
                key: "line",
                icon: "engineUk",
                text: "Line: published anchor-year median uprated by the index, calculated by PolicyEngine",
              },
              {
                key: "factor",
                icon: "published",
                text: "Uprating factor: ratio of published index values, official",
              },
              {
                key: "rates",
                icon: "engineUk",
                text: "Rates: PolicyEngine estimates on the data this page names",
              },
              {
                key: "relative",
                icon: "relative",
                text: "Relative line: share of PolicyEngine's own median, for comparison",
              },
              {
                key: "proj",
                icon: "projection",
                text: "Years after the last outturn: OBR forecast, marked as projections",
              },
            ]}
          />
        </Disclosure>
      </Card>

      {usable.length ? (
        <>
          <StoryStep
            n={1}
            kicker="The line"
            icon="threshold"
            id="uk-inf-step-line"
            title={`Absolute line by uprating index, ${basisText}`}
          >
            <ChartCard
              id="uk-inf-line"
              icon="poundWeek"
              title="Line, £ a week, couple with no children"
              badge={<SourceTag kind="pe" publisher={LINE_PUBLISHER} />}
              legend={<Legend items={[sourceLegendItem("pe")]} />}
            >
              <BarList
                ariaLabel="Absolute line by uprating index"
                rows={lineRows}
                highlightKey={defaultIndex}
                onSelect={select}
                selectedKey={select ? selectedKey : undefined}
              />
            </ChartCard>
          </StoryStep>

          <StoryStep
            n={2}
            kicker="The rate"
            icon="inflation"
            id="uk-inf-step-rate"
            title="Poverty rate under each index"
          >
            <DetailLayout
              panel={
                <DetailPanel
                  icon={isRelative ? "relative" : indexIcon(selected?.index)}
                  eyebrow={select ? "Selected index" : "Official index"}
                  title={
                    isRelative ? "Relative line, contemporary median" : selected?.label
                  }
                  badges={!isRelative && selected ? rowChips(selected, defaultIndex) : null}
                  empty="Select an index: its line and rates"
                >
                  {selected ? (
                    <DetailTiles
                      row={selected}
                      isRelative={isRelative}
                      source={!isRelative ? sources[selected.index] : null}
                    />
                  ) : null}
                </DetailPanel>
              }
            >
              <ChartCard
                id="uk-inf-rate"
                icon={groupIcon("all")}
                title="All people below the absolute line"
                badge={<SourceTag kind="pe" />}
                legend={<Legend items={[sourceLegendItem("pe")]} />}
                notes={originNote(origin)}
                table={
                  <TableWrap>
                    <table className="clean-table uk-table">
                      <caption className="uk-visually-hidden">
                        Absolute line and rates by uprating index
                      </caption>
                      <thead>
                        <tr>
                          <th scope="col">Index</th>
                          <SourcedTh publisher={LINE_PUBLISHER}>Line (£ per week)</SourcedTh>
                          <SourcedTh kind="official" publisher="published index values (see Index sources)">
                            Uprating factor
                          </SourcedTh>
                          <SourcedTh>All people</SourcedTh>
                          <SourcedTh>Children</SourcedTh>
                          <SourcedTh>Pensioners</SourcedTh>
                        </tr>
                      </thead>
                      <tbody>
                        {list.map((r) => (
                          <tr key={r.index}>
                            <th scope="row" title={r.title || undefined}>
                              <span className="uk-inf-row-name">
                                <Icon icon={indexIcon(r.index)} size="sm" />
                                <span>{r.label}</span>
                              </span>
                              {rowChips(r, defaultIndex) && (
                                <span className="uk-inf-row-chips">{rowChips(r, defaultIndex)}</span>
                              )}
                            </th>
                            <td className="uk-num">{fmtPounds(r.line_week)}</td>
                            <td className="uk-num">
                              {isFiniteNumber(r.factor) ? r.factor.toFixed(4) : "–"}
                            </td>
                            <td className="uk-num">{fmtPct(r.all_pct)}</td>
                            <td className="uk-num">{fmtPct(r.child_pct)}</td>
                            <td className="uk-num">{fmtPct(r.pensioner_pct)}</td>
                          </tr>
                        ))}
                        {relative && (
                          <tr className="uk-row-ref">
                            <th scope="row">
                              <span className="uk-inf-row-name">
                                <Icon icon="relative" size="sm" />
                                <span>Relative line (contemporary median)</span>
                              </span>
                            </th>
                            <td className="uk-num">{fmtPounds(relative.line_week)}</td>
                            <td className="uk-num">–</td>
                            <td className="uk-num">{fmtPct(relative.all_pct)}</td>
                            <td className="uk-num">{fmtPct(relative.child_pct)}</td>
                            <td className="uk-num">{fmtPct(relative.pensioner_pct)}</td>
                          </tr>
                        )}
                      </tbody>
                    </table>
                  </TableWrap>
                }
              >
                <BarList
                  ariaLabel="Poverty rate by uprating index"
                  rows={rateRows}
                  highlightKey={defaultIndex}
                  onSelect={select}
                  selectedKey={select ? selectedKey : undefined}
                />
              </ChartCard>
            </DetailLayout>
          </StoryStep>
        </>
      ) : (
        <EmptyState icon="inflation" title="No index sweep for this year yet" role="status">
          <IconBullets
            items={[
              { key: "bundle", icon: "dataLocal", text: "Needs this year's microdata bundle" },
              { key: "summary", icon: "buildTime", text: "Or a published sweep in the summary" },
              { key: "none", icon: "empty", text: "Neither available yet" },
            ]}
          />
        </EmptyState>
      )}

      {sourceRows.length > 0 && (
        <Disclosure
          icon="source"
          title="Index sources"
          preview={`${sourceRows.length} ${sourceRows.length === 1 ? "index" : "indices"}`}
          className="uk-inf-sources"
        >
          <ul className="uk-inf-source-list">
            {sourceRows.map((r) => (
              <li key={r.index} className="uk-inf-source-item">
                <span className="uk-inf-row-name" title={r.title || undefined}>
                  <Icon icon={indexIcon(r.index)} size="md" />
                  <strong>{r.label}</strong>
                </span>
                <span className="uk-inf-source-tags">
                  <SourceTag kind="official" publisher={shortSource(sources[r.index])} compact />
                  <SourceChip source={sources[r.index]} />
                </span>
              </li>
            ))}
          </ul>
        </Disclosure>
      )}

      {!usable.length && origin && <Note icon="buildTime">{fragment(origin)}</Note>}
    </div>
  );
}
