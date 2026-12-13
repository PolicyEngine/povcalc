import React from "react";
import {
  BarList,
  DeltaChip,
  Icon,
  IconBadge,
  IconBullets,
  InfoChip,
  Note,
  SourceChip,
  StatGrid,
  StatTile,
  StatusChip,
  Takeaway,
  basisIcon,
  groupIcon,
} from "../ui/index.js";
import {
  UK_GROUPS,
  fmtPct,
  fmtPeople,
  fmtPounds,
  fmtPp,
  isFiniteNumber,
} from "./ukData.jsx";

/**
 * A short source chip ("DWP HBAI, March 2026") with an external-link
 * icon; the full title is on hover. Same signature as before.
 */
export function SourceLink({ record, source, prefix = "Source: " }) {
  return <SourceChip source={source} record={record} prefix={prefix || undefined} />;
}

/**
 * "Approximation" chip with the reason in its accessible label. A plain
 * span (never a popover), so it may sit inside buttons and headings.
 */
export function ApproxBadge({ reason }) {
  return (
    <span
      className="uk-chip uk-tone-neutral uk-status-chip uk-status-approximation"
      title={reason || "Computed as an approximation of the published measure"}
      aria-label={`Approximation${reason ? `: ${reason}` : ""}`}
    >
      <Icon icon="approximation" size="xs" />
      <span className="uk-chip-text">Approximation</span>
    </span>
  );
}

const BASIS = [
  ["bhc", "Before housing costs", "BHC"],
  ["ahc", "After housing costs", "AHC"],
];

/**
 * Twin BHC / AHC cards for the current measure. Selecting a card switches
 * the measure to that basis (the preset's companion when it has one).
 */
export function UkTwinBasis({ twin, onSelect }) {
  if (!twin) return null;
  return (
    <div className="uk-twin uk-hl-twin" role="group" aria-label="Housing cost basis">
      {BASIS.map(([id, long, short]) => {
        const r = twin[id];
        const active = twin.active === id;
        return (
          <button
            key={id}
            type="button"
            className={`uk-twin-card uk-hl-twin-card${active ? " active" : ""}`}
            aria-pressed={active}
            aria-label={`${long}: ${r ? fmtPct(r.all_pct) : "not available"}`}
            onClick={() => onSelect?.(id === "ahc")}
          >
            {active && <Icon icon="copied" size="sm" className="uk-hl-twin-check" />}
            <span className="uk-hl-twin-head">
              <IconBadge icon={basisIcon(id)} size="sm" tone={active ? "accent" : "neutral"} />
              <span className="uk-hl-twin-names">
                <span className="uk-twin-label">{short}</span>
                <span className="uk-twin-long">{long}</span>
              </span>
            </span>
            <span className="uk-twin-value uk-num">{r ? fmtPct(r.all_pct) : "–"}</span>
            <span className="uk-twin-sub">
              {r && isFiniteNumber(r.child_pct) ? (
                <>
                  <Icon icon="children" size="xs" />
                  Children {fmtPct(r.child_pct)}
                </>
              ) : twin.pending ? (
                "Calculating…"
              ) : (
                "Not available"
              )}
            </span>
          </button>
        );
      })}
    </div>
  );
}

/** One-sentence takeaway for the hero, or null without a rate. */
function heroTakeaway(rate, groupWords, fyLabel, poor, universe) {
  if (!isFiniteNumber(rate)) return null;
  const count = isFiniteNumber(poor)
    ? `, about ${fmtPeople(poor)}${isFiniteNumber(universe) ? ` of ${fmtPeople(universe)}` : ""}`
    : "";
  return `${fmtPct(rate)} of ${groupWords} are below this line${fyLabel ? ` in ${fyLabel}` : ""}${count}.`;
}

/**
 * The result panel: a hero tile with the rate, a takeaway and the
 * published comparison as a delta chip; the line and median; depth
 * tiles; group rates as bars; and a foot row with where the figure came
 * from, the geography and any notices.
 */
export function UkHeadline({
  result,
  spec,
  label,
  fyLabel,
  origin,
  universe = "all",
  comparator,
  context,
  approximation,
  approximationReason,
  projection = false,
}) {
  if (!result) return null;
  const group = UK_GROUPS.find((g) => g.id === universeGroup(universe));
  // headline_pct and poor_thousands describe the spec's reporting group.
  const rate = isFiniteNumber(result.headline_pct)
    ? result.headline_pct
    : result[group?.key || "all_pct"];
  const poor = result.poor_thousands;
  const gap =
    comparator && isFiniteNumber(comparator.value) && isFiniteNumber(rate)
      ? rate - comparator.value
      : null;
  const groupWords =
    !group || group.id === "all" ? "people" : group.label.toLowerCase();
  const takeaway = heroTakeaway(rate, groupWords, fyLabel, poor, result.universe_thousands);
  const pubWords = context ? "published low-income leg" : "published";

  const lineTiles = [
    isFiniteNumber(result.line_week) && (
      <StatTile
        key="line"
        size="sm"
        icon="threshold"
        label="Poverty line"
        value={fmtPounds(result.line_week)}
        sub="per week, couple with no children"
      />
    ),
    isFiniteNumber(result.median_week) && (
      <StatTile
        key="median"
        size="sm"
        icon="median"
        label="Median income"
        value={fmtPounds(result.median_week)}
        sub="per week"
      />
    ),
    isFiniteNumber(result.covered_share) && (
      <StatTile
        key="coverage"
        size="sm"
        icon="coverage"
        label="Covered share"
        value={fmtPct(result.covered_share * 100)}
        sub="of people, household types the budget standard prices"
      />
    ),
  ].filter(Boolean);

  const depthTiles = [
    isFiniteNumber(result.deep_50_pct) && (
      <StatTile
        key="deep"
        size="sm"
        icon="deepPoverty"
        label="Below half the line"
        title="Share of people with income below half of the poverty line"
        value={fmtPct(result.deep_50_pct)}
      />
    ),
    isFiniteNumber(result.near_200_pct) && (
      <StatTile
        key="near"
        size="sm"
        icon="nearPoverty"
        label="Below twice the line"
        title="Share of people with income below twice the poverty line"
        value={fmtPct(result.near_200_pct)}
      />
    ),
    isFiniteNumber(result.fgt1_pct) && (
      <StatTile
        key="fgt1"
        size="sm"
        icon="povertyGap"
        label="Poverty gap (FGT1)"
        title="Average shortfall below the line, as a share of the line, across everyone"
        value={fmtPct(result.fgt1_pct, 2)}
      />
    ),
    isFiniteNumber(result.fgt2_pct) && (
      <StatTile
        key="fgt2"
        size="sm"
        icon="povertyGap"
        label="Squared gap (FGT2)"
        title="Average squared shortfall: gives more weight to the furthest below the line"
        value={fmtPct(result.fgt2_pct, 2)}
      />
    ),
  ].filter(Boolean);

  const groupRows = [
    ...UK_GROUPS.filter((g) => g.id !== "all").map((g) => ({
      key: g.id,
      label: g.label,
      icon: groupIcon(g.id),
      value: isFiniteNumber(result[g.key]) ? result[g.key] : null,
      valueText: fmtPct(result[g.key]),
    })),
    isFiniteNumber(result.disabled_household_pct) && {
      key: "disability",
      label: "In households with a disabled member",
      icon: "disability",
      value: result.disabled_household_pct,
      valueText: fmtPct(result.disabled_household_pct),
    },
    isFiniteNumber(result.in_work_pct) && {
      key: "in_work",
      label: "In working households",
      icon: "inWork",
      value: result.in_work_pct,
      valueText: fmtPct(result.in_work_pct),
    },
  ].filter(Boolean);

  const live = typeof origin === "string" && /live/i.test(origin);
  const notices = Array.isArray(result.notices) ? result.notices : [];
  const restricted = spec?.geography && spec.geography !== "uk";

  return (
    <div className="uk-headline uk-hl">
      <div className="uk-hl-hero">
        <div className="uk-headline-kicker uk-hl-kicker">
          <Icon icon={groupIcon(group?.id || "all")} size="sm" />
          <span>{label}</span>
          {approximation && <ApproxBadge reason={approximationReason} />}
          {projection && <StatusChip status="projection" />}
        </div>
        <div className="uk-hl-number-row">
          <div className="hero-number" aria-live="polite">
            {fmtPct(rate)}
          </div>
          <span className="uk-hl-number-unit">of {groupWords}</span>
        </div>
        <Takeaway size="sm">{takeaway}</Takeaway>
        <div className="uk-hl-compare">
          {comparator ? (
            <>
              {gap !== null ? (
                <DeltaChip
                  value={gap}
                  text={fmtPp(gap)}
                  label={`vs ${pubWords} ${fmtPct(comparator.value)}`}
                  title="Model minus published"
                />
              ) : (
                <InfoChip icon="published">
                  {`Published ${fmtPct(comparator.value)}`}
                </InfoChip>
              )}
              <SourceChip record={comparator} />
            </>
          ) : (
            <StatusChip status="noPublished">
              {projection ? undefined : "No published figure"}
            </StatusChip>
          )}
          {context && (
            <InfoChip
              icon="statutory"
              tip={
                <>
                  Published statutory measure (low income and material
                  deprivation): {fmtPct(context.record?.value)}. {context.label}{" "}
                  <SourceChip record={context.record} />
                </>
              }
            >
              {`Published statutory measure ${fmtPct(context.record?.value)}`}
            </InfoChip>
          )}
        </div>
        {comparator?.note && <Note icon="info">{comparator.note}</Note>}
      </div>

      {lineTiles.length > 0 && (
        <StatGrid columns={lineTiles.length === 3 ? "3" : "2"} className="uk-hl-lines">
          {lineTiles}
        </StatGrid>
      )}

      {depthTiles.length > 0 && (
        <section className="uk-hl-section" aria-labelledby="uk-hl-depth-title">
          <h3 id="uk-hl-depth-title" className="uk-hl-subhead">
            <Icon icon="deepPoverty" size="sm" />
            How far below the line
          </h3>
          <StatGrid columns={depthTiles.length >= 4 ? "4" : "auto"} className="uk-hl-depth">
            {depthTiles}
          </StatGrid>
        </section>
      )}

      <section className="uk-hl-section uk-hl-groups" aria-labelledby="uk-hl-groups-title">
        <h3 id="uk-hl-groups-title" className="uk-hl-subhead">
          <Icon icon="stepWho" size="sm" />
          Rates by group
        </h3>
        <BarList
          ariaLabel="Rate by group"
          rows={groupRows}
          highlightKey={group && group.id !== "all" ? group.id : undefined}
        />
      </section>

      <div className="uk-hl-foot">
        <StatusChip status={live ? "live" : "buildTime"} className="uk-origin">
          {origin}
        </StatusChip>
        {restricted && (
          <InfoChip
            icon="geography"
            tip={`The median is ${
              spec.median_geography === "same_as_geography"
                ? "computed within that area"
                : "UK-wide"
            }.`}
          >
            {`Restricted to ${spec.geography.replace(/_/g, " ").toLowerCase()}`}
          </InfoChip>
        )}
      </div>
      {notices.length > 0 && (
        <IconBullets
          className="uk-result-notices"
          items={notices.map((n) => ({ key: n, icon: "info", text: n }))}
        />
      )}
    </div>
  );
}

function universeGroup(universe) {
  return (
    {
      children: "child",
      working_age: "working_age",
      pensioners: "pensioner",
    }[universe] || "all"
  );
}

export { universeGroup };
