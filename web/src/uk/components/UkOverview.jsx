import React from "react";
import { ApproxBadge, SourceLink } from "./UkHeadline.jsx";
import { StatutoryTargets } from "./UkReference.jsx";
import {
  codeLabel,
  fmtPct,
  fmtPeople,
  fmtPounds,
  fmtPp,
  isFiniteNumber,
  presetLabel,
} from "./ukData.jsx";
import {
  OVERVIEW_HEADLINES,
  alternativeRows,
  geographyRows,
  headlineCards,
} from "../lib/ukOverview.js";

const ABSOLUTE_NOTE =
  "The absolute line is the published HBAI line (the anchor year's " +
  "published median, uprated by the HBAI deflator); the relative line is " +
  "the share of the model's own median.";
const ANCHOR_YEAR_NOTE =
  "This is the anchor year, so the published absolute and relative rates " +
  "are equal by construction; a gap between the model's two rates shows " +
  "how far the model median is from the published one.";

function CellText({ cell }) {
  if (!cell || cell.tier === "missing") return <span className="uk-muted">–</span>;
  if (cell.tier === "withheld") {
    return (
      <span className="uk-muted" title="Withheld under disclosure control">
        Withheld
      </span>
    );
  }
  return (
    <>
      {fmtPct(cell.value)}
      {cell.tier === "approximate" && (
        <span className="uk-hint-inline" title="Thin survey support: treat as approximate">
          {" "}≈
        </span>
      )}
    </>
  );
}

function HeadlineCard({ card, onOpen }) {
  const all = card.groups.find((g) => g.id === "all");
  return (
    <article className="uk-ov-card">
      <header>
        <div className="uk-ov-kind">{card.kind}</div>
        <div className="uk-ov-basis">{card.basis}</div>
      </header>
      <div className="uk-ov-number">
        <CellText cell={all} />
      </div>
      <div className="uk-ov-sub">
        of people
        {isFiniteNumber(all?.people) && <> · {fmtPeople(all.people)}</>}
      </div>
      {isFiniteNumber(all?.published) && (
        <div className="uk-ov-pub">
          Published {fmtPct(all.published)} ({fmtPp(all.gap)})
        </div>
      )}
      <table className="uk-ov-groups">
        <caption className="uk-visually-hidden">
          {card.kind}, {card.basis.toLowerCase()}, by person group
        </caption>
        <thead>
          <tr>
            <th scope="col">Group</th>
            <th scope="col">Model</th>
            <th scope="col">Published</th>
          </tr>
        </thead>
        <tbody>
          {card.groups
            .filter((g) => g.id !== "all")
            .map((g) => (
              <tr key={g.id}>
                <th scope="row">{g.label}</th>
                <td>
                  <CellText cell={g} />
                </td>
                <td>{isFiniteNumber(g.published) ? fmtPct(g.published) : "–"}</td>
              </tr>
            ))}
        </tbody>
      </table>
      <div className="uk-ov-line">
        {isFiniteNumber(card.lineWeek) && (
          <>Line {fmtPounds(card.lineWeek)} a week (couple, no children)</>
        )}
      </div>
      <button type="button" className="text-btn uk-ov-open" onClick={() => onOpen(card.preset)}>
        Explore this measure
      </button>
    </article>
  );
}

/**
 * The Overview tab: the four HBAI headline measures by person group with
 * the published figures, nations and regions, the statutory child poverty
 * targets, and the alternative measures as labelled approximations.
 */
export function UkOverview({
  summary,
  refData,
  presets,
  year,
  fyLabel,
  synthetic,
  dataModeLabel,
  resultForPreset,
  onOpenPreset,
  geo = "country",
  onGeo,
}) {
  const cards = headlineCards(summary, refData, year, fyLabel);
  const geoRows = geographyRows(summary, refData, year, geo);
  const alts = alternativeRows(summary, refData, year, presets);
  const source = cards
    .flatMap((c) => c.groups)
    .map((g) => g.publishedSource)
    .find(Boolean);
  const anyPublishedGeo = geoRows.some((r) => Object.keys(r.published).length);
  const anchorYear = refData?.medians_and_lines?.anchor_year?.fye2025;
  const isAnchorYear = anchorYear != null && String(anchorYear) === String(year);
  const share = refData?.methods?.headline_median_share?.value;
  const shareText = isFiniteNumber(share) ? fmtPct(share * 100, 0) : "a share";
  return (
    <div className="uk-overview">
      <h2 className="uk-h2">UK poverty at a glance, {fyLabel}</h2>
      <p className="chart-sub">
        The four headline Households Below Average Income measures: relative
        (below {shareText} of the year's median equivalised household income)
        and absolute (below {shareText} of the {"FYE 2025"} median, held fixed
        in real terms), each before and after housing costs. Model:{" "}
        {dataModeLabel}.
        {synthetic
          ? " The model figures are synthetic demonstration data and say nothing about the UK; the published figures are real."
          : ""}{" "}
        Published figures are DWP HBAI statistics for the same year where
        one exists; later years are projections with no published figure.
      </p>

      {cards.length ? (
        <div className="uk-ov-grid">
          {cards.map((c) => (
            <HeadlineCard key={c.preset} card={c} onOpen={onOpenPreset} />
          ))}
        </div>
      ) : (
        <p className="uk-muted">The summary has no headline results for this year.</p>
      )}
      <p className="pov-pumf-note">
        {ABSOLUTE_NOTE}
        {isAnchorYear ? ` ${ANCHOR_YEAR_NOTE}` : ""}{" "}
        {source && <SourceLink source={source} prefix="Published: " />}
      </p>

      <section className="chart-block" aria-labelledby="uk-ov-geo">
        <div className="uk-section-head">
          <h3 id="uk-ov-geo" className="uk-h3">
            Nations and regions
          </h3>
          <div className="segment" role="tablist" aria-label="Geography">
            {[
              ["country", "Nations"],
              ["region", "Regions"],
            ].map(([id, label]) => (
              <button
                key={id}
                type="button"
                role="tab"
                aria-selected={geo === id}
                className={geo === id ? "active" : ""}
                onClick={() => onGeo?.(id)}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
        {geoRows.length ? (
          <div className="table-scroll">
            <table className="clean-table uk-ov-geo">
              <caption className="uk-visually-hidden">
                Poverty rates by {geo === "region" ? "region" : "nation"}
              </caption>
              <thead>
                <tr>
                  <th scope="col">{geo === "region" ? "Region" : "Nation"}</th>
                  {OVERVIEW_HEADLINES.map((m) => (
                    <th scope="col" key={m.preset}>
                      {m.short}
                    </th>
                  ))}
                  {anyPublishedGeo && (
                    <>
                      <th scope="col">Published relative BHC</th>
                      <th scope="col">Published relative AHC</th>
                    </>
                  )}
                </tr>
              </thead>
              <tbody>
                {geoRows.map((r) => (
                  <tr key={r.code}>
                    <th scope="row">{codeLabel(r.code)}</th>
                    {OVERVIEW_HEADLINES.map((m) => (
                      <td key={m.preset}>
                        <CellText cell={r.cells[m.preset]} />
                      </td>
                    ))}
                    {anyPublishedGeo &&
                      ["hbai_relative_bhc", "hbai_relative_ahc"].map((p) => (
                        <td key={p}>
                          {r.published[p] ? fmtPct(r.published[p].value) : "–"}
                        </td>
                      ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="uk-muted">No geographic breakdown in the summary.</p>
        )}
        <p className="pov-pumf-note">
          Model figures are single-year; HBAI publishes nations and regions as
          three-year averages, so the published columns are context rather
          than a like-for-like comparison. Withheld cells fall below the
          disclosure threshold; ≈ marks cells with thin survey support. The
          Scottish Government's own child poverty statistics use Scotland's
          statutory definitions (Targets and reference tab).
        </p>
      </section>

      <section className="chart-block" aria-labelledby="uk-ov-targets">
        <h3 id="uk-ov-targets" className="uk-h3">
          Statutory child poverty targets
        </h3>
        <StatutoryTargets
          statutory={refData?.statutory_targets}
          presets={presets}
          resultForPreset={resultForPreset}
          refData={refData}
          fyLabel={fyLabel}
        />
      </section>

      <section className="chart-block" aria-labelledby="uk-ov-alt">
        <h3 id="uk-ov-alt" className="uk-h3">
          Alternative measures <ApproxBadge reason="Each is an approximation of the published measure" />
        </h3>
        <p className="chart-sub">
          Each measure is computed on the model's incomes as an approximation
          of a published measure, for the reasons listed. The published figure
          is defined differently, so it is context, not a benchmark.
        </p>
        <div className="table-scroll">
          <table className="clean-table uk-ov-alt">
            <caption className="uk-visually-hidden">Alternative measures</caption>
            <thead>
              <tr>
                <th scope="col">Measure</th>
                <th scope="col">All people</th>
                <th scope="col">Children</th>
                <th scope="col">Published (differently defined)</th>
                <th scope="col">Definition source</th>
              </tr>
            </thead>
            <tbody>
              {alts.map((a) => (
                <tr key={a.preset}>
                  <th scope="row">
                    {presetLabel(presets, a.preset)}
                    {a.notices.map((n) => (
                      <div className="uk-hint" key={n}>
                        {n}
                      </div>
                    ))}
                    {isFiniteNumber(a.coveredShare) && (
                      <div className="uk-hint">
                        Covers {fmtPct(a.coveredShare * 100)} of people (the
                        household types the budget prices).
                      </div>
                    )}
                  </th>
                  <td>
                    <CellText cell={a.all} />
                  </td>
                  <td>
                    <CellText cell={a.child} />
                  </td>
                  <td>
                    {a.published ? (
                      <>
                        {fmtPct(a.published.value)}
                        <div className="uk-hint">
                          {[
                            a.published.period,
                            a.published.geography && codeLabel(a.published.geography),
                            /household/.test(a.published.unit) ? "households" : null,
                          ]
                            .filter(Boolean)
                            .join(", ")}
                        </div>
                        <SourceLink source={a.published.source} prefix="" />
                      </>
                    ) : (
                      <span className="uk-muted">Not pinned</span>
                    )}
                  </td>
                  <td>
                    {a.definitionSource ? (
                      <SourceLink source={a.definitionSource} prefix="" />
                    ) : (
                      "–"
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>
    </div>
  );
}
