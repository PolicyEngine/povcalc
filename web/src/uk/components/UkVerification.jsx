import React from "react";
import { UkBenchmarkTable, ThresholdNote } from "./UkBenchmarkTable.jsx";
import { benchmarkCounts, reviewThresholds } from "../lib/ukBenchmarks.js";
import {
  auditPasses,
  auditSections,
  fmtNumber,
  gateRows,
} from "../lib/ukDisplay.js";
import {
  Callout,
  Card,
  ChartCard,
  Chip,
  Disclosure,
  EmptyState,
  FactGrid,
  Icon,
  IconBullets,
  Note,
  StatGrid,
  StatTile,
  StatusChip,
  TableWrap,
  Takeaway,
} from "../ui/index.js";

const HASHLIKE = /sha|build|hash|release/i;

/** A check table: a pass / check icon per row, the label and the value. */
function CheckTable({ rows, caption }) {
  if (!rows?.length) return null;
  return (
    <TableWrap className="uk-ver-checks">
      <table className="clean-table uk-table uk-kv">
        <caption className="uk-visually-hidden">{caption}</caption>
        <tbody>
          {rows.map(({ key, label, text, bad, note }, i) => (
            <tr key={`${key}-${i}`} className={bad ? "uk-flagged" : undefined}>
              <td className={bad ? "uk-ver-icon is-bad" : "uk-ver-icon is-ok"}>
                <Icon icon={bad ? "fail" : "pass"} size="sm" />
                <span className="uk-visually-hidden">{bad ? "Check" : "Pass"}</span>
              </td>
              <th scope="row">{label}</th>
              <td
                className={
                  HASHLIKE.test(key)
                    ? "uk-mono uk-ver-value"
                    : /^[-−+]?[\d.,]+%?$/.test(String(text))
                      ? "uk-num uk-ver-value"
                      : "uk-ver-value"
                }
              >
                {text}
                {note && <span className="uk-hint">{note}</span>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableWrap>
  );
}

const countBad = (rows) => rows.filter((r) => r.bad).length;

function checksPreview(rows) {
  const b = countBad(rows);
  const n = `${rows.length} ${rows.length === 1 ? "check" : "checks"}`;
  return b ? `${n}, ${b} ${b === 1 ? "problem" : "problems"}` : `${n}, all pass`;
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

const pinText = (v) =>
  v === true ? "Yes" : v === false ? "No" : typeof v === "number" ? fmtNumber(v) : String(v);

function pinRows(obj) {
  return Object.entries(obj)
    .filter(([, v]) => v !== undefined && v !== null)
    .map(([key, v]) => ({
      key,
      label: PIN_LABELS[key] || key,
      text: pinText(v),
      bad: false,
      note: null,
    }));
}

const defined = (...vals) => vals.find((v) => v !== undefined && v !== null && v !== "");

/**
 * One fact, from the first source that has it: { value, fromGate }. When
 * the summary and the loaded bundle both carry the fact and disagree,
 * both are shown.
 */
function mergedFact(summaryValue, bundleValue, gateValue) {
  const s = summaryValue ?? null;
  const b = bundleValue ?? null;
  if (s !== null && b !== null && String(s) !== String(b)) {
    return { fromGate: false, value: (
      <span className="uk-ver-differs">
        <span>
          {pinText(s)} <span className="uk-muted">(summary)</span>
        </span>
        <span>
          {pinText(b)} <span className="uk-muted">(bundle)</span>
        </span>
        <StatusChip status="flag">Differs</StatusChip>
      </span>
    ) };
  }
  const v = defined(s, b);
  if (v !== undefined) return { fromGate: false, value: pinText(v) };
  const g = defined(gateValue);
  return { fromGate: g !== undefined, value: g === undefined ? null : pinText(g) };
}

const gateFact = (v) => {
  const g = defined(v);
  return { fromGate: g !== undefined, value: g === undefined ? null : pinText(g) };
};
const loadedFact = (v) => ({ fromGate: false, value: v ?? null });

const VERSION_KEYS_SHOWN = new Set(["policyengine_uk", "dataset", "release", "build", "synthetic"]);

/** The status-strip tiles link to their section. */
function TileLink({ href, children }) {
  return (
    <a className="uk-ver-tile-link" href={href}>
      {children}
    </a>
  );
}

/**
 * The Verification tab: the status strip, the dataset and model facts
 * once, the step 0 compatibility gate, the tier-1 reconstruction audit
 * and the tier-2 benchmark table.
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
  dimension = "all",
  onDimension,
  presetMeta,
  selectedBenchmark = null,
  onSelectBenchmark,
  projection = false,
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
  const versions = summary?.versions || {};
  const gate =
    summary?.compatibility_gate ?? refData?.compatibility_gate ?? null;
  const gateList = gateRows(gate);
  const gatePassed = gate ? gate.passed === true && !(gate.failures || []).length : null;
  const limits = {
    ...reviewThresholds(refData?.methods),
    ...(summary?.benchmark_comparison?.review_thresholds || {}),
  };
  const rows = benchmarkRows || [];
  const counts = rows.length ? benchmarkCounts(rows) : null;
  const tier1Problems = sections.reduce((n, s) => n + countBad(s.rows), 0);

  // ---- Takeaway, built from the records ----
  // One headline line: gate, tier 1, tier 2.
  const parts = [
    gate ? `Gate ${gatePassed ? "passed" : "failed"}` : null,
    sections.length
      ? passes === false
        ? `tier 1: ${tier1Problems} ${tier1Problems === 1 ? "problem" : "problems"}`
        : "tier 1: all checks pass"
      : null,
    counts ? `tier 2: ${counts.flagged} of ${counts.compared} cells flagged` : null,
  ].filter(Boolean);
  const takeaway = parts.length ? parts.join(" · ") : null;

  // ---- Facts, once ----
  const sha = gate?.dataset_sha256_verified;
  const households = bundle?.household?.w_all?.length;
  const facts = [
    { key: "py", icon: "enginePy", label: "policyengine.py", ...gateFact(gate?.policyengine) },
    {
      key: "uk",
      icon: "engineUk",
      label: "policyengine-uk",
      ...mergedFact(versions.policyengine_uk, bundle?.policyengine_uk_version, gate?.policyengine_uk),
    },
    { key: "core", icon: "engineCore", label: "policyengine-core", ...gateFact(gate?.policyengine_core) },
    { key: "dataset", icon: "dataSource", label: "Dataset", ...mergedFact(versions.dataset, bundle?.dataset) },
    {
      key: "release",
      icon: "release",
      label: "Dataset release",
      mono: true,
      ...mergedFact(versions.release, bundle?.release, gate?.dataset_release),
    },
    {
      key: "build",
      icon: "build",
      label: "Build",
      mono: true,
      ...mergedFact(versions.build, bundle?.build, gate?.dataset_build),
    },
    {
      key: "sha",
      icon: "checksum",
      label: "Checksum",
      fromGate: sha === true || sha === false,
      value:
        sha === true ? (
          <StatusChip status="passed">Verified</StatusChip>
        ) : sha === false ? (
          <StatusChip status="failed">Not verified</StatusChip>
        ) : null,
    },
    {
      key: "hh",
      icon: "households",
      label: `Households in the ${fyLabel} bundle`,
      ...loadedFact(households != null ? fmtNumber(households) : null),
    },
    { key: "built", icon: "year", label: "Built on", ...gateFact(gate?.built_on) },
    {
      key: "synthetic",
      icon: "dataSynthetic",
      label: "Synthetic data",
      ...mergedFact(versions.synthetic, bundle?.synthetic),
    },
    {
      key: "scale",
      icon: "equivalence",
      label: "Weight scale (integer weights ÷)",
      ...loadedFact(bundle?.weight_scale != null ? pinText(bundle.weight_scale) : null),
    },
  ];
  // On synthetic data the gate record describes the real-data build, not
  // the loaded bundles: its facts are shown apart, labelled as such.
  const gateApart = Boolean(synthetic || summary?.synthetic) && Boolean(gate);
  const has = (f) => f.value != null && f.value !== "";
  const loadedFacts = gateApart ? facts.filter((f) => !f.fromGate) : facts;
  const gateFacts = gateApart ? facts.filter((f) => f.fromGate) : [];
  const hasFacts = facts.some(has);
  const otherPins = pinRows(
    Object.fromEntries(Object.entries(versions).filter(([k]) => !VERSION_KEYS_SHOWN.has(k))),
  );

  return (
    <div className="uk-verification uk-story">
      <Card accent className="uk-ver-intro">
        <div className="uk-ver-intro-chips">
          {dataModeLabel && (
            <Chip icon="dataSource">
              {dataModeLabel.charAt(0).toUpperCase() + dataModeLabel.slice(1)}
            </Chip>
          )}
          {fyLabel && <Chip icon="year">{fyLabel}</Chip>}
        </div>
        <Takeaway>{takeaway}</Takeaway>
        <IconBullets
          columns="1"
          items={[
            { key: "t1", icon: "audit", text: "Tier 1: the bundle reproduces PolicyEngine UK's own incomes and poverty flags" },
            { key: "t2", icon: "benchmark", text: "Tier 2: PolicyEngine rates beside official statistics, gaps reported" },
          ]}
        />
        <Disclosure compact icon="about" title="About this page">
          <IconBullets
            items={[
              { key: "us", icon: "country", text: "Same two tiers as the US calculator" },
              { key: "t1", icon: "audit", text: "Tier 1: PolicyEngine UK's own HBAI incomes and poverty flags, reproduced exactly" },
              dataModeLabel ? { key: "data", icon: "dataSource", text: `Data: ${dataModeLabel}` } : null,
            ]}
          />
        </Disclosure>
      </Card>

      <StatGrid columns="3" className="uk-ver-status">
        <TileLink href="#uk-gate">
          <StatTile
            icon="gate"
            label="Compatibility gate"
            tone={gate ? (gatePassed ? "success" : "danger") : "neutral"}
            value={
              gate ? (
                <StatusChip status={gatePassed ? "passed" : "failed"} />
              ) : (
                <StatusChip status="pending">No record</StatusChip>
              )
            }
            sub="Step 0 of the build"
          />
        </TileLink>
        <TileLink href="#uk-tier1">
          <StatTile
            icon="audit"
            label="Tier 1 reconstruction"
            tone={sections.length ? (passes === false ? "danger" : "success") : "neutral"}
            value={
              !sections.length ? (
                <StatusChip status="pending">No audit yet</StatusChip>
              ) : passes === false ? (
                <StatusChip status="failed">
                  {tier1Problems} {tier1Problems === 1 ? "problem" : "problems"}
                </StatusChip>
              ) : (
                <StatusChip status="passed">All checks pass</StatusChip>
              )
            }
            sub={fyLabel}
          />
        </TileLink>
        <TileLink href="#uk-tier2">
          <StatTile
            icon="benchmark"
            label="Tier 2 benchmarks"
            tone={counts?.flagged ? "danger" : "accent"}
            value={
              counts ? (
                <span className="uk-num">
                  {counts.flagged} of {counts.compared} flagged
                </span>
              ) : (
                <StatusChip status="pending">No comparators</StatusChip>
              )
            }
            sub={
              counts
                ? [
                    counts.unexplained ? `${counts.unexplained} without an explanation` : null,
                    counts.context ? `${counts.context} context only` : null,
                  ]
                    .filter(Boolean)
                    .join(", ") || null
                : null
            }
          />
        </TileLink>
      </StatGrid>

      <ChartCard id="uk-pins" icon="versionPin" title="Dataset and model" level={2} watermark={false}>
        {hasFacts ? (
          <div className="uk-ver-facts">
            {loadedFacts.some(has) && <FactGrid items={loadedFacts} />}
            {gateFacts.some(has) && (
              <div className="uk-ver-facts-gate">
                <p className="uk-ver-facts-label">
                  <Icon icon="gate" size="sm" />
                  <span>
                    From the compatibility gate record
                    {gate?.applies_to ? `: ${gate.applies_to}` : ""}
                  </span>
                </p>
                <FactGrid items={gateFacts} />
              </div>
            )}
          </div>
        ) : (
          <EmptyState icon="versionPin" title="No version record in the summary" />
        )}
        {otherPins.length > 0 && (
          <Disclosure icon="table" title="Show all version fields" preview={`${otherPins.length} more`}>
            <CheckTable rows={otherPins} caption="Other version fields" />
          </Disclosure>
        )}
      </ChartCard>

      <ChartCard
        id="uk-gate"
        icon="gate"
        title="Step 0: compatibility gate"
        level={2}
        watermark={false}
        sources={["pe"]}
        badge={gate ? <StatusChip status={gatePassed ? "passed" : "failed"} /> : null}
      >
        {gate ? (
          <div className="uk-ver-section">
            {gatePassed ? (
              <IconBullets
                className="uk-ver-summary-list"
                items={[
                  { key: "pass", icon: "pass", tone: "success", text: "Gate passed" },
                  { key: "vars", icon: "engineUk", text: "Every model variable the bundle reads exists" },
                  { key: "enum", icon: "audit", text: "Enumerations match" },
                  { key: "agg", icon: "measure", text: "Release aggregates within tolerance" },
                ]}
              />
            ) : (
              <Callout tone="danger" role="alert">
                Gate did not pass: failures below
              </Callout>
            )}
            {gate.note && <Note icon="about">{gate.note}</Note>}
            <Disclosure
              icon="audit"
              title="Show all checks"
              preview={checksPreview(gateList)}
              defaultOpen={gatePassed === false}
            >
              <CheckTable rows={gateList} caption="Compatibility gate" />
            </Disclosure>
          </div>
        ) : (
          <EmptyState
            icon="gate"
            title="No gate record (build step 0) in this summary"
          />
        )}
      </ChartCard>

      <ChartCard
        id="uk-tier1"
        icon="audit"
        title={`Tier 1: reconstruction audit, ${fyLabel}`}
        level={2}
        watermark={false}
        sources={["pe"]}
        badge={
          sections.length ? (
            <StatusChip status={passes === false ? "failed" : "passed"} />
          ) : null
        }
      >
        {sections.length ? (
          <div className="uk-ver-section">
            {passes === false ? (
              <Callout tone="danger" role="alert">
                At least one mismatch beyond what rounding allows
              </Callout>
            ) : (
              <IconBullets
                className="uk-ver-summary-list"
                items={[
                  { key: "pass", icon: "pass", tone: "success", text: "Every check passes" },
                  { key: "inc", icon: "income", text: "Incomes, equivalence factors and poverty flags match PolicyEngine UK's own" },
                  { key: "round", icon: "threshold", text: "Flag differences only within £1 of the line, from integer rounding" },
                  synthetic && { key: "self", icon: "dataSynthetic", text: "On synthetic data this uses the test bundle's own weeks per year and line share: it checks the arithmetic, not the rates shown on this page" },
                ]}
              />
            )}
            <div className="uk-ver-disclosures">
              {sections.map((s, i) => (
                <Disclosure
                  key={s.title || i}
                  icon="audit"
                  title={s.title || "Reconstruction checks"}
                  preview={checksPreview(s.rows)}
                  defaultOpen={countBad(s.rows) > 0}
                >
                  <CheckTable rows={s.rows} caption={s.title || "Tier-1 audit"} />
                </Disclosure>
              ))}
              {recordedSections.length > 0 && (
                <Disclosure
                  icon="buildTime"
                  title="Recorded when the bundle was built"
                  preview={checksPreview(recordedSections.flatMap((s) => s.rows))}
                >
                  {recordedSections.map((s, i) => (
                    <div key={`rec-${s.title || i}`} className="uk-ver-recorded">
                      <p className="uk-ver-recorded-title">
                        <Icon icon={countBad(s.rows) ? "fail" : "pass"} size="sm" />
                        <span>
                          {s.title || "Build checks"}: {checksPreview(s.rows)}
                        </span>
                      </p>
                      <CheckTable rows={s.rows} caption={s.title || "Build audit"} />
                    </div>
                  ))}
                </Disclosure>
              )}
            </div>
          </div>
        ) : (
          <EmptyState icon="audit" title="No audit for this year yet" />
        )}
      </ChartCard>

      <ChartCard
        id="uk-tier2"
        icon="benchmark"
        title="Tier 2: PolicyEngine versus official statistics"
        level={2}
        watermark={false}
        takeaway={
          counts
            ? `${counts.flagged} of ${counts.compared} cells beyond the review threshold${
                counts.flagged ? `, ${counts.unexplained} without a written explanation` : ""
              }`
            : null
        }
        aboutTitle="About this table"
        about={
          <>
            <IconBullets
              items={[
                { key: "gaps", icon: "benchmark", text: "Reported gaps, not pass or fail tests" },
                { key: "calib", icon: "dataSource", text: "Microcosm UK is not calibrated to poverty" },
                { key: "take", icon: "engineUk", text: "PolicyEngine models entitlement and take-up, not reported receipt" },
                { key: "expl", icon: "explained", text: "A flagged cell needs a written explanation in the build receipt" },
                { key: "none", icon: "unexplained", text: "Rows with no explanation recorded yet say so" },
                { key: "ctx", icon: "contextOnly", text: "Official statistics defined differently: context only, no gap" },
              ]}
            />
            {counts && <ThresholdNote limits={limits} counts={counts} />}
          </>
        }
      >
        <div className="uk-ver-section">
          <IconBullets
            items={[
              { key: "gaps", icon: "benchmark", text: "Reported gaps, not pass or fail tests" },
              { key: "calib", icon: "info", text: "Microcosm UK is not calibrated to poverty" },
              { key: "ctx", icon: "contextOnly", text: "Differently defined statistics are context, without a gap" },
            ]}
          />
          <UkBenchmarkTable
            rows={benchmarkRows}
            synthetic={synthetic}
            limits={limits}
            flaggedOnly={flaggedOnly}
            onFlaggedOnly={onFlaggedOnly}
            dimension={dimension}
            onDimension={onDimension}
            presetMeta={presetMeta}
            selectedBenchmark={selectedBenchmark}
            onSelectBenchmark={onSelectBenchmark}
            projection={projection}
          />
        </div>
      </ChartCard>
    </div>
  );
}
