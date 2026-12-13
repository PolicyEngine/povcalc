import React from "react";
import {
  codeLabel,
  fiscalYearLabel,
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
import {
  ACT_LABELS,
  TARGET_MEASURE_LABELS,
  statutoryTargetRows,
  targetView,
} from "../lib/ukTargets.js";
import {
  BarList,
  Button,
  Card,
  ChartCard,
  Chip,
  DeltaChip,
  Disclosure,
  EmptyState,
  Icon,
  IconBadge,
  IconBullets,
  InfoChip,
  LinkCard,
  ProgressToTarget,
  SourceChip,
  StatTile,
  StatusChip,
  StoryStep,
  SubTabs,
  TableWrap,
  Takeaway,
  basisIcon,
  groupIcon,
  presetIcon,
  shortMeasureLabel,
} from "../ui/index.js";

const DEFAULT_MEASURE = "hbai_relative_ahc";

const ABSOLUTE_NOTE =
  "The absolute line is the published HBAI line (the anchor year's " +
  "published median, uprated by the HBAI deflator); the relative line is " +
  "the share of the model's own median.";
const ANCHOR_YEAR_NOTE =
  "This is the anchor year, so the published absolute and relative rates " +
  "are equal by construction; a gap between the model's two rates shows " +
  "how far the model median is from the published one.";

const ACT_ICONS = { cpa2010: "statutory", scotland2017: "scotland" };
const TARGET_ICONS = {
  relative: "relative",
  absolute: "absolute",
  combined_low_income_and_material_deprivation: "deprivation",
  persistent: "persistence",
};

const DEEPER_LINKS = [
  ["explore", "tabExplore", "Build a measure", "Choose income, housing costs and the line"],
  ["decompose", "tabDecompose", "Decompose", "See which definitions move the rate"],
  ["inflation", "tabInflation", "Inflation and anchors", "Compare the absolute line under each price index"],
  ["verification", "tabVerification", "Verification", "Model results beside published statistics"],
  ["reference", "tabReference", "Targets and reference", "Statutory targets and reference series"],
  ["methods", "tabMethods", "Methods", "Definitions, scales, parameters and sources"],
];

const isAhc = (preset) => /_ahc$/.test(String(preset));
const hasValue = (cell) =>
  Boolean(cell) && cell.tier !== "withheld" && cell.tier !== "missing" && isFiniteNumber(cell.value);
const cellText = (cell) =>
  hasValue(cell) ? `${fmtPct(cell.value)}${cell.tier === "approximate" ? " ≈" : ""}` : "–";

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

/** One headline measure: the rate, the people, the published gap. */
function HeadlineCard({ card, onOpen, projection }) {
  const all = card.groups.find((g) => g.id === "all");
  const ahc = isAhc(card.preset);
  return (
    <article className="uk-ov-card">
      <header className="uk-ov-card-head">
        <IconBadge icon={presetIcon(card.preset)} size="sm" />
        <span className="uk-ov-kind">{card.kind}</span>
        <Chip icon={basisIcon(ahc ? "ahc" : "bhc")} title={card.basis}>
          {ahc ? "AHC" : "BHC"}
        </Chip>
      </header>
      <div className="uk-ov-number">
        {all?.tier === "withheld" ? <StatusChip status="withheld" /> : <CellText cell={all} />}
      </div>
      <div className="uk-ov-sub">
        <Icon icon="peopleCount" size="sm" />
        <span>
          {isFiniteNumber(all?.people) ? `${fmtPeople(all.people)} people` : "of people"}
          <span className="uk-visually-hidden">, {card.basis.toLowerCase()}</span>
        </span>
      </div>
      <div className="uk-ov-pub">
        {isFiniteNumber(all?.published) ? (
          <DeltaChip
            value={all.gap}
            text={fmtPp(all.gap)}
            label={`vs published ${fmtPct(all.published)}`}
            title="Model minus published"
            size="sm"
          />
        ) : (
          <StatusChip status="noPublished">
            {projection ? undefined : "No published figure"}
          </StatusChip>
        )}
      </div>
      {isFiniteNumber(card.lineWeek) && (
        <div className="uk-ov-line">
          <InfoChip icon="threshold" tip="For a couple with no children">
            Line {fmtPounds(card.lineWeek)} a week
          </InfoChip>
        </div>
      )}
      <div className="uk-ov-card-foot">
        <Button
          variant="pill"
          size="sm"
          iconRight="arrowRight"
          onClick={() => onOpen(card.preset)}
        >
          Explore this measure
        </Button>
      </div>
    </article>
  );
}

function headlineTakeaway(cards, fyLabel) {
  const pick = (preset) => {
    const all = cards.find((c) => c.preset === preset)?.groups.find((g) => g.id === "all");
    return hasValue(all) ? all : null;
  };
  const ahc = pick("hbai_relative_ahc");
  const bhc = pick("hbai_relative_bhc");
  const people = (c) => (isFiniteNumber(c.people) ? ` (${fmtPeople(c.people)})` : "");
  if (ahc && bhc) {
    return `In ${fyLabel}, the model puts ${fmtPct(ahc.value)} of people${people(ahc)} below the relative low-income line after housing costs, and ${fmtPct(bhc.value)} before housing costs.`;
  }
  const one = ahc || bhc;
  if (!one) return null;
  return `In ${fyLabel}, the model puts ${fmtPct(one.value)} of people${people(one)} below the relative low-income line ${ahc ? "after" : "before"} housing costs.`;
}

function extremes(rows) {
  const ok = rows.filter((r) => isFiniteNumber(r.value));
  if (ok.length < 2) return null;
  const hi = ok.reduce((a, b) => (b.value > a.value ? b : a));
  const lo = ok.reduce((a, b) => (b.value < a.value ? b : a));
  return hi === lo ? null : { hi, lo };
}

function TargetsSummary({ items, presets, fyLabel }) {
  const compared = items.filter(({ v }) => v.comparable && isFiniteNumber(v.gap));
  const above = compared.filter(({ v }) => v.gap > 0).length;
  const takeaway = compared.length
    ? `${above} of ${compared.length} targets that the model can compare are above the target level in ${fyLabel}.`
    : null;
  const values = items.flatMap(({ v }) => [v.model, v.target]).filter(isFiniteNumber);
  const max = values.length ? Math.max(...values) : null;
  const acts = [...new Set(items.map(({ r }) => r.act))];
  return (
    <Card className="uk-ov-targets">
      <Takeaway size="sm">{takeaway}</Takeaway>
      <div className="uk-ov-acts">
        {acts.map((act) => {
          const actItems = items.filter(({ r }) => r.act === act);
          const repealed = actItems.some(({ r }) => r.repealed);
          return (
            <section key={act} className="uk-ov-act" aria-label={ACT_LABELS[act] || codeLabel(act)}>
              <header className="uk-ov-act-head">
                <Icon icon={ACT_ICONS[act] || "statutory"} size="md" />
                <h4 className="uk-ov-act-title">{ACT_LABELS[act] || codeLabel(act)}</h4>
                <StatusChip status={repealed ? "repealed" : "inForce"} />
              </header>
              <ul className="uk-ov-target-list">
                {actItems.map(({ r, v }) => {
                  const gap = v.comparable && isFiniteNumber(v.gap) ? v.gap : null;
                  return (
                    <li key={`${r.act}-${r.measure}-${r.stage}`}>
                      <ProgressToTarget
                        label={TARGET_MEASURE_LABELS[r.measure] || codeLabel(r.measure)}
                        icon={TARGET_ICONS[r.measure] || "measure"}
                        title={r.preset ? presetLabel(presets, r.preset) : undefined}
                        value={v.model}
                        valueText={fmtPct(v.model)}
                        target={v.target}
                        targetText={v.target !== null ? fmtPct(v.target) : null}
                        max={max}
                        delta={gap}
                        deltaText={
                          gap !== null
                            ? `${fmtPp(gap)} ${gap > 0 ? "above" : gap < 0 ? "below" : "at"} the target level`
                            : null
                        }
                        chips={
                          <>
                            <StatusChip status={r.stage === "target" ? "finalTarget" : "interimTarget"}>
                              {r.stage === "target" ? undefined : `${codeLabel(r.stage)} target`}
                            </StatusChip>
                            {r.year != null && <Chip icon="year">by {fiscalYearLabel(r.year)}</Chip>}
                            {!r.preset && <StatusChip status="notComputed" tip="Needs panel data" />}
                            {r.preset && !v.comparable && (
                              <StatusChip status="legOnly" tip={v.gapText} />
                            )}
                          </>
                        }
                      />
                    </li>
                  );
                })}
              </ul>
            </section>
          );
        })}
      </div>
    </Card>
  );
}

function publishedTip(p) {
  return [
    p.period,
    p.geography && codeLabel(p.geography),
    /household/.test(p.unit) ? "share of households" : null,
    "differently defined, context only",
  ]
    .filter(Boolean)
    .join("; ");
}

function AlternativesTable({ alts, presets }) {
  return (
    <TableWrap>
      <table className="clean-table uk-table uk-ov-alt">
        <caption className="uk-visually-hidden">Alternative measures</caption>
        <thead>
          <tr>
            <th scope="col">Measure</th>
            <th scope="col" className="uk-num">All people</th>
            <th scope="col" className="uk-num">Children</th>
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
                  <span className="uk-hint" key={n}>
                    {n}
                  </span>
                ))}
                {isFiniteNumber(a.coveredShare) && (
                  <span className="uk-hint">
                    Covers {fmtPct(a.coveredShare * 100)} of people (the
                    household types the budget prices).
                  </span>
                )}
              </th>
              <td className="uk-num">
                <CellText cell={a.all} />
              </td>
              <td className="uk-num">
                <CellText cell={a.child} />
              </td>
              <td>
                {a.published ? (
                  <>
                    {fmtPct(a.published.value)}
                    <span className="uk-hint">
                      {[
                        a.published.period,
                        a.published.geography && codeLabel(a.published.geography),
                        /household/.test(a.published.unit) ? "households" : null,
                      ]
                        .filter(Boolean)
                        .join(", ")}
                    </span>
                    <SourceChip source={a.published.source} />
                  </>
                ) : (
                  <StatusChip status="pending" />
                )}
              </td>
              <td>
                {a.definitionSource ? <SourceChip source={a.definitionSource} /> : "–"}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableWrap>
  );
}

/**
 * The Overview tab, read top to bottom as a story: the takeaway, the four
 * HBAI headline measures, who and where, the statutory child poverty
 * targets as progress bars, the alternative measures as labelled
 * approximations, and links into the other tabs. Full tables sit behind
 * disclosures or in their own tab.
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
  onOpenTab,
  geo = "country",
  onGeo,
  measure,
  onMeasure,
  projection = false,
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

  const wanted = measure ?? DEFAULT_MEASURE;
  const card = cards.find((c) => c.preset === wanted) || cards[0] || null;
  const m = card?.preset ?? null;
  const short = (key) =>
    shortMeasureLabel(refData, key) ||
    OVERVIEW_HEADLINES.find((h) => h.preset === key)?.short ||
    key;
  const mShort = m ? short(m) : "";

  const groupRows = card
    ? card.groups.map((g) => ({
        key: g.id,
        label: g.label,
        icon: groupIcon(g.id),
        value: hasValue(g) ? g.value : null,
        valueText: cellText(g),
        marker: isFiniteNumber(g.published) ? g.published : null,
        markerText: isFiniteNumber(g.published) ? `Published ${fmtPct(g.published)}` : null,
        chips:
          g.tier === "withheld" ? (
            <StatusChip status="withheld" />
          ) : isFiniteNumber(g.gap) ? (
            <DeltaChip value={g.gap} text={fmtPp(g.gap)} size="sm" title="Model minus published" />
          ) : null,
      }))
    : [];
  const groupEx = extremes(groupRows.filter((r) => r.key !== "all"));
  const groupTakeaway = groupEx
    ? `${groupEx.hi.label} have the highest rate, ${fmtPct(groupEx.hi.value)}; ${groupEx.lo.label.toLowerCase()} the lowest, ${fmtPct(groupEx.lo.value)}.`
    : null;

  const geoNoun = geo === "region" ? "region" : "nation";
  const geoBars = m
    ? geoRows.map((r) => {
        const cell = r.cells[m];
        const pub = r.published[m];
        return {
          key: r.code,
          label: codeLabel(r.code),
          icon: geoNoun,
          value: hasValue(cell) ? cell.value : null,
          valueText: cellText(cell),
          marker: pub && isFiniteNumber(pub.value) ? pub.value : null,
          markerText:
            pub && isFiniteNumber(pub.value) ? `Published ${fmtPct(pub.value)}` : null,
          chips: cell?.tier === "withheld" ? <StatusChip status="withheld" /> : null,
        };
      })
    : [];
  const geoEx = extremes(geoBars);
  const geoTakeaway = geoEx
    ? `${geoEx.hi.label} has the highest rate (${fmtPct(geoEx.hi.value)}) and ${geoEx.lo.label} the lowest (${fmtPct(geoEx.lo.value)}).`
    : null;
  const maxOf = (rows) => {
    const v = rows.flatMap((r) => [r.value, r.marker]).filter(isFiniteNumber);
    return v.length ? Math.max(...v) : null;
  };

  const targetItems = statutoryTargetRows(refData?.statutory_targets, presets).map((r) => ({
    r,
    v: targetView(r, r.preset ? resultForPreset?.(r.preset) : null, refData),
  }));

  const tabLink = (id) => ({
    href: `?country=uk&tab=${id}`,
    onClick: () => onOpenTab(id),
  });
  let step = 0;

  return (
    <div className="uk-overview uk-story">
      <Card accent className="uk-ov-intro" aria-labelledby="uk-ov-title">
        <div className="uk-ov-intro-head">
          <h2 id="uk-ov-title" className="uk-h2">
            UK poverty at a glance
          </h2>
          <span className="uk-ov-intro-chips">
            <Chip icon="year">{fyLabel}</Chip>
            {projection && <StatusChip status="projection" />}
          </span>
        </div>
        <Takeaway>{headlineTakeaway(cards, fyLabel)}</Takeaway>
        <IconBullets
          items={[
            {
              key: "rel",
              icon: "relative",
              text: `Relative: below ${shareText} of this year's median income`,
            },
            {
              key: "abs",
              icon: "absolute",
              text: "Absolute: the same line held fixed in real terms from an anchor year",
            },
            {
              key: "pub",
              icon: "published",
              text: "Published figures are DWP HBAI statistics where a year has one",
            },
          ]}
        />
        <Disclosure compact icon="about" title="About this page">
          <div className="uk-ov-about">
            <p>
              The four headline Households Below Average Income measures:
              relative (below {shareText} of the year's median equivalised
              household income) and absolute (below {shareText} of the{" "}
              {"FYE 2025"} median, held fixed in real terms), each before and
              after housing costs. Model: {dataModeLabel}.
              {synthetic
                ? " The model figures are synthetic demonstration data and say nothing about the UK; the published figures are real."
                : ""}{" "}
              Published figures are DWP HBAI statistics for the same year
              where one exists; later years are projections with no published
              figure.
            </p>
            <p>
              {ABSOLUTE_NOTE}
              {isAnchorYear ? ` ${ANCHOR_YEAR_NOTE}` : ""}
            </p>
            {source && <SourceChip source={source} prefix="Published: " />}
          </div>
        </Disclosure>
      </Card>

      <StoryStep
        n={++step}
        kicker="How many"
        icon="stepHowMany"
        title="Four headline measures"
        id="uk-ov-headline"
      >
        {cards.length ? (
          <div className="uk-ov-grid">
            {cards.map((c) => (
              <HeadlineCard key={c.preset} card={c} onOpen={onOpenPreset} projection={projection} />
            ))}
          </div>
        ) : (
          <EmptyState icon="empty" title="The summary has no headline results for this year." />
        )}
      </StoryStep>

      {card && (
        <StoryStep
          n={++step}
          kicker="Who"
          icon="stepWho"
          title="Rates by age group"
          id="uk-ov-who"
          actions={
            onMeasure && cards.length > 1 ? (
              <SubTabs
                ariaLabel="Measure"
                size="sm"
                value={m}
                onChange={onMeasure}
                options={cards.map((c) => ({
                  id: c.preset,
                  label: short(c.preset),
                  icon: presetIcon(c.preset),
                }))}
              />
            ) : null
          }
        >
          <ChartCard
            icon="allPeople"
            title={`${mShort}, by age group`}
            takeaway={groupTakeaway}
            source={source || undefined}
            watermark={false}
          >
            <BarList
              ariaLabel={`${mShort} rate by age group`}
              rows={groupRows}
              max={maxOf(groupRows)}
              highlightKey="all"
              markerLabel="Published"
            />
          </ChartCard>
        </StoryStep>
      )}

      <StoryStep
        n={++step}
        kicker="Where"
        icon="stepWhere"
        title="Nations and regions"
        id="uk-ov-where"
        actions={
          <SubTabs
            ariaLabel="Geography"
            size="sm"
            value={geo}
            onChange={(id) => onGeo?.(id)}
            options={[
              { id: "country", label: "Nations", icon: "nation" },
              { id: "region", label: "Regions", icon: "region" },
            ]}
          />
        }
      >
        {geoRows.length ? (
          <ChartCard
            id="uk-ov-geo"
            icon="geography"
            title={`${mShort} by ${geoNoun}`}
            takeaway={geoTakeaway}
            watermark={false}
            table={
              <TableWrap>
                <table className="clean-table uk-table uk-ov-geo">
                  <caption className="uk-visually-hidden">Poverty rates by {geoNoun}</caption>
                  <thead>
                    <tr>
                      <th scope="col">{geo === "region" ? "Region" : "Nation"}</th>
                      {OVERVIEW_HEADLINES.map((h) => (
                        <th scope="col" className="uk-num" key={h.preset}>
                          {h.short}
                        </th>
                      ))}
                      {anyPublishedGeo && (
                        <>
                          <th scope="col" className="uk-num">Published relative BHC</th>
                          <th scope="col" className="uk-num">Published relative AHC</th>
                        </>
                      )}
                    </tr>
                  </thead>
                  <tbody>
                    {geoRows.map((r) => (
                      <tr key={r.code}>
                        <th scope="row">{codeLabel(r.code)}</th>
                        {OVERVIEW_HEADLINES.map((h) => (
                          <td className="uk-num" key={h.preset}>
                            <CellText cell={r.cells[h.preset]} />
                          </td>
                        ))}
                        {anyPublishedGeo &&
                          ["hbai_relative_bhc", "hbai_relative_ahc"].map((p) => (
                            <td className="uk-num" key={p}>
                              {r.published[p] ? fmtPct(r.published[p].value) : "–"}
                            </td>
                          ))}
                      </tr>
                    ))}
                  </tbody>
                </table>
              </TableWrap>
            }
            about={
              <IconBullets
                items={[
                  {
                    key: "avg",
                    icon: "contextOnly",
                    text: "Model figures are single-year; HBAI publishes nations and regions as three-year averages, so the published values are context rather than a like-for-like comparison",
                  },
                  {
                    key: "wh",
                    icon: "withheld",
                    text: "Withheld cells fall below the disclosure threshold; ≈ marks cells with thin survey support",
                  },
                  {
                    key: "sc",
                    icon: "scotland",
                    text: "The Scottish Government's own child poverty statistics use Scotland's statutory definitions (Targets and reference tab)",
                  },
                ]}
              />
            }
          >
            <BarList
              ariaLabel={`${mShort} rate by ${geoNoun}`}
              rows={geoBars}
              max={maxOf(geoBars)}
              markerLabel="Published, three-year average"
            />
          </ChartCard>
        ) : (
          <EmptyState icon="geography" title="No geographic breakdown in the summary." />
        )}
      </StoryStep>

      {targetItems.length > 0 && (
        <StoryStep
          n={++step}
          kicker="Against targets"
          icon="stepTargets"
          title="Statutory child poverty targets"
          subtitle="Share of children below each line, against the level each Act sets"
          id="uk-ov-targets"
          actions={
            onOpenTab ? (
              <a
                className="uk-btn uk-btn-pill uk-btn-sm uk-ov-more"
                href={tabLink("reference").href}
                onClick={(e) => {
                  if (e?.metaKey || e?.ctrlKey || e?.shiftKey || e?.altKey) return;
                  e?.preventDefault?.();
                  onOpenTab("reference");
                }}
              >
                <span className="uk-btn-label">All targets</span>
                <Icon icon="arrowRight" size="sm" className="uk-btn-icon-right" />
              </a>
            ) : null
          }
        >
          <TargetsSummary items={targetItems} presets={presets} fyLabel={fyLabel} />
        </StoryStep>
      )}

      {alts.length > 0 && (
        <StoryStep
          n={++step}
          kicker="Other lenses"
          icon="stepLenses"
          title="Alternative measures"
          id="uk-ov-alt"
        >
          <p className="uk-ov-alt-lead">
            <StatusChip status="approximation" />
            <span>Each is an approximation of a published measure.</span>
          </p>
          <div className="uk-ov-alt-grid">
            {alts.map((a) => {
              const label = shortMeasureLabel(refData, a.preset) || presetLabel(presets, a.preset);
              return (
                <StatTile
                  key={a.preset}
                  size="sm"
                  icon={presetIcon(a.preset)}
                  label={label}
                  title={presetLabel(presets, a.preset)}
                  value={<CellText cell={a.all} />}
                  sub={hasValue(a.child) ? `Children ${cellText(a.child)}` : "of people"}
                  footer={
                    <>
                      <span className="uk-ov-alt-chips">
                        {a.published ? (
                          <InfoChip icon="published" tip={publishedTip(a.published)}>
                            Published {fmtPct(a.published.value)}
                          </InfoChip>
                        ) : (
                          <StatusChip status="pending" />
                        )}
                        {isFiniteNumber(a.coveredShare) && (
                          <InfoChip
                            icon="coverage"
                            tip="The household types the budget standard prices"
                          >
                            Covers {fmtPct(a.coveredShare * 100)} of people
                          </InfoChip>
                        )}
                      </span>
                      <Button
                        variant="ghost"
                        size="sm"
                        iconRight="arrowRight"
                        aria-label={`Open ${label} in Explore`}
                        onClick={() => onOpenPreset(a.preset)}
                      >
                        Open measure
                      </Button>
                    </>
                  }
                />
              );
            })}
          </div>
          <Disclosure icon="table" title="Show the table and sources">
            <AlternativesTable alts={alts} presets={presets} />
          </Disclosure>
        </StoryStep>
      )}

      {onOpenTab && (
        <StoryStep
          n={++step}
          kicker="Go deeper"
          icon="stepDeeper"
          title="Explore the calculator"
          id="uk-ov-deeper"
        >
          <div className="uk-ov-links">
            {DEEPER_LINKS.map(([id, icon, title, description]) => (
              <LinkCard
                key={id}
                icon={icon}
                title={title}
                description={description}
                cta="Open"
                {...tabLink(id)}
              />
            ))}
          </div>
        </StoryStep>
      )}
    </div>
  );
}
