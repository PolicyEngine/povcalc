import React from "react";
import {
  ACT_LABELS,
  TARGET_MEASURES,
  TARGET_MEASURE_LABELS,
  statutoryTargetRows,
  targetRowLabel,
  targetView,
} from "../lib/ukTargets.js";
import {
  codeLabel,
  collectRecords,
  fiscalYearLabel,
  fmtPct,
  fmtPounds,
  fmtPp,
  isFiniteNumber,
  isPendingRecord,
  latestRecords,
  presetLabel,
  recordLabel,
  recordSource,
  recordValueText,
} from "./ukData.jsx";
import {
  BarList,
  Card,
  ChartCard,
  Chip,
  Disclosure,
  Icon,
  IconBullets,
  InfoChip,
  ProgressToTarget,
  SourceChip,
  StatusChip,
  StoryStep,
  TableWrap,
  Takeaway,
  codeIcon,
  hasContent,
} from "../ui/index.js";

const sourceKey = (s) => (s ? `${s.title || ""}|${s.url || ""}` : "");

/** Distinct sources, in first-seen order. */
function distinctSources(list) {
  const seen = new Map();
  for (const s of list) {
    if (s && (s.title || s.url) && !seen.has(sourceKey(s))) seen.set(sourceKey(s), s);
  }
  return [...seen.values()];
}

/**
 * Every sourced record under ``data`` as a table: what it is, its value,
 * its period and, when the records cite more than one, its source. A
 * single shared source is stated once under the table. With ``latest``
 * only the most recent year of each series is listed.
 */
export function RecordTable({ data, caption, empty, latest = false, exclude }) {
  let records = collectRecords(data);
  if (exclude) records = records.filter(({ path }) => !exclude(path));
  if (latest) records = latestRecords(records);
  if (!records.length) {
    if (typeof empty === "string" && !empty.trim()) return null;
    return (
      <p className="uk-ref-empty">
        <StatusChip status="pending">{empty || "Not in the reference data yet."}</StatusChip>
      </p>
    );
  }
  // Pending records carry placeholder sources; they do not count here.
  const sources = distinctSources(
    records
      .filter(({ record }) => !isPendingRecord(record))
      .map(({ record }) => recordSource(record)),
  );
  const perRow = sources.length > 1;
  const anyMissing = records.some(
    ({ record }) => !isPendingRecord(record) && !recordSource(record),
  );
  const missing = (record) => !isPendingRecord(record) && !recordSource(record);
  return (
    <div className="uk-ref-records">
      <TableWrap>
        <table className="clean-table uk-table uk-records">
          <caption className="uk-visually-hidden">{caption}</caption>
          <thead>
            <tr>
              <th scope="col">Item</th>
              <th scope="col" className="uk-num">Value</th>
              <th scope="col">Period</th>
              {perRow && <th scope="col">Source</th>}
            </tr>
          </thead>
          <tbody>
            {records.map(({ path, record, count }, i) => {
              const pending = isPendingRecord(record);
              const note = record.note || record.evidence;
              return (
                <tr key={`${path.join(".")}-${i}`} className={pending ? "uk-pending" : undefined}>
                  <th scope="row">
                    <span className="uk-ref-item">{recordLabel(record, path)}</span>
                    {(pending || record.differently_defined || note ||
                      (!perRow && anyMissing && missing(record))) && (
                      <span className="uk-ref-chips">
                        {pending && (
                          <StatusChip status="pending" tip={record.reason || undefined} />
                        )}
                        {pending && recordSource(record) && (
                          <SourceChip record={record} label="Source page" />
                        )}
                        {record.differently_defined && (
                          <StatusChip status="differentlyDefined" />
                        )}
                        {note && (
                          <InfoChip icon="about" tip={note}>
                            Note
                          </InfoChip>
                        )}
                        {!perRow && anyMissing && missing(record) && (
                          <Chip icon="source" className="uk-ref-nosource">
                            No source recorded
                          </Chip>
                        )}
                      </span>
                    )}
                  </th>
                  <td className="uk-num">{recordValueText(record)}</td>
                  <td className="uk-ref-period">
                    {record.period ?? record.year ?? ""}
                    {count > 1 && (
                      <span className="uk-hint">latest of {count} years</span>
                    )}
                  </td>
                  {perRow && (
                    <td>
                      {pending ? null : recordSource(record) ? (
                        <SourceChip record={record} />
                      ) : (
                        <Chip icon="source" className="uk-ref-nosource">
                          No source recorded
                        </Chip>
                      )}
                    </td>
                  )}
                </tr>
              );
            })}
          </tbody>
        </table>
      </TableWrap>
      {!perRow && sources.length === 1 && (
        <p className="uk-ref-source-once">
          <SourceChip source={sources[0]} prefix="Source: " />
        </p>
      )}
    </div>
  );
}

/**
 * Weekly budgets by family type for the year nearest ``year``: a bar per
 * family type, the source once, and the plain table behind a disclosure.
 * Returns null when there is nothing to show (callers fall back with ||).
 */
export function BudgetTable({ table, year, caption }) {
  const years = Object.keys(table || {})
    .filter((y) => /^\d+$/.test(y))
    .sort();
  if (!years.length) return null;
  const y = years.includes(String(year))
    ? String(year)
    : years.filter((x) => Number(x) <= Number(year)).at(-1) || years[0];
  const value = (v) => (isFiniteNumber(v) ? v : v?.value);
  const entries = Object.entries(table[y] || {}).filter(([, v]) =>
    isFiniteNumber(value(v)),
  );
  if (!entries.length) return null;
  const source =
    entries.map(([, v]) => recordSource(v)).find(Boolean) ||
    recordSource(table);
  const nameOf = (type, v) => v?.published_household_type || codeLabel(type);
  return (
    <div className="uk-ref-budget">
      <div className="uk-ref-budget-head">
        <span className="uk-ref-budget-caption">
          {caption}, {fiscalYearLabel(y)}
        </span>
        {y !== String(year) && <Chip icon="year">Nearest published year</Chip>}
        <Chip icon="poundWeek">£ per week</Chip>
      </div>
      <BarList
        ariaLabel={`${caption}, ${fiscalYearLabel(y)}`}
        rows={entries.map(([type, v]) => ({
          key: type,
          label: nameOf(type, v),
          icon: codeIcon(type),
          value: value(v),
          valueText: fmtPounds(value(v)),
        }))}
      />
      {source && (
        <p className="uk-ref-source-once">
          <SourceChip source={source} prefix="Source: " />
        </p>
      )}
      <Disclosure icon="showTable" title="Show the table" className="uk-ref-budget-table">
        <TableWrap>
          <table className="clean-table uk-table">
            <caption className="uk-visually-hidden">
              {caption}, {fiscalYearLabel(y)}
              {y !== String(year) ? " (nearest published year)" : ""}
            </caption>
            <thead>
              <tr>
                <th scope="col">Family type</th>
                <th scope="col" className="uk-num">£ per week</th>
              </tr>
            </thead>
            <tbody>
              {entries.map(([type, v]) => (
                <tr key={type}>
                  <th scope="row">{nameOf(type, v)}</th>
                  <td className="uk-num">{fmtPounds(value(v))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableWrap>
      </Disclosure>
    </div>
  );
}

export { statutoryTargetRows } from "../lib/ukTargets.js";

const ACT_ICONS = { cpa2010: "statutory", scotland2017: "scotland" };
const MEASURE_ICONS = {
  relative: "relative",
  absolute: "absolute",
  combined_low_income_and_material_deprivation: "deprivation",
  persistent: "persistence",
};

function periodOf(rec) {
  return rec?.period || (rec?.year != null ? fiscalYearLabel(rec.year) : "");
}

/** The six-column table, kept whole behind "Show the table". */
function TargetsFullTable({ items, presets, fyLabel }) {
  return (
    <TableWrap>
      <table className="clean-table uk-table uk-targets">
        <caption className="uk-visually-hidden">
          Statutory child poverty targets, the model's current rate and the
          latest published rate
        </caption>
        <thead>
          <tr>
            <th scope="col">Act and measure</th>
            <th scope="col">Target</th>
            <th scope="col" className="uk-num">Model, {fyLabel || "this year"}</th>
            <th scope="col">Latest published</th>
            <th scope="col" className="uk-num">Model gap to target</th>
            <th scope="col">Source</th>
          </tr>
        </thead>
        <tbody>
          {items.map(({ r, v }) => (
            <tr key={`${r.act}-${r.measure}-${r.stage}`}>
              <th scope="row">
                <span title={r.preset ? presetLabel(presets, r.preset) : undefined}>
                  {targetRowLabel(r)}
                </span>
                {r.note && <span className="uk-hint">{r.note}</span>}
              </th>
              <td>
                {v.target !== null ? `Below ${fmtPct(v.target)}` : "Not set"}
                {r.year != null && <span className="uk-hint">by {fiscalYearLabel(r.year)}</span>}
              </td>
              <td className="uk-num">
                {isFiniteNumber(v.model)
                  ? fmtPct(v.model)
                  : r.preset
                    ? "Loading…"
                    : "Not computed (needs panel data)"}
                {v.modelNote && isFiniteNumber(v.model) && (
                  <span className="uk-hint">{v.modelNote}</span>
                )}
              </td>
              <td>
                {v.published ? (
                  <>
                    {fmtPct(v.published.value)}{" "}
                    <span className="uk-hint-inline">({periodOf(v.published)})</span>
                    {v.publishedNote && <span className="uk-hint">{v.publishedNote}</span>}
                  </>
                ) : (
                  <span className="uk-muted">Not pinned</span>
                )}
                {v.legPublished && (
                  <span className="uk-hint">
                    Low-income leg published: {fmtPct(v.legPublished.value)} (
                    {periodOf(v.legPublished)})
                  </span>
                )}
              </td>
              <td className="uk-num">
                {v.comparable ? (
                  isFiniteNumber(v.gap) ? fmtPp(v.gap) : "–"
                ) : (
                  <span className="uk-muted">{v.gapText}</span>
                )}
              </td>
              <td>
                <SourceChip source={r.source} />
                {v.published && recordSource(v.published) && (
                  <span className="uk-hint">
                    <SourceChip record={v.published} prefix="Published: " />
                  </span>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableWrap>
  );
}

function TargetRow({ r, v, presets, max, projection }) {
  const label = TARGET_MEASURE_LABELS[r.measure] || codeLabel(r.measure);
  const chips = (
    <>
      <StatusChip status={r.stage === "target" ? "finalTarget" : "interimTarget"}>
        {r.stage === "target" ? undefined : `${codeLabel(r.stage)} target`}
      </StatusChip>
      {r.year != null && <Chip icon="year">by {fiscalYearLabel(r.year)}</Chip>}
      {!r.preset && <StatusChip status="notComputed" tip="Needs panel data" />}
      {r.preset && !isFiniteNumber(v.model) && (
        <Chip icon="loading">Loading…</Chip>
      )}
      {!v.comparable && <StatusChip status="legOnly" tip={v.gapText} />}
      {v.published ? (
        v.comparable ? (
          <Chip icon="published">
            Published {fmtPct(v.published.value)} ({periodOf(v.published)})
          </Chip>
        ) : (
          <InfoChip icon="published" tip={v.publishedNote}>
            Combined measure {fmtPct(v.published.value)}, context only
          </InfoChip>
        )
      ) : r.preset ? (
        <StatusChip status={projection ? "noPublished" : "pending"} />
      ) : null}
      {v.legPublished && (
        <Chip icon="published">
          Low-income leg published {fmtPct(v.legPublished.value)} ({periodOf(v.legPublished)})
        </Chip>
      )}
      {r.note && (
        <InfoChip icon="about" tip={r.note}>
          Note
        </InfoChip>
      )}
    </>
  );
  return (
    <li className="uk-ref-target">
      <ProgressToTarget
        label={label}
        icon={MEASURE_ICONS[r.measure] || "measure"}
        title={r.preset ? presetLabel(presets, r.preset) : targetRowLabel(r)}
        value={v.model}
        valueText={fmtPct(v.model)}
        target={v.target}
        targetText={v.target !== null ? fmtPct(v.target) : null}
        max={max}
        delta={v.comparable && isFiniteNumber(v.gap) ? v.gap : null}
        deltaText={
          v.comparable && isFiniteNumber(v.gap)
            ? `${fmtPp(v.gap)} ${v.gap > 0 ? "above" : v.gap < 0 ? "below" : "at"} the target level`
            : null
        }
        chips={chips}
      />
    </li>
  );
}

/** Rows and their views, computed once per render. */
function targetItems(statutory, presets, resultForPreset, refData) {
  return statutoryTargetRows(statutory, presets).map((r) => ({
    r,
    v: targetView(r, r.preset ? resultForPreset?.(r.preset) : null, refData),
  }));
}

/**
 * Statutory targets beside the model's rate and the latest published one,
 * grouped by Act with the Act's source once. Combined low income and
 * material deprivation targets show the model's low-income leg and the
 * published combined rate as context, never a gap. The full table sits
 * behind "Show the table".
 */
export function StatutoryTargets({
  statutory,
  presets,
  resultForPreset,
  refData,
  fyLabel,
  projection = false,
}) {
  const items = targetItems(statutory, presets, resultForPreset, refData);
  if (!items.length) {
    return (
      <p className="uk-ref-empty">
        <StatusChip status="pending">Not in the reference data yet</StatusChip>
      </p>
    );
  }
  const values = items.flatMap(({ v }) => [v.model, v.target]).filter(isFiniteNumber);
  const max = values.length ? Math.max(...values) : null;
  const acts = [...new Set(items.map(({ r }) => r.act))];
  const published = distinctSources(
    items.map(({ v }) => (v.published ? recordSource(v.published) : null)),
  );
  return (
    <div className="uk-ref-targets">
      {acts.map((act) => {
        const actItems = items.filter(({ r }) => r.act === act);
        const repealed = actItems.some(({ r }) => r.repealed);
        const sources = distinctSources(actItems.map(({ r }) => r.source));
        const headId = `uk-ref-act-${act}`;
        return (
          <section key={act} className="uk-ref-act" aria-labelledby={headId}>
            <header className="uk-ref-act-head">
              <Icon icon={ACT_ICONS[act] || "statutory"} size="md" className="uk-ref-act-icon" />
              <h3 id={headId} className="uk-ref-act-title">
                {ACT_LABELS[act] || codeLabel(act)}
              </h3>
              <StatusChip status={repealed ? "repealed" : "inForce"} />
              <span className="uk-ref-act-sources">
                {sources.map((s) => (
                  <SourceChip key={sourceKey(s)} source={s} />
                ))}
              </span>
            </header>
            <ul className="uk-ref-target-list">
              {actItems.map(({ r, v }) => (
                <TargetRow
                  key={`${r.act}-${r.measure}-${r.stage}`}
                  r={r}
                  v={v}
                  presets={presets}
                  max={max}
                  projection={projection}
                />
              ))}
            </ul>
          </section>
        );
      })}
      {published.length > 0 && (
        <p className="uk-ref-source-once">
          {published.map((s) => (
            <SourceChip key={sourceKey(s)} source={s} prefix="Published rates: " />
          ))}
        </p>
      )}
      <Disclosure icon="showTable" title="Show the table" className="uk-ref-targets-table">
        <TargetsFullTable items={items} presets={presets} fyLabel={fyLabel} />
      </Disclosure>
    </div>
  );
}

const SECTIONS = [
  { id: "uk-ref-targets", icon: "target", label: "Targets" },
  { id: "uk-ref-depr", icon: "deprivation", label: "Deprivation" },
  { id: "uk-ref-fuel", icon: "fuelPoverty", label: "Fuel poverty" },
  { id: "uk-ref-mis", icon: "mis", label: "Minimum Income Standard" },
  { id: "uk-ref-dest", icon: "destitution", label: "Destitution" },
  { id: "uk-ref-smc", icon: "smc", label: "Social Metrics Commission" },
];

/**
 * The Targets and reference tab: statutory child poverty targets beside
 * the model's current rate, and the reference-only series (material
 * deprivation, persistent low income, fuel poverty), the budget standards
 * and the SMC comparators, each with its source.
 */
export function UkReference({
  refData,
  year,
  fyLabel,
  presets,
  resultForPreset,
  synthetic,
  projection = false,
}) {
  const bench = refData?.benchmarks || {};
  const budgets = refData?.budgets || {};
  const statutory = refData?.statutory_targets;
  const notTargets = (path) =>
    TARGET_MEASURES.includes(path[1]) || path[1] === "targets";
  const misTable = budgets.mis || refData?.mis?.budgets;
  const destTable = budgets.destitution || refData?.destitution?.thresholds;

  const items = targetItems(statutory, presets, resultForPreset, refData);
  const compared = items.filter(({ v }) => v.comparable && isFiniteNumber(v.gap));
  const above = compared.filter(({ v }) => v.gap > 0).length;
  const takeaway = compared.length
    ? `${above} of ${compared.length} targets that the model can compare are above the target level in ${fyLabel}.`
    : null;
  const definitions = RecordTable({
    data: statutory,
    caption: "Statutory definitions",
    exclude: notTargets,
    empty: " ",
  });

  return (
    <div className="uk-reference uk-story">
      <Card accent className="uk-ref-intro">
        <Takeaway chips={fyLabel ? <Chip icon="year">{fyLabel}</Chip> : null}>
          {takeaway}
        </Takeaway>
        {!takeaway && (
          <h2 className="uk-h2 uk-ref-intro-title">Targets and reference series</h2>
        )}
        <IconBullets
          items={[
            { key: "t", icon: "target", text: "Targets as written in the two Child Poverty Acts" },
            { key: "r", icon: "repealed", text: "The UK-wide targets are repealed; the Scottish targets are in force" },
            { key: "o", icon: "referenceOnly", text: "Series a household survey cannot measure are shown as published" },
          ]}
        />
        <nav aria-label="On this page" className="uk-ref-toc">
          {SECTIONS.map((s) => (
            <a key={s.id} className="uk-chip uk-chip-link" href={`#${s.id}`}>
              <Icon icon={s.icon} size="xs" />
              <span className="uk-chip-text">{s.label}</span>
            </a>
          ))}
        </nav>
        <Disclosure compact icon="about" title="About this page">
          <div className="uk-ref-about">
            <p>
              Statutory lines and published series. Where the model computes
              a measure, its {fyLabel} value sits beside the published one;
              where a household survey cannot measure it, the published
              series is shown alone.
            </p>
            <p>
              The measures and targets of the Child Poverty Act 2010 and the
              Child Poverty (Scotland) Act 2017 as transcribed from the
              legislation, each with its source. The model column is the
              share of children below the preset's line in {fyLabel}
              {synthetic ? ", computed on synthetic demonstration data" : ""}.
              The UK-wide targets have been repealed and are shown for
              reference; the Scottish targets are in force. For the combined
              low income and material deprivation measures the model computes
              only the low-income leg, because the data hold no material
              deprivation items: the published combined rate is shown as
              context and no gap to the target is reported.
            </p>
          </div>
        </Disclosure>
      </Card>

      <StoryStep
        n={1}
        kicker="Against targets"
        icon="stepTargets"
        title="Where the model stands against the targets"
        id="uk-ref-step-targets"
      >
        <ChartCard
          id="uk-ref-targets"
          icon="target"
          title="Statutory child poverty targets"
          subtitle={`Share of children below each line, model ${fyLabel || "this year"}`}
          badge={
            synthetic ? (
              <Chip icon="dataSynthetic" tone="safeguard">
                Model on synthetic data
              </Chip>
            ) : null
          }
          watermark={false}
          notes={
            hasContent(definitions) ? (
              <Disclosure icon="statutory" title="Statutory definitions">
                {definitions}
              </Disclosure>
            ) : null
          }
        >
          <StatutoryTargets
            statutory={statutory}
            presets={presets}
            resultForPreset={resultForPreset}
            refData={refData}
            fyLabel={fyLabel}
            projection={projection}
          />
        </ChartCard>
      </StoryStep>

      <StoryStep
        n={2}
        kicker="Other lenses"
        icon="stepLenses"
        title="Reference series"
        subtitle="Published figures the model cannot compute, or only approximates"
        id="uk-ref-step-series"
      >
        <ChartCard
          id="uk-ref-depr"
          icon="deprivation"
          title="Material deprivation and persistent low income"
          subtitle="Published only: the data hold no deprivation items or panel"
          badge={<StatusChip status="referenceOnly" />}
          watermark={false}
          about="Microcosm UK holds no deprivation items and no panel dimension, so these published series are shown, not computed."
          aboutTitle="About this series"
        >
          <RecordTable
            latest
            data={refData?.deprivation_and_persistence ?? bench.deprivation_and_persistence}
            caption="Material deprivation and persistent low income"
          />
        </ChartCard>

        <ChartCard
          id="uk-ref-fuel"
          icon="fuelPoverty"
          title="Fuel poverty"
          subtitle="Each nation publishes its own definition"
          badge={<StatusChip status="referenceOnly" />}
          watermark={false}
          about="The official measures use required fuel costs from a housing survey (and, for LILEE, the EPC band). The app computes only the LILEE low-income leg and an energy-spending burden, each labelled an approximation; each nation's published figure uses its own definition."
          aboutTitle="About this series"
        >
          <RecordTable
            latest
            data={refData?.fuel_poverty ?? bench.fuel_poverty}
            caption="Fuel poverty"
          />
        </ChartCard>

        <ChartCard
          id="uk-ref-mis"
          icon="mis"
          title="Minimum Income Standard"
          subtitle="Weekly budgets by family type"
          badge={
            <StatusChip
              status="approximation"
              tip="MIS comparisons cover only the household types MIS prices"
            />
          }
          watermark={false}
        >
          {BudgetTable({ table: misTable, year, caption: "MIS weekly budgets" }) || (
            <RecordTable latest data={refData?.mis} caption="Minimum Income Standard" />
          )}
        </ChartCard>

        <ChartCard
          id="uk-ref-dest"
          icon="destitution"
          title="Destitution income thresholds"
          subtitle="Income criterion only"
          badge={<StatusChip status="approximation" tip="Income criterion only" />}
          watermark={false}
          about="The destitution preset applies the income criterion only; lacking essentials is not observed in a household survey."
          aboutTitle="About this series"
        >
          {BudgetTable({
            table: destTable,
            year,
            caption: "Destitution income thresholds",
          }) || <RecordTable latest data={refData?.destitution} caption="Destitution" />}
        </ChartCard>

        <ChartCard
          id="uk-ref-smc"
          icon="smc"
          title="Social Metrics Commission"
          subtitle="Published SMC figures beside the SMC-style preset"
          badge={
            <StatusChip
              status="approximation"
              tip="The SMC-style preset approximates the SMC measure"
            />
          }
          watermark={false}
        >
          <RecordTable
            latest
            data={refData?.smc ?? bench.smc}
            caption="Social Metrics Commission"
          />
        </ChartCard>
      </StoryStep>
    </div>
  );
}
