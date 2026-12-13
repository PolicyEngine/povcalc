import React from "react";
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
import { humaniseStepLabel, trendRows } from "../lib/ukDisplay.js";
import {
  BridgeChart,
  Callout,
  Card,
  ChartCard,
  Chip,
  DivergingList,
  EmptyState,
  Icon,
  IconBullets,
  Legend,
  PillSelect,
  StatusChip,
  SubTabs,
  TableWrap,
  Takeaway,
  decompIcon,
  groupIcon,
  largestBy,
} from "../ui/index.js";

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
  // Build-time summaries nest the table by housing basis ({bhc, ahc}); the
  // base measure is relative low income before housing costs.
  const inner =
    block && !Array.isArray(block) && !block.elements && !block.effects
      ? block.bhc ?? block.ahc
      : block;
  const list = Array.isArray(inner)
    ? inner
    : inner?.elements || inner?.effects || [];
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
      pickNumber(e.fixed, ["people_thousands", "effect_poor_thousands"]),
  }));
}

// ---------------------------------------------------------------------
// Presentation (hookless; state lives in UkApp.jsx)
// ---------------------------------------------------------------------

/** One line describing each decomposition, shown under the mode pills. */
const MODE_DESCRIPTIONS = {
  bridge: "How the rate changes step by step from before to after housing costs",
  shapley:
    "How much each definition accounts for the gap between HBAI and the SMC-style measure",
  waterfall: "How the rate changes as each tax and benefit is added to market income",
  marginal: "How much each income or deduction moves the rate, one at a time",
  trend: "How relative and absolute poverty move between years",
};

const DIRECTION_LEGEND = [
  { label: "Raises the rate", color: "var(--uk-dir-up)", shape: "bar" },
  { label: "Lowers the rate", color: "var(--uk-dir-down)", shape: "bar" },
];
const BRIDGE_LEGEND = [
  { label: "Start and end rate", color: "var(--uk-bar)", shape: "bar" },
  ...DIRECTION_LEGEND,
];

/** "1. Add earnings" -> "Add earnings": row order already shows sequence. */
function displayLabel(label) {
  return String(label ?? "").replace(/^\s*\d+\s*[.):]\s*/, "");
}

function lineModeChip(mode) {
  if (!LINE_MODE_TEXT[mode]) return null;
  return (
    <StatusChip
      status={mode === "fixed" ? "fixedLine" : "floatingLine"}
      tip={LINE_MODE_TEXT[mode]}
    />
  );
}

/** Where the figures came from: a chip, or an alert when it failed. */
function originNote(origin) {
  if (!origin) return null;
  if (/^could not compute/i.test(origin)) {
    return (
      <Callout tone="danger" icon="error" role="alert" className="uk-dc-origin">
        {origin}
      </Callout>
    );
  }
  return (
    <div className="uk-dc-origin">
      <StatusChip status={/live/i.test(origin) ? "live" : "buildTime"}>{origin}</StatusChip>
    </div>
  );
}

function Unavailable({ what, mode }) {
  return (
    <EmptyState icon={decompIcon(mode)} title="Not available for this year" role="status">
      The {what} for this year is not in the published summary and the
      microdata bundle has not loaded, so it cannot be shown yet.
    </EmptyState>
  );
}

function StepsTable({ steps, caption }) {
  const lastIndex = steps.length - 1;
  return (
    <TableWrap>
      <table className="clean-table uk-table">
        <caption className="uk-visually-hidden">{caption}</caption>
        <thead>
          <tr>
            <th scope="col">Step</th>
            <th scope="col" className="uk-num">Rate</th>
            <th scope="col" className="uk-num">Change</th>
          </tr>
        </thead>
        <tbody>
          {steps.map((s, i) => (
            <tr key={s.key} className={i === 0 || i === lastIndex ? "uk-row-ref" : undefined}>
              <th scope="row">{displayLabel(s.label)}</th>
              <td className="uk-num">{fmtPct(s.rate, 2)}</td>
              <td className="uk-num">{fmtPp(s.delta, 2)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </TableWrap>
  );
}

/** start -> steps -> end props for BridgeChart from decompositionSteps(). */
function bridgeProps(steps, endLabel) {
  const first = steps[0];
  const last = steps[steps.length - 1];
  return {
    start: {
      label: displayLabel(first.label),
      value: first.rate,
      valueText: fmtPct(first.rate, 2),
    },
    steps: steps.slice(1).map((s, i) => ({
      key: `${s.key}-${i}`,
      label: displayLabel(s.label),
      delta: s.delta,
      deltaText: fmtPp(s.delta, 2),
      valueText: fmtPct(s.rate, 2),
    })),
    end: {
      label: endLabel || `End: ${displayLabel(last.label)}`,
      value: last.rate,
      valueText: fmtPct(last.rate, 2),
    },
  };
}

/** Takeaway for a bridge or waterfall; null when a value is missing. */
function stepsTakeaway(steps) {
  if (steps.length < 2) return null;
  const first = steps[0];
  const last = steps[steps.length - 1];
  if (!isFiniteNumber(first.rate) || !isFiniteNumber(last.rate)) return null;
  const big = largestBy(
    steps.slice(1).filter((s) => isFiniteNumber(s.delta)),
    (s) => s.delta,
  );
  if (!big) return null;
  return `The rate goes from ${fmtPct(first.rate, 2)} to ${fmtPct(last.rate, 2)}; "${displayLabel(big.label)}" moves it most (${fmtPp(big.delta, 2)}).`;
}

function shapleyTakeaway(sh) {
  if (!isFiniteNumber(sh.total)) return null;
  const big = largestBy(
    sh.factors.filter((f) => isFiniteNumber(f.value)),
    (f) => f.value,
  );
  if (!big) return null;
  return `The two measures differ by ${fmtPp(sh.total, 2)}; the largest factor is "${big.label}" (${fmtPp(big.value, 2)}).`;
}

function marginalTakeaway(rows) {
  const big = largestBy(
    rows.filter((r) => isFiniteNumber(r.fixed)),
    (r) => r.fixed,
  );
  if (!big) return null;
  const pp = fmtPp(Math.abs(big.fixed), 2).replace(/^[+−-]/, "");
  return big.fixed < 0
    ? `${big.label} has the largest effect: without it the rate would be ${pp} higher (line held fixed).`
    : `${big.label} has the largest effect: without it the rate would be ${pp} lower (line held fixed).`;
}

function trendTakeaway(rows) {
  const ok = rows.filter(
    (r) => !r.error && isFiniteNumber(r.relative) && isFiniteNumber(r.absolute),
  );
  const r = ok[ok.length - 1];
  if (!r) return null;
  const basis = r.basis ? ` (${r.basis})` : "";
  return `From ${r.period}${basis}, relative poverty changed by ${fmtPp(r.relative, 2)} and absolute poverty by ${fmtPp(r.absolute, 2)}.`;
}

/** A mode's result: takeaway, one chart card and the origin chip. */
function Result({ takeaway, origin, children }) {
  return (
    <div className="uk-dc-result">
      <Takeaway>{takeaway}</Takeaway>
      {children}
      {originNote(origin)}
    </div>
  );
}

function BridgeMode({ steps, data, fyLabel, origin }) {
  if (!steps.length) return <Unavailable what="BHC → AHC bridge" mode="bridge" />;
  return (
    <Result takeaway={stepsTakeaway(steps)} origin={origin}>
      <ChartCard
        id="uk-dc-chart"
        level={2}
        icon={decompIcon("bridge")}
        title="Relative BHC to relative AHC"
        subtitle={`${fyLabel}: each row adds one housing-cost step to the rate above it`}
        badge={lineModeChip(data?.line_mode || "floating")}
        legend={<Legend items={BRIDGE_LEGEND} />}
        table={<StepsTable steps={steps} caption="BHC to AHC bridge" />}
      >
        <BridgeChart ariaLabel="Relative BHC to relative AHC" {...bridgeProps(steps, "End: relative low income, after housing costs")} />
      </ChartCard>
    </Result>
  );
}

function ShapleyMode({ sh, data, fyLabel, origin }) {
  if (!sh || !sh.factors.length) {
    return <Unavailable what="HBAI → SMC-style Shapley decomposition" mode="shapley" />;
  }
  const bridgeable = isFiniteNumber(sh.start) && isFiniteNumber(sh.end);
  const maxAbs = Math.max(0, ...sh.factors.map((f) => Math.abs(f.value ?? 0)));
  return (
    <Result takeaway={shapleyTakeaway(sh)} origin={origin}>
      <ChartCard
        id="uk-dc-chart"
        level={2}
        icon={decompIcon("shapley")}
        title="HBAI relative AHC to SMC-style"
        subtitle={`${fyLabel}: each row is one factor's average contribution to the gap`}
        badge={
          <>
            <ApproxBadge reason="The SMC-style measure approximates the Social Metrics Commission's" />{" "}
            {lineModeChip(data?.line_mode || "floating")}
          </>
        }
        legend={<Legend items={bridgeable ? BRIDGE_LEGEND : DIRECTION_LEGEND} />}
        about={
          <IconBullets
            items={[
              {
                key: "exact",
                icon: "decompShapley",
                text: `Exact Shapley values over ${sh.factors.length} factors (${2 ** sh.factors.length} coalitions).`,
              },
              {
                key: "avg",
                icon: "steps",
                text: "Each bar is a factor's average contribution over every order of applying them.",
              },
              {
                key: "sum",
                icon: "povertyGap",
                text: `The bars sum to the total gap of ${fmtPp(sh.total, 2)}.`,
              },
            ]}
          />
        }
        aboutTitle="About this decomposition"
        table={
          <TableWrap>
            <table className="clean-table uk-table">
              <caption className="uk-visually-hidden">Shapley factors</caption>
              <thead>
                <tr>
                  <th scope="col">Factor</th>
                  <th scope="col" className="uk-num">Contribution</th>
                </tr>
              </thead>
              <tbody>
                <tr className="uk-row-ref">
                  <th scope="row">HBAI relative AHC</th>
                  <td className="uk-num">{fmtPct(sh.start, 2)}</td>
                </tr>
                {sh.factors.map((f) => (
                  <tr key={f.key}>
                    <th scope="row">{f.label}</th>
                    <td className="uk-num">{fmtPp(f.value, 2)}</td>
                  </tr>
                ))}
                <tr className="uk-row-ref">
                  <th scope="row">SMC-style</th>
                  <td className="uk-num">{fmtPct(sh.end, 2)}</td>
                </tr>
                <tr className="uk-row-ref">
                  <th scope="row">Total gap</th>
                  <td className="uk-num">{fmtPp(sh.total, 2)}</td>
                </tr>
              </tbody>
            </table>
          </TableWrap>
        }
      >
        {bridgeable ? (
          <BridgeChart
            ariaLabel="HBAI relative AHC to SMC-style"
            start={{ label: "HBAI relative AHC", value: sh.start, valueText: fmtPct(sh.start, 2) }}
            steps={sh.factors.map((f) => ({
              key: f.key,
              label: f.label,
              delta: f.value,
              deltaText: fmtPp(f.value, 2),
            }))}
            end={{ label: "SMC-style", value: sh.end, valueText: fmtPct(sh.end, 2) }}
          />
        ) : (
          <DivergingList
            ariaLabel="Shapley contribution of each factor"
            max={maxAbs || null}
            rows={sh.factors.map((f) => ({
              key: f.key,
              label: f.label,
              value: f.value,
              valueText: fmtPp(f.value, 2),
            }))}
          />
        )}
      </ChartCard>
    </Result>
  );
}

function WaterfallMode({ steps, data, fyLabel, origin }) {
  if (!steps.length) return <Unavailable what="tax-benefit waterfall" mode="waterfall" />;
  return (
    <Result takeaway={stepsTakeaway(steps)} origin={origin}>
      <ChartCard
        id="uk-dc-chart"
        level={2}
        icon={decompIcon("waterfall")}
        title="Market income to HBAI net income"
        subtitle={`${fyLabel}: each row adds one tax or benefit to the rate above it`}
        badge={lineModeChip(data?.line_mode || "fixed")}
        legend={<Legend items={BRIDGE_LEGEND} />}
        table={<StepsTable steps={steps} caption="Tax-benefit waterfall" />}
      >
        <BridgeChart
          ariaLabel="Market income to HBAI net income"
          {...bridgeProps(steps, "HBAI net income")}
        />
      </ChartCard>
    </Result>
  );
}

function MarginalMode({ rows, fyLabel, origin }) {
  if (!rows.length) return <Unavailable what="marginal element table" mode="marginal" />;
  const sorted = [...rows].sort(
    (a, b) => Math.abs(b.fixed ?? 0) - Math.abs(a.fixed ?? 0),
  );
  const maxAbs = Math.max(0, ...sorted.map((r) => Math.abs(r.fixed ?? 0)));
  return (
    <Result takeaway={marginalTakeaway(sorted)} origin={origin}>
      <ChartCard
        id="uk-dc-chart"
        level={2}
        icon={decompIcon("marginal")}
        title="Effect of each element on the rate"
        subtitle={`${fyLabel}: relative BHC rate with the element minus the rate without it, line held fixed, largest first`}
        badge={lineModeChip("fixed")}
        legend={<Legend items={DIRECTION_LEGEND} />}
        about={
          <IconBullets
            items={[
              {
                key: "static",
                icon: "lineFixed",
                text: "Static counterfactuals: removing an element changes nobody's behaviour or other entitlements.",
              },
              {
                key: "floating",
                icon: "lineFloating",
                text: "Under a floating line the median also moves; the table shows both.",
              },
            ]}
          />
        }
        table={
          <TableWrap>
            <table className="clean-table uk-table">
              <caption className="uk-visually-hidden">Marginal element effects</caption>
              <thead>
                <tr>
                  <th scope="col">Element</th>
                  <th scope="col" className="uk-num">Fixed line</th>
                  <th scope="col" className="uk-num">Floating line</th>
                </tr>
              </thead>
              <tbody>
                {sorted.map((r) => (
                  <tr key={r.key}>
                    <th scope="row">{r.label}</th>
                    <td className="uk-num">{fmtPp(r.fixed, 2)}</td>
                    <td className="uk-num">{fmtPp(r.floating, 2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableWrap>
        }
      >
        <DivergingList
          ariaLabel="Change in the rate when each element is removed"
          max={maxAbs || null}
          rows={sorted.map((r) => ({
            key: r.key,
            label: r.label,
            value: r.fixed,
            valueText: fmtPp(r.fixed, 2),
          }))}
        />
      </ChartCard>
    </Result>
  );
}

function TrendMode({ rows, projection, origin }) {
  if (!rows.length) {
    return <Unavailable what="relative versus absolute trend" mode="trend" />;
  }
  return (
    <Result takeaway={trendTakeaway(rows)} origin={origin}>
      <ChartCard
        id="uk-dc-chart"
        level={2}
        icon={decompIcon("trend")}
        title="Relative versus absolute poverty between years"
        subtitle="Change in each rate between bundle years, in percentage points"
        badge={
          <>
            {lineModeChip("floating")}
            {projection && (
              <>
                {" "}
                <StatusChip status="projection" />
              </>
            )}
          </>
        }
        about={
          <IconBullets
            items={[
              { key: "rel", icon: "relative", text: "The relative line moves with the median." },
              { key: "abs", icon: "absolute", text: "The absolute line moves with prices." },
              {
                key: "div",
                icon: "decompTrend",
                text: "The divergence (relative change minus absolute change) splits exactly into income growth and the two lines moving differently.",
              },
              { key: "proj", icon: "projection", text: "Later years are projections under current policy." },
            ]}
          />
        }
      >
        <TableWrap>
          <table className="clean-table uk-table uk-dc-trend-table">
            <caption className="uk-visually-hidden">Relative versus absolute trend</caption>
            <thead>
              <tr>
                <th scope="col">Period</th>
                <th scope="col">Basis</th>
                <th scope="col" className="uk-num">Relative change</th>
                <th scope="col" className="uk-num">Absolute change</th>
                <th scope="col" className="uk-num">Divergence</th>
                <th scope="col" className="uk-num">Of which income growth</th>
                <th scope="col" className="uk-num">Of which line movement</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) =>
                r.error ? (
                  <tr key={r.key}>
                    <th scope="row" colSpan={7}>
                      <StatusChip status="notComputed" />{" "}
                      <span className="uk-dc-error">{r.error}</span>
                    </th>
                  </tr>
                ) : (
                  <tr key={r.key}>
                    <th scope="row">{r.period}</th>
                    <td>{r.basis || "–"}</td>
                    <td className="uk-num">{fmtPp(r.relative, 2)}</td>
                    <td className="uk-num">{fmtPp(r.absolute, 2)}</td>
                    <td className="uk-num">
                      <strong>{fmtPp(r.divergence, 2)}</strong>
                    </td>
                    <td className="uk-num">{fmtPp(r.incomeGrowth, 2)}</td>
                    <td className="uk-num">{fmtPp(r.lineMovement, 2)}</td>
                  </tr>
                ),
              )}
            </tbody>
          </table>
        </TableWrap>
      </ChartCard>
    </Result>
  );
}

/**
 * The Decompose tab: definitional bridges (floating line), the exact
 * Shapley split between HBAI and SMC-style, the fixed-line tax-benefit
 * waterfall, marginal element effects under both line modes, and the
 * relative versus absolute trend. ``year``, ``years`` and ``onYear`` are
 * still accepted; the year is chosen in the title band.
 */
export function UkDecompose({
  mode,
  onMode,
  group,
  onGroup,
  fyLabel,
  data = {},
  origins = {},
  projection = false,
}) {
  const groupLabel = UK_GROUPS.find((g) => g.id === group)?.label || "All people";
  const d = data || {};
  const o = origins || {};
  return (
    <div className="uk-decompose">
      <Card accent className="uk-dc-intro" aria-labelledby="uk-dc-title">
        <div className="uk-dc-kicker">
          <span className="uk-dc-kicker-name">
            <Icon icon="tabDecompose" size="sm" />
            <span>Decompose</span>
          </span>
          {fyLabel && <Chip icon="year">{fyLabel}</Chip>}
          <Chip icon={groupIcon(group)}>{groupLabel}</Chip>
          {projection && <StatusChip status="projection" />}
        </div>
        <h2 id="uk-dc-title" className="uk-h2 uk-dc-title">
          What moves the poverty rate
        </h2>
        <div className="uk-dc-controls">
          <SubTabs
            ariaLabel="Decomposition"
            className="uk-dc-modes"
            value={mode}
            onChange={onMode}
            options={DECOMP_MODES.map(([id, label]) => ({
              id,
              label,
              icon: decompIcon(id),
            }))}
          />
          <PillSelect
            variant="light"
            icon={groupIcon(group)}
            label="Group"
            ariaLabel="Person group"
            value={group}
            onValueChange={onGroup}
            options={UK_GROUPS.map((g) => ({ value: g.id, label: g.label }))}
          />
        </div>
        {MODE_DESCRIPTIONS[mode] && (
          <p className="uk-dc-mode-desc">
            <Icon icon={decompIcon(mode)} size="sm" />
            <span>{MODE_DESCRIPTIONS[mode]}</span>
          </p>
        )}
      </Card>

      {mode === "bridge" && (
        <BridgeMode
          steps={decompositionSteps(d.bridge, group)}
          data={d.bridge}
          fyLabel={fyLabel}
          origin={o.bridge}
        />
      )}
      {mode === "shapley" && (
        <ShapleyMode
          sh={shapleyFactors(d.shapley, group)}
          data={d.shapley}
          fyLabel={fyLabel}
          origin={o.shapley}
        />
      )}
      {mode === "waterfall" && (
        <WaterfallMode
          steps={decompositionSteps(d.waterfall, group)}
          data={d.waterfall}
          fyLabel={fyLabel}
          origin={o.waterfall}
        />
      )}
      {mode === "marginal" && (
        <MarginalMode
          rows={marginalEffects(d.marginal, group)}
          fyLabel={fyLabel}
          origin={o.marginal}
        />
      )}
      {mode === "trend" && (
        <TrendMode
          rows={trendRows(d.trend, group)}
          projection={projection}
          origin={o.trend}
        />
      )}
    </div>
  );
}
