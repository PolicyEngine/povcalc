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
  SourceTag,
  StatusChip,
  Takeaway,
  basisIcon,
  groupIcon,
  hasContent,
  shortSource,
} from "../ui/index.js";
import {
  UK_GROUPS,
  fmtPct,
  fmtPeople,
  fmtPounds,
  fmtPp,
  isFiniteNumber,
  recordSource,
} from "./ukData.jsx";

// Every number on the Explore tab says where it comes from with the
// shared SourceTag (re-exported for the other Explore components).
export { SourceTag };

/** "DWP HBAI, March 2026" for a reference record, or a fallback. */
export function publisherOf(record, fallback = "") {
  const src = recordSource(record);
  return (src && shortSource(src)) || fallback;
}

/**
 * Splits data-supplied prose into one-idea fragments: one per sentence,
 * without trailing full stops. Strings only; anything else is returned
 * as a single item.
 */
export function toPoints(text) {
  if (typeof text !== "string") return hasContent(text) ? [text] : [];
  return text
    .split(/(?<=[.;])\s+(?=[A-Z(])/)
    .map((t) => t.trim().replace(/[.;]$/, ""))
    .filter(Boolean);
}

/** IconBullets items from data-supplied prose, one per sentence. */
export function pointItems(text, icon = "info", keyPrefix = "p") {
  return toPoints(text).map((t, i) => ({ key: `${keyPrefix}${i}`, icon, text: t }));
}

/**
 * A one-line takeaway headline: an icon, a compact fragment and a source
 * tag. Null without text.
 */
export function TakeawayLine({ icon = "takeaway", children, tag }) {
  if (!hasContent(children)) return null;
  return (
    <span className="uk-tk-line">
      <Icon icon={icon} size="sm" className="uk-tk-line-icon" />
      <span className="uk-tk-line-text">{children}</span>
      {tag}
    </span>
  );
}

// result.line_source -> where the poverty line (and the median) come from.
const LINE_SOURCES = {
  model: ["pe"],
  bundle_year_model_median: ["pe"],
  fixed: ["pe"],
  expenditure_share: ["pe"],
  published_median: ["official", "DWP HBAI median"],
  published_absolute_line: ["official", "DWP HBAI absolute line"],
  published_anchor_median: ["official", "DWP HBAI anchor-year median, uprated"],
  mis: ["published", "Minimum Income Standard (CRSP/JRF)"],
  destitution: ["published", "Destitution income threshold (JRF)"],
};

/**
 * [kind, publisher] for the poverty line and for the median, from the
 * result's line_source, falling back to the spec when it is missing.
 */
export function lineSources(result, spec, headlineShare = null) {
  let src = result?.line_source;
  if (!src && spec) {
    if (spec.threshold_structure === "budget_standard") src = spec.budget_standard;
    else if (spec.anchor && spec.anchor !== "contemporary") {
      src = spec.anchor === "bundle_year" ? "bundle_year_model_median" : "published_anchor_median";
    } else if (spec.median_source === "published") src = "published_median";
    else src = "model";
  }
  const published = LINE_SOURCES[src] || ["pe"];
  const median = src === "published_median" ? published : ["pe"];
  // Only the published line itself carries the publisher's tag: a line at
  // another share or multiple is PolicyEngine's, built from their figure.
  const own = published[0] !== "pe" && isOwnLine(spec, headlineShare);
  const line = own ? ["pe", `scaled from the ${published[1]}`] : published;
  return { line, median };
}

function isOwnLine(spec, headlineShare) {
  if (!spec) return false;
  if ((spec.threshold_multiplier ?? 1) !== 1) return true;
  if (spec.threshold_structure === "budget_standard") {
    return (spec.budget_share ?? 1) !== 1;
  }
  return headlineShare !== null && spec.median_share !== headlineShare;
}

/** "72% of the median": the share the line is, multiplier included. */
function lineShareText(spec) {
  const multiplier = spec?.threshold_multiplier ?? 1;
  if (spec?.threshold_structure === "budget_standard") {
    const share = (spec.budget_share ?? 1) * multiplier;
    return share === 1 ? null : `${fmtPct(share * 100, 0)} of the budget`;
  }
  if ((spec?.threshold_structure || "median_share") !== "median_share") return null;
  return isFiniteNumber(spec?.median_share)
    ? `${fmtPct(spec.median_share * multiplier * 100, 0)} of the median`
    : null;
}

/**
 * A short source chip ("DWP HBAI, March 2026") with an external-link
 * icon; the full title is on hover. Same signature as before.
 */
export function SourceLink({ record, source, prefix = "Source: " }) {
  return <SourceChip source={source} record={record} prefix={prefix || undefined} />;
}

/**
 * "PolicyEngine (approximation)" tag with the reason in its tooltip. A
 * plain span (never a popover), so it may sit inside buttons and headings.
 */
export function ApproxBadge({ reason }) {
  return <SourceTag kind="pe-approx" publisher={reason || undefined} />;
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
            <span className="uk-hl-twin-value-row">
              <span className="uk-twin-value uk-num">{r ? fmtPct(r.all_pct) : "–"}</span>
              {r && <SourceTag kind="pe" compact />}
            </span>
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

/** One-line takeaway fragment for the hero, or null without a rate. */
function heroTakeaway(rate, groupWords, fyLabel, poor, universe) {
  if (!isFiniteNumber(rate)) return null;
  const when = fyLabel ? ` in ${fyLabel}` : "";
  if (!isFiniteNumber(poor)) return `${fmtPct(rate)} of ${groupWords} below this line${when}`;
  const of = isFiniteNumber(universe) ? ` of ${fmtPeople(universe)}` : "";
  return `About ${fmtPeople(poor)}${of} ${groupWords} below this line${when}`;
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
  headlineShare = null,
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
  const pubWords = context ? "official low-income leg" : "official";
  const peKind = approximation ? "pe-approx" : "pe";
  const peTag = (
    <SourceTag kind={peKind} publisher={approximation ? approximationReason : undefined} compact />
  );
  const comparatorPublisher = publisherOf(comparator, "Official statistics");
  const sources = lineSources(result, spec, headlineShare);
  // An official line in a projection year is uprated with forecast indices.
  const UPRATED = ["published_absolute_line", "published_anchor_median"];
  const forecastLine = projection && UPRATED.includes(result.line_source);
  const srcTag = ([kind, publisher]) =>
    kind === "official" && forecastLine ? (
      <SourceTag
        kind={peKind}
        publisher={`${publisher}, uprated by PolicyEngine with the OBR forecast deflator; no official line yet`}
        compact
      />
    ) : (
      <SourceTag kind={kind === "pe" ? peKind : kind} publisher={publisher} compact />
    );

  const lineTiles = [
    isFiniteNumber(result.line_week) && (
      <StatTile
        key="line"
        size="sm"
        icon="threshold"
        label="Poverty line"
        badge={srcTag(sources.line)}
        value={fmtPounds(result.line_week)}
        sub={["per week, couple with no children", lineShareText(spec)]
          .filter(Boolean)
          .join("; ")}
      />
    ),
    isFiniteNumber(result.median_week) && (
      <StatTile
        key="median"
        size="sm"
        icon="median"
        label="Median income"
        badge={srcTag(sources.median)}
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
        badge={peTag}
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

  // A benefit-unit measure counts members of the person's own benefit unit.
  const unitWords = spec?.unit === "benefit_unit" ? "benefit units" : "households";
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
      label: `In ${unitWords} with a disabled member`,
      icon: "disability",
      value: result.disabled_household_pct,
      valueText: fmtPct(result.disabled_household_pct),
    },
    isFiniteNumber(result.in_work_pct) && {
      key: "in_work",
      label: `In working ${unitWords}`,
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
          <SourceTag kind={peKind} publisher={approximation ? approximationReason : undefined} />
          {projection && <StatusChip status="projection" />}
        </div>
        <div className="uk-hl-number-row">
          <div className="hero-number" aria-live="polite">
            {fmtPct(rate)}
          </div>
          <span className="uk-hl-number-unit">of {groupWords}</span>
        </div>
        <Takeaway size="sm">
          {takeaway && (
            <TakeawayLine icon="peopleCount" tag={peTag}>
              {takeaway}
            </TakeawayLine>
          )}
        </Takeaway>
        <div className="uk-hl-compare">
          {comparator ? (
            <>
              {gap !== null ? (
                <DeltaChip
                  value={gap}
                  text={fmtPp(gap)}
                  label={`vs ${pubWords} ${fmtPct(comparator.value)}`}
                  title="PolicyEngine minus official"
                />
              ) : (
                <InfoChip icon="published">
                  {`Official ${fmtPct(comparator.value)}`}
                </InfoChip>
              )}
              <SourceTag kind="official" publisher={comparatorPublisher} />
              <SourceChip record={comparator} />
            </>
          ) : (
            <StatusChip status="noPublished">
              {projection ? "No official figure yet (projection)" : "No official figure"}
            </StatusChip>
          )}
          {context && (
            <InfoChip
              icon="statutory"
              tip={
                <IconBullets
                  items={[
                    {
                      key: "value",
                      icon: "published",
                      text: `Official statutory measure: ${fmtPct(context.record?.value)}`,
                    },
                    {
                      key: "def",
                      icon: "deprivation",
                      text: "Low income and material deprivation",
                    },
                    ...pointItems(context.label, "info", "label"),
                    recordSource(context.record) && {
                      key: "src",
                      icon: "source",
                      text: <SourceChip record={context.record} />,
                    },
                  ]}
                />
              }
            >
              {`Official statutory measure ${fmtPct(context.record?.value)}`}
            </InfoChip>
          )}
        </div>
        {comparator?.note && (
          <IconBullets
            className="uk-hl-notes"
            items={pointItems(comparator.note, "info", "note")}
          />
        )}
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
            <SourceTag kind={peKind} publisher={approximation ? approximationReason : undefined} />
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
          <SourceTag kind={peKind} publisher={approximation ? approximationReason : undefined} />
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
            tip={`Median: ${
              spec.median_geography === "same_as_geography"
                ? "computed within that area"
                : "UK-wide"
            }`}
          >
            {`Restricted to ${spec.geography.replace(/_/g, " ").toLowerCase()}`}
          </InfoChip>
        )}
      </div>
      {notices.length > 0 && (
        <IconBullets
          className="uk-result-notices"
          items={notices.flatMap((n, i) => pointItems(n, "info", `n${i}-`))}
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
