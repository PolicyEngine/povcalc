import React from "react";
import { DivergingBarChart } from "../../components/Charts.jsx";
import { PeSelect } from "../../components/PeSelect.jsx";
import { ApproxBadge } from "./UkHeadline.jsx";
import { DEDUCTION_FIELDS, MARKET_FIELDS, STATE_FIELDS } from "./UkControls.jsx";
import {
  UK_GROUPS,
  codeLabel,
  fmtPct,
  fmtPp,
  isFiniteNumber,
  pickNumber,
} from "./ukData.jsx";
import {
  humaniseStepLabel,
  shortYearLabel,
  trendRows,
} from "../lib/ukDisplay.js";

export const DECOMP_MODES = [
  ["bridge", "BHC → AHC"],
  ["shapley", "HBAI → SMC-style"],
  ["waterfall", "Tax-benefit waterfall"],
  ["marginal", "Marginal elements"],
  ["trend", "Relative vs absolute trend"],
];

const LINE_MODE_TEXT = {
  fixed:
    "Fixed line: the baseline measure's line is held; only resources change.",
  floating:
    "Floating line: the median and line are recomputed under each definition, so the steps end exactly at the target measure.",
};

const FIELD_LABELS = Object.fromEntries(
  [...MARKET_FIELDS, ...STATE_FIELDS, ...DEDUCTION_FIELDS].map(([k, label]) => [
    k,
    `${k.startsWith("deduct_") ? "Deduct" : "Add"} ${label.charAt(0).toLowerCase()}${label.slice(1)}`,
  ]),
);

const FACTOR_LABELS = {
  childcare: "Deduct childcare costs",
  disability_costs: "Exclude extra-costs disability benefits",
  liquid_assets: "Add liquid assets",
  mortgage_capital: "Deduct mortgage capital repayments",
  threshold_share_and_smoothing: "SMC threshold share and median smoothing",
  equivalence_scale: "SMC equivalence scale",
};

function stepLabel(s, i) {
  if (s.key && FIELD_LABELS[s.key] && (!s.label || s.label === s.key)) {
    return FIELD_LABELS[s.key];
  }
  return humaniseStepLabel(s.label) || codeLabel(s.key ?? `step ${i + 1}`);
}

const GROUP_PREFIX = {
  all: "all",
  child: "child",
  working_age: "working_age",
  pensioner: "pensioner",
};

function lineModeNote(mode) {
  return LINE_MODE_TEXT[mode] ? (
    <p className="uk-line-mode">
      <span className="uk-badge">{mode === "fixed" ? "Fixed line" : "Floating line"}</span>{" "}
      {LINE_MODE_TEXT[mode]}
    </p>
  ) : null;
}

/** Steps of a bridge or waterfall: [{key, label, rate, delta}]. */
export function decompositionSteps(block, group) {
  const g = GROUP_PREFIX[group] || "all";
  const raw = Array.isArray(block) ? block : block?.steps || [];
  let prev = null;
  return raw.map((s, i) => {
    const rate =
      pickNumber(s, [`${g}_pct`, g === "all" ? "rate" : "_"]) ??
      pickNumber(s.rates, [`${g}_pct`, g]);
    let delta =
      pickNumber(s, [`delta_${g}_pp`, g === "all" ? "delta_pp" : "_"]) ??
      pickNumber(s.change, [`${g}_pct`, `${g}_pp`, g]);
    if (delta === null && rate !== null && prev !== null) delta = rate - prev;
    if (delta === null && i === 0) delta = 0;
    prev = rate ?? prev;
    return {
      key: s.key ?? String(i),
      label: stepLabel(s, i),
      rate,
      delta,
    };
  });
}

/** Shapley factors: {start, end, total, factors: [{key, label, value}]}. */
export function shapleyFactors(block, group) {
  if (!block) return null;
  const g = GROUP_PREFIX[group] || "all";
  const list = block.components || block.factors || [];
  const factors = list.map((c, i) => {
    let value = pickNumber(c, [
      `${g}_pp`,
      `contribution_${g}_pp`,
      `effect_${g}_pp`,
    ]);
    if (value === null && c.value && typeof c.value === "object") {
      value = pickNumber(c.value, [g, `${g}_pct`, `${g}_pp`]);
    }
    if (value === null && g === "all") value = pickNumber(c, ["value"]);
    return {
      key: c.key ?? String(i),
      label: c.label || FACTOR_LABELS[c.key] || codeLabel(c.key ?? `factor ${i + 1}`),
      value,
    };
  });
  const at = (names) => {
    for (const n of names) {
      const v = block[n];
      if (isFiniteNumber(v) && g === "all") return v;
      const nested = pickNumber(v, [g, `${g}_pct`, `${g}_pp`]);
      if (nested !== null) return nested;
    }
    return null;
  };
  const start = at(["hbai_pct", "start_pct", "from_pct", "baseline_pct", "start"]);
  const end = at(["smc_pct", "end_pct", "to_pct", "target_pct", "end"]);
  const sum = factors.reduce((a, f) => a + (f.value ?? 0), 0);
  const total =
    at(["total_gap_pp", "total_pp", "total"]) ?? (factors.length ? sum : null);
  return { start, end, total, factors };
}

/** Marginal element effects: [{key, label, fixed, floating, people}]. */
export function marginalEffects(block, group) {
  const g = GROUP_PREFIX[group] || "all";
  const list = Array.isArray(block)
    ? block
    : block?.elements || block?.effects || [];
  const pick = (e, mode) =>
    pickNumber(e, [`effect_${g}_pp_${mode}`, `${mode}_${g}_pp`]) ??
    pickNumber(e[mode], [`effect_${g}_pp`, `${g}_pp`]) ??
    null;
  return list.map((e, i) => ({
    key: e.key ?? String(i),
    label: e.label || codeLabel(e.key ?? `element ${i + 1}`),
    fixed: pick(e, "fixed") ?? pickNumber(e, [`effect_${g}_pp`]),
    floating: pick(e, "floating"),
    people:
      pickNumber(e, ["effect_people_thousands", "people_thousands"]) ??
      pickNumber(e.fixed, ["people_thousands"]),
  }));
}

function originNote(origin) {
  if (!origin) return null;
  return <p className="pov-pumf-note">{origin}</p>;
}

function Unavailable({ what }) {
  return (
    <div className="hero-row" role="status">
      <div style={{ padding: "12px 0" }}>
        The {what} for this year is not in the published summary and the
        microdata bundle has not loaded, so it cannot be shown yet.
      </div>
    </div>
  );
}

function StepsTable({ steps, caption }) {
  return (
    <div className="table-scroll">
      <table className="clean-table">
        <caption className="uk-visually-hidden">{caption}</caption>
        <thead>
          <tr>
            <th scope="col">Step</th>
            <th scope="col">Rate</th>
            <th scope="col">Change</th>
          </tr>
        </thead>
        <tbody>
          {steps.map((s) => (
            <tr key={s.key}>
              <th scope="row">{s.label}</th>
              <td>{fmtPct(s.rate, 2)}</td>
              <td>{fmtPp(s.delta, 2)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * The Decompose tab: definitional bridges (floating line), the exact
 * Shapley split between HBAI and SMC-style, the fixed-line tax-benefit
 * waterfall, marginal element effects under both line modes, and the
 * relative versus absolute trend.
 */
export function UkDecompose({
  mode,
  onMode,
  group,
  onGroup,
  year,
  years,
  onYear,
  fyLabel,
  data,
  origins = {},
}) {
  const groupLabel = UK_GROUPS.find((g) => g.id === group)?.label || "All people";
  return (
    <div className="uk-decompose">
      <div className="action-bar">
        <div className="segment" role="tablist" aria-label="Decomposition">
          {DECOMP_MODES.map(([id, label]) => (
            <button
              key={id}
              type="button"
              role="tab"
              aria-selected={mode === id}
              className={mode === id ? "active" : ""}
              onClick={() => onMode(id)}
            >
              {label}
            </button>
          ))}
        </div>
        <div className="inline-controls">
          <PeSelect
            ariaLabel="Person group"
            size="sm"
            className="w-[190px]"
            value={group}
            onValueChange={onGroup}
            options={UK_GROUPS.map((g) => ({ value: g.id, label: g.label }))}
          />
          {mode !== "trend" && (
            <PeSelect
              ariaLabel="Decomposition year"
              size="sm"
              className="w-[110px]"
              value={String(year)}
              onValueChange={(v) => onYear(Number(v))}
              options={years.map((y) => ({ value: String(y), label: shortYearLabel(y) }))}
            />
          )}
        </div>
      </div>

      {mode === "bridge" && (() => {
        const steps = decompositionSteps(data.bridge, group);
        if (!steps.length) return <Unavailable what="BHC → AHC bridge" />;
        const first = steps[0];
        const lastStep = steps[steps.length - 1];
        return (
          <div>
            <h2 className="uk-h2">
              {fyLabel}: relative BHC ({fmtPct(first.rate, 2)}) → relative AHC (
              {fmtPct(lastStep.rate, 2)}), {groupLabel.toLowerCase()}
            </h2>
            {lineModeNote(data.bridge?.line_mode || "floating")}
            <DivergingBarChart
              items={steps.slice(1).map((s) => ({
                label: s.label,
                value: s.delta ?? 0,
              }))}
            />
            <StepsTable steps={steps} caption="BHC to AHC bridge" />
            {originNote(origins.bridge)}
          </div>
        );
      })()}

      {mode === "shapley" && (() => {
        const sh = shapleyFactors(data.shapley, group);
        if (!sh || !sh.factors.length) {
          return <Unavailable what="HBAI → SMC-style Shapley decomposition" />;
        }
        return (
          <div>
            <h2 className="uk-h2">
              {fyLabel}: HBAI relative AHC ({fmtPct(sh.start, 2)}) → SMC-style (
              {fmtPct(sh.end, 2)}), {groupLabel.toLowerCase()}{" "}
              <ApproxBadge reason="The SMC-style measure approximates the Social Metrics Commission's" />
            </h2>
            <p className="chart-sub">
              Exact Shapley values over {sh.factors.length} factors (
              {2 ** sh.factors.length} coalitions): each bar
              is a factor's average contribution over every order of applying
              them, and the bars sum to the total gap of {fmtPp(sh.total, 2)}.
            </p>
            {lineModeNote(data.shapley?.line_mode || "floating")}
            <DivergingBarChart
              items={sh.factors.map((f) => ({ label: f.label, value: f.value ?? 0 }))}
            />
            {originNote(origins.shapley)}
          </div>
        );
      })()}

      {mode === "waterfall" && (() => {
        const steps = decompositionSteps(data.waterfall, group);
        if (!steps.length) return <Unavailable what="tax-benefit waterfall" />;
        return (
          <div>
            <h2 className="uk-h2">
              {fyLabel}: from market income to HBAI net income,{" "}
              {groupLabel.toLowerCase()}
            </h2>
            {lineModeNote(data.waterfall?.line_mode || "fixed")}
            <DivergingBarChart
              items={steps.slice(1).map((s) => ({
                label: s.label,
                value: s.delta ?? 0,
              }))}
            />
            <StepsTable steps={steps} caption="Tax-benefit waterfall" />
            {originNote(origins.waterfall)}
          </div>
        );
      })()}

      {mode === "marginal" && (() => {
        const rows = marginalEffects(data.marginal, group);
        if (!rows.length) return <Unavailable what="marginal element table" />;
        const sorted = [...rows].sort(
          (a, b) => Math.abs(b.fixed ?? 0) - Math.abs(a.fixed ?? 0),
        );
        return (
          <div>
            <h2 className="uk-h2">
              {fyLabel}: change in poverty when one element is removed,{" "}
              {groupLabel.toLowerCase()}
            </h2>
            {lineModeNote("fixed")}
            <DivergingBarChart
              items={sorted.map((r) => ({ label: r.label, value: r.fixed ?? 0 }))}
            />
            <div className="table-scroll">
              <table className="clean-table">
                <caption className="uk-visually-hidden">
                  Marginal element effects
                </caption>
                <thead>
                  <tr>
                    <th scope="col">Element removed</th>
                    <th scope="col">Fixed line</th>
                    <th scope="col">Floating line</th>
                  </tr>
                </thead>
                <tbody>
                  {sorted.map((r) => (
                    <tr key={r.key}>
                      <th scope="row">{r.label}</th>
                      <td>{fmtPp(r.fixed, 2)}</td>
                      <td>{fmtPp(r.floating, 2)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <p className="pov-pumf-note">
              Static counterfactuals: removing an element changes nobody's
              behaviour or other entitlements. Under a floating line the median
              also moves.
            </p>
            {originNote(origins.marginal)}
          </div>
        );
      })()}

      {mode === "trend" && (() => {
        const rows = trendRows(data.trend, group);
        if (!rows.length) {
          return <Unavailable what="relative versus absolute trend" />;
        }
        return (
          <div>
            <h2 className="uk-h2">
              Relative versus absolute poverty between bundle years,{" "}
              {groupLabel.toLowerCase()}
            </h2>
            <p className="chart-sub">
              The relative line moves with the median; the absolute line moves
              with prices. The divergence (relative change minus absolute
              change) splits exactly into the part due to incomes growing and
              the part due to the two lines moving differently. Later years are
              projections under current policy.
            </p>
            {lineModeNote("floating")}
            <div className="table-scroll">
              <table className="clean-table">
                <caption className="uk-visually-hidden">
                  Relative versus absolute trend
                </caption>
                <thead>
                  <tr>
                    <th scope="col">Period</th>
                    <th scope="col">Basis</th>
                    <th scope="col">Relative change</th>
                    <th scope="col">Absolute change</th>
                    <th scope="col">Divergence</th>
                    <th scope="col">Of which income growth</th>
                    <th scope="col">Of which line movement</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map((r) =>
                    r.error ? (
                      <tr key={r.key}>
                        <th scope="row" colSpan={7}>
                          Not computed: {r.error}
                        </th>
                      </tr>
                    ) : (
                      <tr key={r.key}>
                        <th scope="row">{r.period}</th>
                        <td>{r.basis || "–"}</td>
                        <td>{fmtPp(r.relative, 2)}</td>
                        <td>{fmtPp(r.absolute, 2)}</td>
                        <td>{fmtPp(r.divergence, 2)}</td>
                        <td>{fmtPp(r.incomeGrowth, 2)}</td>
                        <td>{fmtPp(r.lineMovement, 2)}</td>
                      </tr>
                    ),
                  )}
                </tbody>
              </table>
            </div>
            {originNote(origins.trend)}
          </div>
        );
      })()}
    </div>
  );
}
