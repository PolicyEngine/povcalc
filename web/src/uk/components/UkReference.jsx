import React from "react";
import { ApproxBadge, SourceLink } from "./UkHeadline.jsx";
import {
  TARGET_MEASURES,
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

/**
 * Every sourced record under ``data`` as a table: what it is, its value,
 * its period and its source link. With ``latest`` only the most recent
 * year of each series is listed.
 */
export function RecordTable({ data, caption, empty, latest = false, exclude }) {
  let records = collectRecords(data);
  if (exclude) records = records.filter(({ path }) => !exclude(path));
  if (latest) records = latestRecords(records);
  if (!records.length) {
    return <p className="uk-muted">{empty || "Not in the reference data yet."}</p>;
  }
  return (
    <div className="table-scroll">
      <table className="clean-table uk-records">
        <caption className="uk-visually-hidden">{caption}</caption>
        <thead>
          <tr>
            <th scope="col">Item</th>
            <th scope="col">Value</th>
            <th scope="col">Period</th>
            <th scope="col">Source</th>
          </tr>
        </thead>
        <tbody>
          {records.map(({ path, record, count }, i) => {
            const pending = isPendingRecord(record);
            return (
              <tr key={`${path.join(".")}-${i}`} className={pending ? "uk-pending" : ""}>
                <th scope="row">
                  {recordLabel(record, path)}
                  {record.differently_defined && (
                    <span className="uk-badge">Differently defined</span>
                  )}
                  {(record.note || record.evidence) && (
                    <div className="uk-hint">{record.note || record.evidence}</div>
                  )}
                  {count > 1 && (
                    <div className="uk-hint">
                      Latest of {count} published years.
                    </div>
                  )}
                </th>
                <td>{recordValueText(record)}</td>
                <td>{record.period ?? record.year ?? ""}</td>
                <td>
                  {recordSource(record) ? (
                    <SourceLink record={record} prefix="" />
                  ) : (
                    <span className="uk-muted">No source recorded</span>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/** Weekly budgets by family type for the year nearest ``year``. */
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
  return (
    <div className="table-scroll">
      <table className="clean-table">
        <caption className="uk-caption">
          {caption}, {fiscalYearLabel(y)}
          {y !== String(year) ? " (nearest published year)" : ""}
        </caption>
        <thead>
          <tr>
            <th scope="col">Family type</th>
            <th scope="col">£ per week</th>
          </tr>
        </thead>
        <tbody>
          {entries.map(([type, v]) => (
            <tr key={type}>
              <th scope="row">
                {v?.published_household_type || codeLabel(type)}
              </th>
              <td>{fmtPounds(value(v))}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {source && (
        <p className="pov-pumf-note">
          <SourceLink source={source} />
        </p>
      )}
    </div>
  );
}

export { statutoryTargetRows } from "../lib/ukTargets.js";

/**
 * Statutory targets beside the model's rate and the latest published one.
 * Combined low income and material deprivation targets show the model's
 * low-income leg and the published combined rate as context, never a gap.
 */
export function StatutoryTargets({ statutory, presets, resultForPreset, refData, fyLabel }) {
  const rows = statutoryTargetRows(statutory, presets);
  if (!rows.length) {
    return <p className="uk-muted">Not in the reference data yet.</p>;
  }
  return (
    <div className="table-scroll">
      <table className="clean-table uk-targets">
        <caption className="uk-visually-hidden">
          Statutory child poverty targets, the model's current rate and the
          latest published rate
        </caption>
        <thead>
          <tr>
            <th scope="col">Act and measure</th>
            <th scope="col">Target</th>
            <th scope="col">Model, {fyLabel || "this year"}</th>
            <th scope="col">Latest published</th>
            <th scope="col">Model gap to target</th>
            <th scope="col">Source</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => {
            const result = r.preset ? resultForPreset?.(r.preset) : null;
            const v = targetView(r, result, refData);
            return (
              <tr key={`${r.act}-${r.measure}-${r.stage}`}>
                <th scope="row">
                  {targetRowLabel(r)}{" "}
                  {r.stage !== "target" && (
                    <span className="uk-badge">{codeLabel(r.stage)} target</span>
                  )}{" "}
                  {r.repealed && <span className="uk-badge">Repealed</span>}
                  {r.preset && (
                    <div className="uk-hint">Preset: {presetLabel(presets, r.preset)}</div>
                  )}
                  {r.note && <div className="uk-hint">{r.note}</div>}
                </th>
                <td>
                  {v.target !== null ? `Below ${fmtPct(v.target)}` : "Not set"}
                  {r.year != null && (
                    <div className="uk-hint">by {fiscalYearLabel(r.year)}</div>
                  )}
                </td>
                <td>
                  {isFiniteNumber(v.model)
                    ? fmtPct(v.model)
                    : r.preset
                      ? "Loading…"
                      : "Not computed (needs panel data)"}
                  {v.modelNote && isFiniteNumber(v.model) && (
                    <div className="uk-hint">{v.modelNote}</div>
                  )}
                </td>
                <td>
                  {v.published ? (
                    <>
                      {fmtPct(v.published.value)}{" "}
                      <span className="uk-hint-inline">
                        ({v.published.period || fiscalYearLabel(v.published.year)})
                      </span>
                      {v.publishedNote && <div className="uk-hint">{v.publishedNote}</div>}
                    </>
                  ) : (
                    <span className="uk-muted">Not pinned</span>
                  )}
                  {v.legPublished && (
                    <div className="uk-hint">
                      Low-income leg published: {fmtPct(v.legPublished.value)} (
                      {v.legPublished.period || fiscalYearLabel(v.legPublished.year)})
                    </div>
                  )}
                </td>
                <td>
                  {v.comparable ? (
                    isFiniteNumber(v.gap) ? fmtPp(v.gap) : "–"
                  ) : (
                    <span className="uk-muted">{v.gapText}</span>
                  )}
                </td>
                <td>
                  <SourceLink source={r.source} prefix="" />
                  {v.published && recordSource(v.published) && (
                    <div className="uk-hint">
                      <SourceLink record={v.published} prefix="Published: " />
                    </div>
                  )}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

/**
 * The Targets and reference tab: statutory child poverty targets beside
 * the model's current rate, and the reference-only series (material
 * deprivation, persistent low income, fuel poverty), the budget standards
 * and the SMC comparators, each with its source.
 */
export function UkReference({ refData, year, fyLabel, presets, resultForPreset, synthetic }) {
  const bench = refData?.benchmarks || {};
  const budgets = refData?.budgets || {};
  const statutory = refData?.statutory_targets;
  const notTargets = (path) =>
    TARGET_MEASURES.includes(path[1]) || path[1] === "targets";
  const misTable = budgets.mis || refData?.mis?.budgets;
  const destTable = budgets.destitution || refData?.destitution?.thresholds;
  return (
    <div className="uk-reference">
      <h2 className="uk-h2">Targets and reference series</h2>
      <p className="chart-sub">
        Statutory lines and published series. Where the model computes a
        measure, its {fyLabel} value sits beside the published one; where a
        household survey cannot measure it, the published series is shown
        alone.
      </p>

      <section className="chart-block" aria-labelledby="uk-ref-targets">
        <h3 id="uk-ref-targets" className="uk-h3">
          Statutory child poverty targets
        </h3>
        <p className="chart-sub">
          The measures and targets of the Child Poverty Act 2010 and the
          Child Poverty (Scotland) Act 2017 as transcribed from the
          legislation, each with its source. The model column is the share of
          children below the preset's line in {fyLabel}
          {synthetic ? ", computed on synthetic demonstration data" : ""}.
          The UK-wide targets have been repealed and are shown for reference;
          the Scottish targets are in force. For the combined low income and
          material deprivation measures the model computes only the
          low-income leg, because the data hold no material deprivation
          items: the published combined rate is shown as context and no gap
          to the target is reported.
        </p>
        <StatutoryTargets
          statutory={statutory}
          presets={presets}
          resultForPreset={resultForPreset}
          refData={refData}
          fyLabel={fyLabel}
        />
        <RecordTable
          data={statutory}
          caption="Statutory definitions"
          exclude={notTargets}
          empty=" "
        />
      </section>

      <section className="chart-block" aria-labelledby="uk-ref-depr">
        <h3 id="uk-ref-depr" className="uk-h3">
          Material deprivation and persistent low income{" "}
          <span className="uk-badge">Reference only</span>
        </h3>
        <p className="chart-sub">
          Microcosm UK holds no deprivation items and no panel dimension, so
          these published series are shown, not computed.
        </p>
        <RecordTable
          latest
          data={refData?.deprivation_and_persistence ?? bench.deprivation_and_persistence}
          caption="Material deprivation and persistent low income"
        />
      </section>

      <section className="chart-block" aria-labelledby="uk-ref-fuel">
        <h3 id="uk-ref-fuel" className="uk-h3">
          Fuel poverty <span className="uk-badge">Reference only</span>
        </h3>
        <p className="chart-sub">
          The official measures use required fuel costs from a housing survey
          (and, for LILEE, the EPC band). The app computes only the LILEE
          low-income leg and an energy-spending burden, each labelled an
          approximation; each nation's published figure uses its own
          definition.
        </p>
        <RecordTable
          latest
          data={refData?.fuel_poverty ?? bench.fuel_poverty}
          caption="Fuel poverty"
        />
      </section>

      <section className="chart-block" aria-labelledby="uk-ref-mis">
        <h3 id="uk-ref-mis" className="uk-h3">
          Minimum Income Standard{" "}
          <ApproxBadge reason="MIS comparisons cover only the household types MIS prices" />
        </h3>
        {BudgetTable({ table: misTable, year, caption: "MIS weekly budgets" }) || (
          <RecordTable latest data={refData?.mis} caption="Minimum Income Standard" />
        )}
      </section>

      <section className="chart-block" aria-labelledby="uk-ref-dest">
        <h3 id="uk-ref-dest" className="uk-h3">
          Destitution income thresholds{" "}
          <ApproxBadge reason="Income criterion only" />
        </h3>
        <p className="chart-sub">
          The destitution preset applies the income criterion only; lacking
          essentials is not observed in a household survey.
        </p>
        {BudgetTable({
          table: destTable,
          year,
          caption: "Destitution income thresholds",
        }) || <RecordTable latest data={refData?.destitution} caption="Destitution" />}
      </section>

      <section className="chart-block" aria-labelledby="uk-ref-smc">
        <h3 id="uk-ref-smc" className="uk-h3">
          Social Metrics Commission{" "}
          <ApproxBadge reason="The SMC-style preset approximates the SMC measure" />
        </h3>
        <RecordTable
          latest
          data={refData?.smc ?? bench.smc}
          caption="Social Metrics Commission"
        />
      </section>
    </div>
  );
}
