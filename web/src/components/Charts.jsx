import React, { useEffect, useState } from "react";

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

/**
 * Clean multi-series SVG trend chart (2021-2025).
 */
export function TrendChart({
  years,
  series,
  selectedYear = null,
  onSelectYear = null,
  // Optional (UK view): defaults keep the US chart exactly as before.
  formatYear = (yr) => yr,
  tickEvery = 1,
  pointLabels = true,
  showLegend = true,
}) {
  const compact = useIsCompactViewport();
  const width = compact ? 440 : 760;
  const height = compact ? 270 : 295;
  const pad = compact
    ? { top: 24, right: 56, bottom: 30, left: 38 }
    : { top: 24, right: 66, bottom: 34, left: 48 };
  const fontSizeAxis = compact ? "12" : "11";
  const fontSizeLabel = compact ? "12" : "11";
  const plotW = width - pad.left - pad.right;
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

  return (
    <div>
      {showLegend && (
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
                opacity: s.dashed ? 0.75 : 1,
              }}
            />
            <strong>{s.name}</strong>
          </span>
        ))}
      </div>
      )}
      <svg viewBox={`0 0 ${width} ${height}`} style={{ width: "100%", height: "auto", display: "block" }}>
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
          const step = compact ? tickEvery * 2 : tickEvery;
          const showTick =
            step <= 1 || isSel || i === years.length - 1 || (i % step === 0 && years.length - 1 - i >= step / 2);
          return (
            <g
              key={yr}
              style={onSelectYear ? { cursor: "pointer" } : undefined}
              onClick={onSelectYear ? () => onSelectYear(yr) : undefined}
            >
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
              {showTick && (
              <text
                x={xOf(i)}
                y={height - 8}
                textAnchor="middle"
                fontSize={fontSizeAxis}
                fontWeight={isSel ? "700" : "400"}
                fill={isSel ? "#0f766e" : "#475569"}
              >
                {formatYear(yr)}
              </text>
              )}
            </g>
          );
        })}
        {(() => {
          const solidCount = series.filter((s) => !s.dashed).length;
          return series.map((s) => {
            const pts = s.values
              .map((v, i) => (v == null ? null : { x: xOf(i), y: yOf(v), v, yr: years[i] }))
              .filter(Boolean);
            if (pts.length === 0) return null;
            const d = pts
              .map((p, i) => `${i === 0 ? "M" : "L"} ${p.x.toFixed(1)} ${p.y.toFixed(1)}`)
              .join(" ");
            return (
              <g key={s.name}>
                <path
                  d={d}
                  fill="none"
                  stroke={s.color}
                  strokeWidth={s.dashed ? 2 : 3}
                  strokeDasharray={s.dashed ? "5 4" : undefined}
                />
                {pts.map((p, i) => {
                  const isSel = selectedYear === p.yr;
                  return (
                  <g
                    key={i}
                    style={onSelectYear ? { cursor: "pointer" } : undefined}
                    onClick={onSelectYear ? () => onSelectYear(p.yr) : undefined}
                  >
                    <circle
                      cx={p.x}
                      cy={p.y}
                      r={s.dashed ? (isSel ? 4 : 3) : isSel ? 5.6 : 4.2}
                      fill={s.color}
                      stroke={isSel && !s.dashed ? "#ffffff" : undefined}
                      strokeWidth={isSel && !s.dashed ? 1.8 : undefined}
                    >
                      <title>{`${s.name} (${formatYear(p.yr)}): ${p.v.toFixed(2)}%`}</title>
                    </circle>
                    {pointLabels && !s.dashed && solidCount === 1 && i < pts.length - 1 && (
                      <text
                        x={i === 0 ? p.x + 2 : p.x}
                        y={p.y - 9}
                        textAnchor={i === 0 ? "start" : "middle"}
                        fontSize={fontSizeLabel}
                        fontWeight="700"
                        fill={s.color}
                        stroke="#ffffff"
                        strokeWidth="3.5"
                        paintOrder="stroke"
                      >
                        {p.v.toFixed(2)}%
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
            fill={el.color}
          >
            {el.dashed ? el.v.toFixed(1) : el.v.toFixed(2)}%
          </text>
        ))}
      </svg>
    </div>
  );
}

/**
 * Horizontal diverging bar chart for Shapley / Waterfall / Trend Divergence / Marginal effects.
 */
export function DivergingBarChart({ items, unitSuffix = " pp" }) {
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
    <svg viewBox={`0 0 ${width} ${height}`} style={{ width: "100%", height: "auto", display: "block" }}>
      <line x1={zeroX} x2={zeroX} y1={4} y2={height - 8} stroke="#94a3b8" strokeWidth="1" />
      {items.map((it, idx) => {
        const y = idx * rowH + 8;
        const barW = (Math.abs(it.value) / maxAbs) * halfW;
        const isPos = it.value >= 0;
        const x = isPos ? zeroX : zeroX - barW;
        const color = isPos ? "#dc2626" : "#0f766e";
        return (
          <g key={it.label}>
            <text
              x={labelW - 10}
              y={y + 15}
              textAnchor="end"
              fontSize="11.5"
              fill="#1e293b"
            >
              {it.label.length > 44 ? it.label.slice(0, 42) + "…" : it.label}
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
              : "#94a3b8";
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
                  style={{ width: `${pct}%`, background: fill, opacity: isHi ? 1 : 0.85 }}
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
    <svg viewBox={`0 0 ${width} ${height}`} style={{ width: "100%", height: "auto", display: "block" }}>
      {items.map((it, idx) => {
        const y = idx * rowH + 6;
        const w = Math.max(2, (it.value / span) * (chartW - 12));
        const isHi = it.key === highlightKey;
        const fill = isHi
          ? "#0f766e"
          : it.category === "aggregate"
            ? "#2563eb"
            : "#94a3b8";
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
            <rect x={labelW} y={y + 3} width={w} height={14} rx={3} fill={fill} opacity={isHi ? 1 : 0.85} />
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
