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
  shortSource,
} from "../ui/index.js";
import { SourceLegend, SourceTag } from "./UkBenchmarkTable.jsx";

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
export function RecordTable({ data, caption, empty, latest = false, exclude, official = false }) {
  let records = collectRecords(data);
  if (exclude) records = records.filter(({ path }) => !exclude(path));
  if (latest) records = latestRecords(records);
  // Pending series get one line under the table; rows with no value at all
  // (such as a block of definitions) are not table rows.
  const pendingRecords = records.filter(({ record }) => isPendingRecord(record));
  records = records.filter(
    ({ record }) => !isPendingRecord(record) && recordValueText(record) !== "–",
  );
  const pendingLine = pendingRecords.length ? (
    <div className="uk-ref-pending-line">
      {pendingRecords.map(({ path, record }, i) => (
        <span key={`${path.join(".")}-${i}`} className="uk-ref-chips">
          <StatusChip status="pending" tip={record.reason || undefined}>
            {`${recordLabel(record, path).replace(/^Pending · /, "")}: not yet available`}
          </StatusChip>
          {recordSource(record) && <SourceChip record={record} label="Source page" />}
        </span>
      ))}
    </div>
  ) : null;
  if (!records.length) {
    if (pendingLine) return <div className="uk-ref-records">{pendingLine}</div>;
    if (typeof empty === "string" && !empty.trim()) return null;
    return (
      <p className="uk-ref-empty">
        <StatusChip status="pending">{empty || "Not in the reference data yet"}</StatusChip>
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
              <th scope="col" className="uk-num">
                {official ? (
                  <SourceTag
                    kind={official === "published" ? "published" : "official"}
                    publisher={sources.map((x) => shortSource(x)).join(", ") || undefined}
                  />
                ) : (
                  "Value"
                )}
              </th>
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
      {pendingLine}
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
  // Rows moved from a published year by CPI are PolicyEngine's, not the
  // publisher's: tag them PolicyEngine and name the year they came from.
  const movedFrom = entries
    .map(([, v]) => /^cpi_moved_from_(\d{4})$/.exec(v?.derived || "")?.[1])
    .find(Boolean);
  const derived = Boolean(movedFrom);
  const baseRow = (type) => (movedFrom ? table[movedFrom]?.[type] : null);
  const publishedName = (type, v) =>
    v?.published_household_type ||
    baseRow(type)?.published_household_type ||
    codeLabel(type);
  // Two family types can share a published name ("1 adult" for a single
  // working-age adult and a single pensioner): fall back to the type then.
  const nameCounts = {};
  for (const [type, v] of entries) {
    const n = publishedName(type, v);
    nameCounts[n] = (nameCounts[n] || 0) + 1;
  }
  const nameOf = (type, v) => {
    const n = publishedName(type, v);
    return nameCounts[n] > 1 ? codeLabel(type) : n;
  };
  const tag = derived ? (
    <SourceTag kind="pe" />
  ) : (
    <SourceTag kind="official" publisher={source ? shortSource(source) : undefined} />
  );
  return (
    <div className="uk-ref-budget">
      <div className="uk-ref-budget-head">
        <span className="uk-ref-budget-caption">
          {caption}, {fiscalYearLabel(y)}
        </span>
        {y !== String(year) && <Chip icon="year">Nearest published year</Chip>}
        <Chip icon="poundWeek">£ per week</Chip>
        {tag}
        {derived && (
          <Chip icon="projection">
            {fiscalYearLabel(movedFrom)} published budget, uprated by CPI
          </Chip>
        )}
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
                <th scope="col" className="uk-num">
                  {tag} £ per week
                </th>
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
          Statutory child poverty targets, the PolicyEngine rate and the
          latest official rate
        </caption>
        <thead>
          <tr>
            <th scope="col">Act and measure</th>
            <th scope="col">Target</th>
            <th scope="col" className="uk-num">
              <SourceTag kind="pe">{fyLabel || "this year"}</SourceTag>
            </th>
            <th scope="col">
              <SourceTag kind="official">latest</SourceTag>
            </th>
            <th scope="col" className="uk-num">PolicyEngine minus target</th>
            <th scope="col">Source</th>
          </tr>
        </thead>
        <tbody>
          {items.map(({ r, v, withheld }) => (
            <tr key={`${r.act}-${r.measure}-${r.stage}`}>
              <th scope="row">
                <span title={r.preset ? presetLabel(presets, r.preset) : undefined}>
                  {targetRowLabel(r)}
                </span>
                {r.note && <span className="uk-hint">{String(r.note).replace(/\.\s*$/, "")}</span>}
              </th>
              <td>
                {v.target !== null ? `Below ${fmtPct(v.target)}` : "Not set"}
                {r.year != null && <span className="uk-hint">by {fiscalYearLabel(r.year)}</span>}
              </td>
              <td className="uk-num">
                {isFiniteNumber(v.model)
                  ? fmtPct(v.model)
                  : withheld
                    ? "Withheld"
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
                    Low-income leg, official: {fmtPct(v.legPublished.value)} (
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
                    <SourceChip record={v.published} prefix="Official: " />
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

function TargetRow({ r, v, withheld, presets, max, projection }) {
  const label = TARGET_MEASURE_LABELS[r.measure] || codeLabel(r.measure);
  const pubName = (rec) => (recordSource(rec) ? shortSource(recordSource(rec)) : undefined);
  const chips = (
    <>
      {isFiniteNumber(v.model) && (
        <SourceTag kind="pe" />
      )}
      <StatusChip status={r.stage === "target" ? "finalTarget" : "interimTarget"}>
        {r.stage === "target" ? undefined : `${codeLabel(r.stage)} target`}
      </StatusChip>
      {r.year != null && <Chip icon="year">by {fiscalYearLabel(r.year)}</Chip>}
      {!r.preset && <StatusChip status="notComputed" tip="Needs panel data" />}
      {withheld && <StatusChip status="withheld" />}
      {r.preset && !withheld && !isFiniteNumber(v.model) && (
        <Chip icon="loading">Loading…</Chip>
      )}
      {!v.comparable && <StatusChip status="legOnly" tip={v.gapText} />}
      {v.published ? (
        v.comparable ? (
          <SourceTag kind="official" publisher={pubName(v.published)}>
            {fmtPct(v.published.value)} ({periodOf(v.published)})
          </SourceTag>
        ) : (
          <>
            <SourceTag kind="official" publisher={pubName(v.published)}>
              {fmtPct(v.published.value)}
            </SourceTag>
            <InfoChip icon="contextOnly" tip={v.publishedNote}>
              Combined measure, context only
            </InfoChip>
          </>
        )
      ) : r.preset ? (
        <StatusChip status={projection ? "noPublished" : "pending"} />
      ) : null}
      {v.legPublished && (
        <SourceTag kind="official" publisher={pubName(v.legPublished)}>
          Low-income leg {fmtPct(v.legPublished.value)} ({periodOf(v.legPublished)})
        </SourceTag>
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
        comparable={v.comparable}
        delta={v.comparable && isFiniteNumber(v.gap) ? v.gap : null}
        deltaText={
          v.comparable && isFiniteNumber(v.gap)
            ? `PolicyEngine ${fmtPp(v.gap)} ${v.gap > 0 ? "above" : v.gap < 0 ? "below" : "at"} the target level`
            : null
        }
        chips={chips}
      />
    </li>
  );
}

/** Rows and their views, computed once per render. */
function targetItems(statutory, presets, resultForPreset, refData, withheldPreset) {
  return statutoryTargetRows(statutory, presets).map((r) => ({
    r,
    v: targetView(r, r.preset ? resultForPreset?.(r.preset) : null, refData),
    withheld: Boolean(r.preset && withheldPreset?.(r.preset)),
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
  withheldPreset,
  refData,
  fyLabel,
  projection = false,
}) {
  const items = targetItems(statutory, presets, resultForPreset, refData, withheldPreset);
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
      <SourceLegend />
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
              {actItems.map(({ r, v, withheld }) => (
                <TargetRow
                  key={`${r.act}-${r.measure}-${r.stage}`}
                  r={r}
                  v={v}
                  withheld={withheld}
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
            <SourceChip key={sourceKey(s)} source={s} prefix="Official rates: " />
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
  withheldPreset,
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

  const items = targetItems(statutory, presets, resultForPreset, refData, withheldPreset);
  const compared = items.filter(({ v }) => v.comparable && isFiniteNumber(v.gap));
  const above = compared.filter(({ v }) => v.gap > 0).length;
  const takeaway = compared.length
    ? `${above} of ${compared.length} comparable targets above the target level, ${fyLabel}`
    : null;
  const definitions = RecordTable({
    data: statutory,
    caption: "Statutory definitions",
    official: true,
    exclude: notTargets,
    empty: " ",
  });

  return (
    <div className="uk-reference uk-story">
      <Card accent className="uk-ref-intro">
        <Takeaway
          chips={
            takeaway ? (
              <>
                <SourceTag kind="pe" />
                {fyLabel ? <Chip icon="year">{fyLabel}</Chip> : null}
              </>
            ) : fyLabel ? (
              <Chip icon="year">{fyLabel}</Chip>
            ) : null
          }
        >
          {takeaway}
        </Takeaway>
        {!takeaway && (
          <h2 className="uk-h2 uk-ref-intro-title">Targets and reference series</h2>
        )}
        <IconBullets
          items={[
            { key: "t", icon: "target", text: "Targets as written in the two Child Poverty Acts" },
            { key: "r", icon: "repealed", text: "UK-wide targets: repealed" },
            { key: "s", icon: "scotland", text: "Scottish targets: in force" },
            { key: "o", icon: "referenceOnly", text: "Series a household survey cannot measure: official figure only" },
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
          <IconBullets
            className="uk-ref-about"
            items={[
              { key: "lines", icon: "published", text: "Statutory lines and official series" },
              { key: "pe", icon: "engineUk", text: `Computable measures: PolicyEngine${fyLabel ? ` ${fyLabel}` : ""} value beside the official one` },
              { key: "alone", icon: "referenceOnly", text: "Not measurable in a household survey: official series alone" },
              { key: "acts", icon: "statutory", text: `Measures and targets: ${Object.values(ACT_LABELS).join(" and ")}` },
              { key: "src", icon: "source", text: "Transcribed from the legislation, each with its source" },
              { key: "col", icon: "children", text: `PolicyEngine column: share of children below the preset's line${fyLabel ? `, ${fyLabel}` : ""}` },
              synthetic ? { key: "syn", icon: "dataSynthetic", text: "PolicyEngine column: synthetic demonstration data" } : null,
              { key: "rep", icon: "repealed", text: "UK-wide targets: repealed, shown for reference" },
              { key: "scot", icon: "scotland", text: "Scottish targets: in force" },
              { key: "leg", icon: "legOnly", text: "Combined low income and material deprivation: PolicyEngine computes the low-income leg only" },
              { key: "items", icon: "withheld", text: "No material deprivation items in the data" },
              { key: "ctx", icon: "contextOnly", text: "Official combined rate: context only, no gap to target" },
            ]}
          />
        </Disclosure>
      </Card>

      <StoryStep
        n={1}
        kicker="Against targets"
        icon="stepTargets"
        title="PolicyEngine against the targets"
        id="uk-ref-step-targets"
      >
        <ChartCard
          id="uk-ref-targets"
          icon="target"
          title="Statutory child poverty targets"
          subtitle={`Share of children below each line, PolicyEngine ${fyLabel || "this year"}`}
          badge={
            synthetic ? (
              <Chip icon="dataSynthetic" tone="safeguard">
                PolicyEngine on synthetic data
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
            withheldPreset={withheldPreset}
            refData={refData}
            fyLabel={fyLabel}
            projection={projection}
          />
          {synthetic && (
            <IconBullets items={[{ key: "same", icon: "dataSynthetic", text: "Synthetic data reuse the same households each year, so relative and absolute rates can be equal" }]} />
          )}
        </ChartCard>
      </StoryStep>

      <StoryStep
        n={2}
        kicker="Other lenses"
        icon="stepLenses"
        title="Reference series"
        subtitle="Official figures PolicyEngine cannot compute or only approximates"
        id="uk-ref-step-series"
      >
        <ChartCard
          id="uk-ref-depr"
          icon="deprivation"
          title="Material deprivation and persistent low income"
          subtitle="Official only: no deprivation items or panel in the data"
          badge={<StatusChip status="referenceOnly" />}
          watermark={false}
          about={
            <IconBullets
              items={[
                { key: "items", icon: "withheld", text: "Microcosm UK: no deprivation items, no panel dimension" },
                { key: "shown", icon: "published", text: "Official series shown, not computed by PolicyEngine" },
              ]}
            />
          }
          aboutTitle="About this series"
        >
          <RecordTable
            latest
            data={refData?.deprivation_and_persistence ?? bench.deprivation_and_persistence}
            caption="Material deprivation and persistent low income" official
          />
        </ChartCard>

        <ChartCard
          id="uk-ref-fuel"
          icon="fuelPoverty"
          title="Fuel poverty"
          subtitle="Each nation publishes its own definition"
          badge={<StatusChip status="referenceOnly" />}
          watermark={false}
          about={
            <IconBullets
              items={[
                { key: "costs", icon: "published", text: "Official measures: required fuel costs from a housing survey" },
                { key: "epc", icon: "households", text: "LILEE also needs a Fuel Poverty Energy Efficiency Rating (FPEER) of band D or below" },
                { key: "leg", icon: "approximation", text: "PolicyEngine (approximation): LILEE low-income leg only" },
                { key: "burden", icon: "approximation", text: "PolicyEngine (approximation): energy-spending burden" },
                { key: "nation", icon: "nation", text: "Each nation's official figure: its own definition" },
              ]}
            />
          }
          aboutTitle="About this series"
        >
          <RecordTable
            latest
            data={refData?.fuel_poverty ?? bench.fuel_poverty}
            caption="Fuel poverty" official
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
            <RecordTable latest data={refData?.mis} caption="Minimum Income Standard" official="published" />
          )}
        </ChartCard>

        <ChartCard
          id="uk-ref-dest"
          icon="destitution"
          title="Destitution income thresholds"
          subtitle="Income criterion only"
          badge={<StatusChip status="approximation" tip="Income criterion only" />}
          watermark={false}
          about={
            <IconBullets
              items={[
                { key: "inc", icon: "approximation", text: "PolicyEngine destitution preset: income criterion only" },
                { key: "ess", icon: "withheld", text: "Lacking essentials: not observed in a household survey" },
              ]}
            />
          }
          aboutTitle="About this series"
        >
          {BudgetTable({
            table: destTable,
            year,
            caption: "Destitution income thresholds",
          }) || <RecordTable latest data={refData?.destitution} caption="Destitution" official="published" />}
        </ChartCard>

        <ChartCard
          id="uk-ref-smc"
          icon="smc"
          title="Social Metrics Commission"
          subtitle="The Commission's own estimates (not official statistics) beside the PolicyEngine SMC-style preset"
          badge={
            <StatusChip
              status="approximation"
              tip="PolicyEngine's SMC-style preset approximates the SMC measure"
            />
          }
          watermark={false}
        >
          <RecordTable
            latest
            data={refData?.smc ?? bench.smc}
            caption="Social Metrics Commission" official="published"
          />
        </ChartCard>
      </StoryStep>
    </div>
  );
}
