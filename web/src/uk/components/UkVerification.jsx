import React from "react";
import { UkBenchmarkTable } from "./UkBenchmarkTable.jsx";
import { reviewThresholds } from "../lib/ukBenchmarks.js";
import {
  auditPasses,
  auditSections,
  fmtNumber,
  gateRows,
} from "../lib/ukDisplay.js";

function KeyValueTable({ rows, caption }) {
  if (!rows.length) return null;
  return (
    <div className="table-scroll">
      <table className="clean-table uk-kv">
        <caption className="uk-visually-hidden">{caption}</caption>
        <tbody>
          {rows.map(({ key, label, text, bad, note }, i) => (
            <tr key={`${key}-${i}`} className={bad ? "uk-flagged" : ""}>
              <th scope="row">{label}</th>
              <td className={/sha|build|hash|release/i.test(key) ? "uk-mono" : ""}>
                {text}
                {bad && (
                  <>
                    {" "}
                    <span className="uk-badge uk-badge-flag">Check</span>
                  </>
                )}
                {note && <div className="uk-hint">{note}</div>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * The tier-1 audits for a year: the check run when the summary was built
 * (``tier1_audits``) and the record written when the bundle was built
 * (``bundle_audits``, with float and integer checks for a real build), else
 * the loaded bundle's own audit.
 */
export function auditFor(summary, bundle, year) {
  const y = String(year);
  return (
    summary?.tier1_audits?.[y] ??
    summary?.audits?.[y] ??
    summary?.bundle_audits?.[y] ??
    bundle?.audit ??
    null
  );
}

function buildAudit(summary, year) {
  const a = summary?.bundle_audits?.[String(year)];
  return a && (a.float || a.integer) ? a : null;
}

const PIN_LABELS = {
  policyengine_uk: "policyengine-uk",
  policyengine_uk_version: "policyengine-uk",
  dataset: "Dataset",
  release: "Dataset release",
  build: "Dataset build",
  synthetic: "Synthetic data",
  weight_scale: "Weight scale (integer weights ÷)",
  households: "Households in the bundle",
};

function pinRows(obj) {
  return Object.entries(obj)
    .filter(([, v]) => v !== undefined && v !== null)
    .map(([key, v]) => ({
      key,
      label: PIN_LABELS[key] || key,
      text:
        v === true ? "Yes" : v === false ? "No" : typeof v === "number" ? fmtNumber(v) : String(v),
      bad: false,
      note: null,
    }));
}

/**
 * The Verification tab: data and model pins, the step 0 compatibility
 * gate, the tier-1 reconstruction audit and the tier-2 benchmark table.
 */
export function UkVerification({
  summary,
  refData,
  bundle,
  year,
  fyLabel,
  synthetic,
  benchmarkRows,
  dataModeLabel,
  flaggedOnly = false,
  onFlaggedOnly,
}) {
  const audit = auditFor(summary, bundle, year);
  const sections = auditSections(audit);
  const passes = auditPasses(audit);
  const recorded = buildAudit(summary, year);
  // The integer checks repeat the tier-1 audit above; the build record adds
  // the float checks made before rounding and the model's own counts.
  const recordedSections = recorded
    ? auditSections(recorded).filter(
        (s) => !/^Integer bundle/.test(s.title || ""),
      )
    : [];
  const pins = pinRows({ ...(summary?.versions || {}) });
  const bundlePins = bundle
    ? pinRows({
        dataset: bundle.dataset,
        release: bundle.release,
        build: bundle.build,
        policyengine_uk_version: bundle.policyengine_uk_version,
        synthetic: bundle.synthetic,
        weight_scale: bundle.weight_scale,
        households: bundle.household?.w_all?.length,
      })
    : [];
  const gate =
    summary?.compatibility_gate ?? refData?.compatibility_gate ?? null;
  const gateList = gateRows(gate);
  const gatePassed = gate ? gate.passed === true && !(gate.failures || []).length : null;
  const limits = {
    ...reviewThresholds(refData?.methods),
    ...(summary?.benchmark_comparison?.review_thresholds || {}),
  };
  return (
    <div className="uk-verification">
      <h2 className="uk-h2">Verification</h2>
      <p className="chart-sub">
        Two tiers, as on the US side: tier 1 checks that the bundle reproduces
        PolicyEngine UK's own HBAI incomes and poverty flags exactly; tier 2
        compares the model with published statistics and reports the gaps.
        Data: {dataModeLabel}.
      </p>

      <section className="chart-block" aria-labelledby="uk-pins">
        <h3 id="uk-pins" className="uk-h3">
          Dataset and model
        </h3>
        <KeyValueTable rows={pins} caption="Versions and pins" />
        {bundlePins.length > 0 && (
          <>
            <div className="chart-sub">Loaded bundle for {fyLabel}</div>
            <KeyValueTable rows={bundlePins} caption="Loaded bundle" />
          </>
        )}
        {!pins.length && !bundlePins.length && (
          <p className="uk-muted">No version record in the summary.</p>
        )}
      </section>

      <section className="chart-block" aria-labelledby="uk-gate">
        <h3 id="uk-gate" className="uk-h3">
          Step 0: compatibility gate
        </h3>
        {gate ? (
          <>
            <p
              className={gatePassed ? "chart-sub" : "uk-alert"}
              role={gatePassed ? undefined : "alert"}
            >
              {gatePassed
                ? "The gate passed: every model variable the bundle reads exists, the enumerations match and the release aggregates are within tolerance."
                : "The gate did not pass; see the failures below."}
            </p>
            <KeyValueTable rows={gateList} caption="Compatibility gate" />
          </>
        ) : (
          <p className="uk-muted">
            The gate record (step 0 of the build) is not in this summary.
          </p>
        )}
      </section>

      <section className="chart-block" aria-labelledby="uk-tier1">
        <h3 id="uk-tier1" className="uk-h3">
          Tier 1: reconstruction audit, {fyLabel}
        </h3>
        {sections.length ? (
          <>
            <p
              className={passes === false ? "uk-alert" : "chart-sub"}
              role={passes === false ? "alert" : undefined}
            >
              {passes === false
                ? "At least one check reports a mismatch beyond what rounding allows."
                : "Every check passes: incomes, equivalence factors and poverty flags reproduce the model's own, with flag differences only within £1 of the line from integer rounding."}
            </p>
            {sections.map((s, i) => (
              <div key={s.title || i}>
                {s.title && <div className="chart-sub">{s.title}</div>}
                <KeyValueTable rows={s.rows} caption={s.title || "Tier-1 audit"} />
              </div>
            ))}
            {recordedSections.map((s, i) => (
              <div key={`rec-${s.title || i}`}>
                <div className="chart-sub">
                  Recorded when the bundle was built
                  {s.title ? `: ${s.title.toLowerCase()}` : ""}
                </div>
                <KeyValueTable rows={s.rows} caption={s.title || "Build audit"} />
              </div>
            ))}
          </>
        ) : (
          <p className="uk-muted">No audit for this year yet.</p>
        )}
      </section>

      <section className="chart-block" aria-labelledby="uk-tier2">
        <h3 id="uk-tier2" className="uk-h3">
          Tier 2: model versus published statistics
        </h3>
        <p className="chart-sub">
          Reported gaps, not pass/fail tests: Microcosm UK is not calibrated to
          poverty, and PolicyEngine models entitlement and take-up rather than
          reported receipt. A flagged cell needs a written explanation in the
          build receipt; where none is recorded yet the row says so. Published
          statistics defined differently from the model measure are shown as
          context, without a gap.
        </p>
        <UkBenchmarkTable
          rows={benchmarkRows}
          synthetic={synthetic}
          limits={limits}
          flaggedOnly={flaggedOnly}
          onFlaggedOnly={onFlaggedOnly}
        />
      </section>
    </div>
  );
}
