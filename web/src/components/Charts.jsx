import React, { useEffect, useLayoutEffect, useRef, useState } from "react";

import { unbrokenRuns } from "../lib/trendHistory.js";

function useIsCompactViewport() {
  const [compact, setCompact] = useState(
    () => typeof window !== "undefined" && window.innerWidth <= 640,
  );
  useEffect(() => {
    const mq = window.matchMedia("(max-width: 640px)");
    const onChange = () => setCompact(mq.matches);
    onChange();
    mq.addEventListener?.("change", onChange);
    return () => mq.removeEventListener?.("change", onChange);
  }, []);
  return compact;
}

// Past this many years the line shows only the rate labels that fit, so a
// phone can take a narrower drawing.
const LONG_SPAN = 10;
// The widest drawing, and the width under which the phone's layout is easier
// to read.
const FULL_WIDTH = 760;
const COMPACT_WIDTH = 560;

/**
 * The trend chart's drawing for a column ``shown`` pixels wide. It is as wide
 * as the column, down to the least width its labels need, so its text keeps
 * its size beside the controls instead of shrinking with the column.
 */
export function trendFrame(shown, yearCount) {
  const compact = shown < COMPACT_WIDTH;
  const long = yearCount > LONG_SPAN;
  const width = Math.min(FULL_WIDTH, Math.max(shown, long ? 360 : 440));
  const fontSizeYear = compact && !long ? 12 : 11;
  const [left, right] = compact ? [38, 56] : [48, 66];
  const plotW = width - left - right;
  const yearGap = yearCount > 1 ? plotW / (yearCount - 1) : plotW;
  // Two rows of year labels when one row would run them together.
  const staggered = yearGap < 4 * CHAR_WIDTH * fontSizeYear + 4;
  const bottom = staggered ? 44 : compact ? 30 : 34;
  const height = compact ? (long ? 276 : 270) : staggered ? 305 : 295;
  return {
    compact, long, width, height, plotW, yearGap, staggered, fontSizeYear,
    pad: { top: 24, right, bottom, left },
  };
}

// The column's width, measured. The window's stands in until it is.
function useShownWidth() {
  const ref = useRef(null);
  const [shown, setShown] = useState(() =>
    typeof window !== "undefined" && window.innerWidth <= 640
      ? window.innerWidth - 32
      : FULL_WIDTH,
  );
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return undefined;
    const measure = () => {
      const width = Math.round(el.getBoundingClientRect().width);
      if (width > 0) setShown(width);
    };
    measure();
    if (typeof ResizeObserver === "undefined") return undefined;
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return [ref, shown];
}

// Average width of a character in the chart's font, as a share of its size.
const CHAR_WIDTH = 0.62;

const ABOVE = -9;
const BELOW = 19;

// Keep the series hue for small labels, with at least 4.5:1 on white.
const labelColors = {
  "#8796ab": "#64748b",
  "#0d9ede": "#0369a1",
  "#d97706": "#b45309",
};

/**
 * Where a crowded line's rate labels go: a map from year to the label's
 * offset from its point. Labels sit side by side, above their point or, if
 * a line is in the way, below it. The selected year goes first and always
 * gets one. ``marks`` are positions along every line drawn.
 */
function placeLabels(points, marks, selectedYear, fontSize) {
  const placed = new Map();
  if (!points.length) return placed;
  const width = `${points[0].value.toFixed(2)}%`.length * CHAR_WIDTH * fontSize;
  const taken = [];
  const selected = points.find((p) => p.year === selectedYear);
  for (const p of [selected, ...points].filter(Boolean)) {
    // The first label starts at its point; the others center on theirs.
    const left = p === points[0] ? p.x + 2 : p.x - width / 2;
    const right = left + width;
    if (taken.some((t) => left < t.right + 2 && t.left < right + 2)) continue;
    const clear = (offset) =>
      !marks.some(({ x, y }) =>
        // A mark on the point itself belongs to this line or its twin.
        !(x === p.x && Math.abs(y - p.y) < 4) &&
        x > left - 4 && x < right + 4 &&
        y > p.y + offset - fontSize - 3 && y < p.y + offset + 5);
    const offset = [ABOVE, BELOW].find(clear) ?? (p === selected ? ABOVE : null);
    if (offset == null) continue;
    placed.set(p.year, offset);
    taken.push({ left, right });
  }
  return placed;
}

/** The trend chart, drawn at the width of the column it sits in. */
export function TrendChart(props) {
  const [ref, shown] = useShownWidth();
  return (
    <div ref={ref}>
      <TrendDrawing {...props} shown={shown} />
    </div>
  );
}

/**
 * Multi-series SVG trend chart. ``series[].breaks`` lists the years a line
 * must not join; ``breakMarks`` letters those gaps for the note below. Only
 * ``selectableYears`` answer a click.
 */
export function TrendDrawing({
  shown,
  years,
  series,
  breakMarks = [],
  selectedYear = null,
  selectableYears = years,
  onSelectYear = null,
}) {
  const {
    compact, long, width, height, pad, plotW, yearGap, staggered, fontSizeYear,
  } = trendFrame(shown, years.length);
  const fontSizeAxis = compact ? "12" : "11";
  const fontSizeLabel = compact ? "12" : "11";
  const plotH = height - pad.top - pad.bottom;

  const allVals = series.flatMap((s) =>
    s.values.filter((v) => v !== null && v !== undefined && !Number.isNaN(v)),
  );
  const safeVals = allVals.length ? allVals : [6, 16];
  const dataMin = Math.min(...safeVals);
  const dataMax = Math.max(...safeVals);
  const rawMin = Math.max(0, dataMin - 1.0);
  const rawMax = Math.max(rawMin + 3, dataMax + 1.2);
  const NICE_STEPS = [1, 2, 5, 10, 20];
  let step = 20;
  let minV = 0;
  let maxV = 20;
  for (const s of NICE_STEPS) {
    const lo = Math.max(0, Math.floor(rawMin / s) * s);
    const hi = Math.ceil(rawMax / s) * s;
    const count = Math.round((hi - lo) / s);
    if (count >= 3 && count <= 6) {
      step = s;
      minV = lo;
      maxV = hi;
      break;
    }
  }
  const range = Math.max(maxV - minV, step);

  const xOf = (idx) =>
    pad.left + (years.length > 1 ? (idx / (years.length - 1)) * plotW : plotW / 2);
  const yOf = (val) => pad.top + plotH - ((val - minV) / range) * plotH;

  const yTicks = Array.from(
    { length: Math.round((maxV - minV) / step) + 1 },
    (_, i) => minV + i * step,
  );

  // Compute collision-free right-edge end labels for dashed reference lines
  const endLabels = series
    .map((s) => {
      const lastIdx = s.values.length - 1;
      const v = s.values[lastIdx];
      return v == null ? null : { name: s.name, color: s.color, dashed: s.dashed, v, y: yOf(v) };
    })
    .filter(Boolean)
    .sort((a, b) => a.y - b.y);
  for (let i = 1; i < endLabels.length; i++) {
    if (endLabels[i].y - endLabels[i - 1].y < 14) {
      endLabels[i].y = endLabels[i - 1].y + 14;
    }
  }

  const selectable = (yr) => Boolean(onSelectYear) && selectableYears.includes(yr);
  const pickProps = (yr) => ({
    "aria-hidden": true,
    ...(selectable(yr) && { style: { cursor: "pointer" }, onClick: () => onSelectYear(yr) }),
  });

  return (
    <div>
      <div style={{ display: "flex", gap: 16, flexWrap: "wrap", marginBottom: 6, fontSize: "0.8rem" }}>
        {series.map((s) => (
          <span key={s.name} style={{ display: "inline-flex", alignItems: "center", gap: 6 }}>
            <span
              style={{
                width: 14,
                height: 3,
                background: s.color,
                display: "inline-block",
                borderRadius: 2,
                flexShrink: 0,
              }}
            />
            <strong>{s.name}</strong>
          </span>
        ))}
      </div>
      <svg
        role="img"
        aria-label="Poverty rates over time"
        viewBox={`0 0 ${width} ${height}`}
        style={{ width: "100%", height: "auto", display: "block" }}
      >
        <desc>Lines show rates by year. Use the Year menu to change the selected year.</desc>
        {breakMarks.map((b) => {
          const from = xOf(years.indexOf(b.from));
          const to = xOf(years.indexOf(b.to));
          return (
            <g key={b.letter}>
              <rect
                x={from + 1.5}
                y={pad.top}
                width={to - from - 3}
                height={plotH}
                fill="#e9eef4"
              />
              <text
                x={(from + to) / 2}
                y={pad.top - 9}
                textAnchor="middle"
                fontSize={fontSizeLabel}
                fontWeight="700"
                fill="#475569"
              >
                {b.letter}
              </text>
            </g>
          );
        })}
        {yTicks.map((t) => (
          <g key={t}>
            <line
              x1={pad.left}
              x2={width - pad.right}
              y1={yOf(t)}
              y2={yOf(t)}
              stroke="#e2e8f0"
              strokeWidth="1"
            />
            <text
              x={pad.left - 8}
              y={yOf(t) + 4}
              textAnchor="end"
              fontSize={fontSizeAxis}
              fill="#64748b"
            >
              {t.toFixed(0)}%
            </text>
          </g>
        ))}
        {years.map((yr, i) => {
          const isSel = selectedYear === yr;
          return (
            <g key={yr} {...pickProps(yr)}>
              {/* The whole column answers a tap, not only the small dot. */}
              {selectable(yr) && (
                <rect
                  x={xOf(i) - yearGap / 2}
                  y={pad.top}
                  width={yearGap}
                  height={height - pad.top}
                  fill="transparent"
                />
              )}
              {isSel && (
                <line
                  x1={xOf(i)}
                  x2={xOf(i)}
                  y1={pad.top}
                  y2={pad.top + plotH}
                  stroke="#0d9488"
                  strokeOpacity="0.35"
                  strokeWidth="1.5"
                  strokeDasharray="3 3"
                />
              )}
              <text
                x={xOf(i)}
                y={height - (staggered && i % 2 === 0 ? 22 : 8)}
                textAnchor="middle"
                fontSize={fontSizeYear}
                fontWeight={isSel ? "700" : "400"}
                fill={isSel ? "#0f766e" : "#475569"}
              >
                {yr}
              </text>
            </g>
          );
        })}
        {(() => {
          const solidCount = series.filter((s) => !s.dashed).length;
          const lines = series.map((s) =>
            unbrokenRuns(years, s.values, s.breaks).map((run) =>
              run.map((p) => ({ ...p, x: xOf(p.index), y: yOf(p.value) }))));
          // Each point and three steps toward the next one in its run.
          const marks = lines.flat().flatMap((run) =>
            run.flatMap((p, i) => {
              const next = run[i + 1] ?? p;
              return [0, 0.25, 0.5, 0.75].map((t) => ({
                x: p.x + t * (next.x - p.x), y: p.y + t * (next.y - p.y),
              }));
            }));
          return series.map((s, index) => {
            const runs = lines[index];
            const pts = runs.flat();
            if (pts.length === 0) return null;
            const d = runs
              .map((run) =>
                run
                  .map((p, i) =>
                    `${i === 0 ? "M" : "L"} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`)
                  .join(" "),
              )
              .join(" ");
            // The last point's rate sits at the right edge instead.
            const inside = !s.dashed && solidCount === 1 ? pts.slice(0, -1) : [];
            const labelled = long
              ? placeLabels(inside, marks, selectedYear, Number(fontSizeLabel))
              : new Map(inside.map((p) => [p.year, ABOVE]));
            return (
              <g key={s.name}>
                <path
                  d={d}
                  fill="none"
                  stroke={s.color}
                  strokeWidth={s.dashed ? 2 : 3}
                  strokeDasharray={s.dashed ? "5 4" : undefined}
                  pointerEvents="none"
                />
                {pts.map((p, i) => {
                  const isSel = selectedYear === p.year;
                  return (
                  <g
                    key={p.year}
                    {...pickProps(p.year)}
                  >
                    <circle
                      cx={p.x}
                      cy={p.y}
                      r={s.dashed ? (isSel ? 4 : 3) : isSel ? 5.6 : 4.2}
                      fill={s.color}
                      stroke={isSel && !s.dashed ? "#ffffff" : undefined}
                      strokeWidth={isSel && !s.dashed ? 1.8 : undefined}
                    >
                      <title>{`${s.name} (${p.year}): ${p.value.toFixed(2)}%`}</title>
                    </circle>
                    {labelled.has(p.year) && (
                      <text
                        x={i === 0 ? p.x + 2 : p.x}
                        y={p.y + labelled.get(p.year)}
                        textAnchor={i === 0 ? "start" : "middle"}
                        fontSize={fontSizeLabel}
                        fontWeight="700"
                        fill={labelColors[s.color] ?? s.color}
                        stroke="#ffffff"
                        strokeWidth="3.5"
                        paintOrder="stroke"
                        pointerEvents="none"
                      >
                        {p.value.toFixed(2)}%
                      </text>
                    )}
                  </g>
                  );
                })}
              </g>
            );
          });
        })()}
        {endLabels.map((el) => (
          <text
            key={el.name}
            x={width - pad.right + 8}
            y={el.y + 4}
            textAnchor="start"
            fontSize={compact ? "11.5" : "10.5"}
            fontWeight={el.dashed ? "600" : "700"}
            fill={labelColors[el.color] ?? el.color}
          >
            {el.dashed ? el.v.toFixed(1) : el.v.toFixed(2)}%
          </text>
        ))}
      </svg>
    </div>
  );
}

/** ``label`` on one line of at most ``width`` characters, or on two. */
export function labelLines(label, width = 44) {
  if (label.length <= width) return [label];
  const cut = label.lastIndexOf(" ", width);
  return [label.slice(0, cut), label.slice(cut + 1)];
}

/**
 * Horizontal diverging bar chart for Shapley / Waterfall / Trend Divergence / Marginal effects.
 */
export function DivergingBarChart({ items, unitSuffix = " pp" }) {
  return (
    <>
      <DivergingBars items={items} unitSuffix={unitSuffix} />
      <BarTable items={items} changes />
    </>
  );
}

function BarTable({ items, changes = false }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" className="text-btn" aria-expanded={open} onClick={() => setOpen(!open)}>
        {open ? "Hide data table −" : "View data table +"}
      </button>
      <div className="table-scroll" hidden={!open}>
        <table className="clean-table">
          <thead>
            <tr>
              <th>{changes ? "Factor" : "Price index"}</th>
              <th className="num">{changes ? "Change in percentage points" : "Poverty rate"}</th>
            </tr>
          </thead>
          <tbody>
            {items.map(({ key, label, value }) => (
              <tr key={key ?? label}>
                <th scope="row">{label}</th>
                <td className="num">
                  {changes && value >= 0 ? "+" : ""}{value.toFixed(2)}{changes ? "" : "%"}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </>
  );
}

function DivergingBars({ items, unitSuffix }) {
  const compact = useIsCompactViewport();
  const maxAbs = Math.max(0.5, ...items.map((it) => Math.abs(it.value)));

  if (compact) {
    return (
      <div className="compact-bar-list">
        {items.map((it) => {
          const pct = Math.min(50, (Math.abs(it.value) / maxAbs) * 48);
          const isPos = it.value >= 0;
          const color = isPos ? "#dc2626" : "#0f766e";
          return (
            <div className="compact-bar-row" key={it.label}>
              <div className="compact-bar-meta">
                <span className="compact-bar-label">{it.label}</span>
                <span className="compact-bar-val" style={{ color }}>
                  {it.value >= 0 ? "+" : ""}
                  {it.value.toFixed(2)}
                  {unitSuffix}
                </span>
              </div>
              <div className="compact-div-track">
                <div className="compact-div-axis" />
                <div
                  className="compact-div-fill"
                  style={{
                    background: color,
                    left: isPos ? "50%" : `${50 - pct}%`,
                    width: `${Math.max(pct, 0.8)}%`,
                  }}
                />
              </div>
            </div>
          );
        })}
      </div>
    );
  }

  const rowH = 30;
  const labelW = 310;
  const chartW = 380;
  const valW = 72;
  const width = labelW + chartW + valW;
  const height = items.length * rowH + 16;
  const zeroX = labelW + chartW / 2;
  const halfW = chartW / 2 - 10;

  return (
    <svg
      role="img"
      aria-label="Changes in the poverty rate"
      viewBox={`0 0 ${width} ${height}`}
      style={{ width: "100%", height: "auto", display: "block" }}
    >
      <desc>Bars show changes in percentage points. Decreases extend left and increases extend right.</desc>
      <line x1={zeroX} x2={zeroX} y1={4} y2={height - 8} stroke="#94a3b8" strokeWidth="1" />
      {items.map((it, idx) => {
        const y = idx * rowH + 8;
        const barW = (Math.abs(it.value) / maxAbs) * halfW;
        const isPos = it.value >= 0;
        const x = isPos ? zeroX : zeroX - barW;
        const color = isPos ? "#dc2626" : "#0f766e";
        const lines = labelLines(it.label);
        return (
          <g key={it.label}>
            <text
              textAnchor="end"
              fontSize="11.5"
              fill="#1e293b"
            >
              {lines.map((line, i) => (
                <tspan key={line} x={labelW - 10} y={y + 15 + 13 * (i - (lines.length - 1) / 2)}>
                  {line}
                </tspan>
              ))}
            </text>
            <rect x={x} y={y + 3} width={Math.max(barW, 1)} height={16} rx={3} fill={color} opacity="0.88" />
            <text
              x={width - 4}
              y={y + 15}
              textAnchor="end"
              fontSize="11.5"
              fontWeight="600"
              fill={color}
            >
              {it.value >= 0 ? "+" : ""}
              {it.value.toFixed(2)}
              {unitSuffix}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

/**
 * Horizontal comparison bar chart across inflation indices.
 */
export function HorizontalBarChart({ items, highlightKey }) {
  return (
    <>
      <HorizontalBars items={items} highlightKey={highlightKey} />
      <BarTable items={items} />
    </>
  );
}

function HorizontalBars({ items, highlightKey }) {
  const compact = useIsCompactViewport();
  const maxVal = Math.max(1, ...items.map((it) => it.value));
  const span = Math.max(maxVal, 1);

  if (compact) {
    return (
      <div className="compact-bar-list">
        {items.map((it) => {
          const pct = Math.max(2, (it.value / span) * 100);
          const isHi = it.key === highlightKey;
          const fill = isHi
            ? "#0f766e"
            : it.category === "aggregate"
              ? "#2563eb"
              : "#8796ab";
          return (
            <div className="compact-bar-row" key={it.key}>
              <div className="compact-bar-meta">
                <span
                  className="compact-bar-label"
                  style={{ fontWeight: isHi ? 700 : 400, color: isHi ? "#0f766e" : undefined }}
                >
                  {it.label}
                </span>
                <span className="compact-bar-val" style={{ color: isHi ? "#0f766e" : "#334155" }}>
                  {it.value.toFixed(2)}%
                </span>
              </div>
              <div className="compact-hbar-track">
                <div
                  className="compact-hbar-fill"
                  style={{ width: `${pct}%`, background: fill }}
                />
              </div>
            </div>
          );
        })}
      </div>
    );
  }

  const rowH = 24;
  const labelW = 245;
  const chartW = 430;
  const valW = 68;
  const width = labelW + chartW + valW;
  const height = items.length * rowH + 14;

  return (
    <svg
      role="img"
      aria-label="Poverty rates by price index"
      viewBox={`0 0 ${width} ${height}`}
      style={{ width: "100%", height: "auto", display: "block" }}
    >
      <desc>Longer bars show higher poverty rates under different measures of inflation.</desc>
      {items.map((it, idx) => {
        const y = idx * rowH + 6;
        const w = Math.max(2, (it.value / span) * (chartW - 12));
        const isHi = it.key === highlightKey;
        const fill = isHi
          ? "#0f766e"
          : it.category === "aggregate"
            ? "#2563eb"
            : "#8796ab";
        return (
          <g key={it.key}>
            <text
              x={labelW - 8}
              y={y + 14}
              textAnchor="end"
              fontSize="11"
              fontWeight={isHi ? "700" : "400"}
              fill={isHi ? "#0f766e" : "#1e293b"}
            >
              {it.label.length > 36 ? it.label.slice(0, 34) + "…" : it.label}
            </text>
            <rect x={labelW} y={y + 3} width={w} height={14} rx={3} fill={fill} />
            <text
              x={width - 4}
              y={y + 14}
              textAnchor="end"
              fontSize="11"
              fontWeight="600"
              fill={isHi ? "#0f766e" : "#334155"}
            >
              {it.value.toFixed(2)}%
            </text>
          </g>
        );
      })}
    </svg>
  );
}
