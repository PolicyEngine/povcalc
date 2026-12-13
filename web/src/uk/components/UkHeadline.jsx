import React from "react";
import {
  UK_GROUPS,
  fmtPct,
  fmtPeople,
  fmtPounds,
  fmtPp,
  isFiniteNumber,
  recordSource,
} from "./ukData.jsx";

/** A link to a record's source, or its title when it has no URL. */
export function SourceLink({ record, source, prefix = "Source: " }) {
  const src = source || recordSource(record);
  if (!src) return null;
  return (
    <span className="uk-source">
      {prefix}
      {src.url ? (
        <a href={src.url} target="_blank" rel="noopener noreferrer">
          {src.title}
        </a>
      ) : (
        src.title
      )}
    </span>
  );
}

/** "Approximation" badge with the reason in its accessible label. */
export function ApproxBadge({ reason }) {
  return (
    <span
      className="uk-badge uk-badge-approx"
      title={reason || "Computed as an approximation of the published measure"}
      aria-label={`Approximation${reason ? `: ${reason}` : ""}`}
    >
      Approximation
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
    <div className="uk-twin" role="group" aria-label="Housing cost basis">
      {BASIS.map(([id, long, short]) => {
        const r = twin[id];
        const active = twin.active === id;
        return (
          <button
            key={id}
            type="button"
            className={`uk-twin-card${active ? " active" : ""}`}
            aria-pressed={active}
            aria-label={`${long}: ${r ? fmtPct(r.all_pct) : "not available"}`}
            onClick={() => onSelect?.(id === "ahc")}
          >
            <span className="uk-twin-label">
              {short} <span className="uk-twin-long">{long}</span>
            </span>
            <span className="uk-twin-value">{r ? fmtPct(r.all_pct) : "–"}</span>
            <span className="uk-twin-sub">
              {r && isFiniteNumber(r.child_pct)
                ? `Children ${fmtPct(r.child_pct)}`
                : twin.pending
                  ? "Calculating…"
                  : "Not available"}
            </span>
          </button>
        );
      })}
    </div>
  );
}

/**
 * The hero: headline rate for the reporting group, people counts, the line
 * and median in £ per week, gap measures, the published comparator with
 * its source, and the group split.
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
  return (
    <div className="uk-headline">
      <div className="uk-headline-main">
        <div className="uk-headline-kicker">
          {label}
          {approximation && <ApproxBadge reason={approximationReason} />}
        </div>
        <div className="hero-number" aria-live="polite">
          {fmtPct(rate)}
        </div>
        <div className="hero-caption">
          {group?.id === "all" ? "of people" : `of ${group.label.toLowerCase()}`}{" "}
          · {fyLabel}
          {isFiniteNumber(poor) && <> · {fmtPeople(poor)} below the line</>}
          {isFiniteNumber(result.universe_thousands) && (
            <> of {fmtPeople(result.universe_thousands)}</>
          )}
        </div>
        <div className="hero-caption uk-headline-lines">
          {isFiniteNumber(result.line_week) && (
            <>
              Line <strong>{fmtPounds(result.line_week)}</strong> per week for a
              couple with no children
            </>
          )}
          {isFiniteNumber(result.median_week) && (
            <>
              {" "}
              · median <strong>{fmtPounds(result.median_week)}</strong> per week
            </>
          )}
          {isFiniteNumber(result.covered_share) && (
            <>
              {" "}
              · covers <strong>{fmtPct(result.covered_share * 100)}</strong> of
              people (household types the budget standard prices)
            </>
          )}
        </div>
        {(isFiniteNumber(result.deep_50_pct) || isFiniteNumber(result.fgt1_pct)) && (
          <div className="hero-caption">
            {isFiniteNumber(result.deep_50_pct) && (
              <>
                Below half the line <strong>{fmtPct(result.deep_50_pct)}</strong>
              </>
            )}
            {isFiniteNumber(result.near_200_pct) && (
              <>
                {" "}
                · below twice the line{" "}
                <strong>{fmtPct(result.near_200_pct)}</strong>
              </>
            )}
            {isFiniteNumber(result.fgt1_pct) && (
              <>
                {" "}
                · poverty gap (FGT1) <strong>{fmtPct(result.fgt1_pct, 2)}</strong>
              </>
            )}
            {isFiniteNumber(result.fgt2_pct) && (
              <>
                {" "}
                · squared gap (FGT2){" "}
                <strong>{fmtPct(result.fgt2_pct, 2)}</strong>
              </>
            )}
          </div>
        )}
        {comparator && (
          <div className="hero-caption uk-comparator">
            Published{context ? " low-income leg" : ""}:{" "}
            <strong>{fmtPct(comparator.value)}</strong>
            {gap !== null && <> ({fmtPp(gap)} model minus published)</>}
            {comparator.note ? ` · ${comparator.note}` : ""} ·{" "}
            <SourceLink record={comparator} prefix="" />
          </div>
        )}
        {context && (
          <div className="hero-caption uk-comparator uk-context" role="note">
            Published statutory measure (low income and material
            deprivation): <strong>{fmtPct(context.record.value)}</strong>{" "}
            <span className="uk-badge">{context.label}</span>{" "}
            <SourceLink record={context.record} prefix="" />
          </div>
        )}
        <div className="hero-caption uk-origin">{origin}</div>
        {Array.isArray(result.notices) && result.notices.length > 0 && (
          <ul className="uk-result-notices">
            {result.notices.map((n) => (
              <li key={n}>{n}</li>
            ))}
          </ul>
        )}
        {spec?.geography && spec.geography !== "uk" && (
          <div className="hero-caption">
            Restricted to {spec.geography.replace(/_/g, " ").toLowerCase()};
            the median is{" "}
            {spec.median_geography === "same_as_geography"
              ? "computed within that area"
              : "UK-wide"}
            .
          </div>
        )}
      </div>
      <div className="stat-line">
        {UK_GROUPS.filter((g) => g.id !== "all").map((g) => (
          <div className="stat-item" key={g.id}>
            <div className="k">{g.label}</div>
            <div className="v">{fmtPct(result[g.key])}</div>
          </div>
        ))}
        {isFiniteNumber(result.disabled_household_pct) && (
          <div className="stat-item">
            <div className="k">In households with a disabled member</div>
            <div className="v">{fmtPct(result.disabled_household_pct)}</div>
          </div>
        )}
        {isFiniteNumber(result.in_work_pct) && (
          <div className="stat-item">
            <div className="k">In working households</div>
            <div className="v">{fmtPct(result.in_work_pct)}</div>
          </div>
        )}
      </div>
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
