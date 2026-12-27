// CSS bar visuals: lists of rows whose bars are drawn from --v fractions
// (0 to 1). Values arrive formatted (valueText, deltaText); numbers only
// size the bars. Labels wrap and never truncate. Every row reads as text
// ("label, value"), so no hidden table is needed; callers still offer
// the full table in a Disclosure where one exists.
import React from "react";
import { isFiniteNumber } from "../lib/ukData.js";
import { Icon, cx, hasContent } from "./Icon.jsx";
import { DeltaChip } from "./Status.jsx";
import { directionOf } from "./story.js";

const DIR_ICONS = { up: "deltaUp", down: "deltaDown", flat: "deltaFlat" };

/** value / max clamped to [0, 1]; null when either is not usable. */
function frac(value, max) {
  if (!isFiniteNumber(value) || !isFiniteNumber(max) || max <= 0) return null;
  return Math.min(1, Math.max(0, value / max));
}

function maxOf(values) {
  const finite = values.filter(isFiniteNumber).map(Math.abs);
  return finite.length ? Math.max(...finite) : null;
}

function BarLabel({ icon, label, sub, title }) {
  return (
    <>
      {icon && <Icon icon={icon} size="md" className="uk-bar-icon" />}
      <span className="uk-bar-label-text" title={title}>
        {label}
        {hasContent(sub) && <span className="uk-hint">{sub}</span>}
      </span>
    </>
  );
}

/**
 * Horizontal bars, one row per item.
 * rows: [{ key, label, icon, value, valueText, marker, markerText, chips,
 *          sub, muted, title }]
 * ``marker`` draws a thin tick (for example the published figure);
 * ``markerLabel`` names it once under the list. With ``onSelect`` each
 * label is a button (aria-pressed) that selects the row.
 */
export function BarList({
  rows,
  max,
  ariaLabel,
  highlightKey,
  markerLabel,
  onSelect,
  selectedKey,
  className = "",
}) {
  const list = (rows || []).filter(Boolean);
  if (!list.length) return null;
  const top = isFiniteNumber(max) && max > 0
    ? max
    : maxOf(list.flatMap((r) => [r.value, r.marker]));
  const anyMarker = list.some((r) => isFiniteNumber(r.marker));
  return (
    <div className={cx("uk-barlist-wrap", className)}>
      <ul className="uk-barlist" aria-label={ariaLabel}>
        {list.map((r) => {
          const v = frac(r.value, top);
          const m = frac(r.marker, top);
          const selected = selectedKey != null && r.key === selectedKey;
          return (
            <li
              key={r.key ?? String(r.label)}
              className={cx(
                "uk-bar-row",
                highlightKey != null && r.key === highlightKey && "is-highlight",
                r.muted && "is-muted",
                selected && "is-selected",
              )}
            >
              {onSelect ? (
                <button
                  type="button"
                  className="uk-row-btn uk-bar-label"
                  aria-pressed={selected}
                  onClick={() => onSelect(r.key)}
                >
                  <BarLabel icon={r.icon} label={r.label} sub={r.sub} title={r.title} />
                </button>
              ) : (
                <span className="uk-bar-label">
                  <BarLabel icon={r.icon} label={r.label} sub={r.sub} title={r.title} />
                </span>
              )}
              <span className="uk-bar-track" aria-hidden="true">
                {v != null && <span className="uk-bar-fill" style={{ "--v": v }} />}
                {m != null && (
                  <span className="uk-bar-marker" style={{ "--v": m }} title={r.markerText} />
                )}
              </span>
              <span className="uk-bar-value uk-num">{r.valueText}</span>
              <span className="uk-bar-chips">{r.chips}</span>
            </li>
          );
        })}
      </ul>
      {anyMarker && hasContent(markerLabel) && (
        <p className="uk-bar-key">
          <span className="uk-bar-key-marker" aria-hidden="true" />
          <span>{markerLabel}</span>
        </p>
      )}
    </div>
  );
}

/**
 * Signed bars around a centre line: positive values grow right in the
 * "up" colour, negative grow left in the "down" colour, each with an
 * arrow and the signed text. rows: [{ key, label, icon, value, valueText, sub }]
 */
export function DivergingList({ rows, max, ariaLabel, className = "" }) {
  const list = (rows || []).filter(Boolean);
  if (!list.length) return null;
  const top = isFiniteNumber(max) && max > 0 ? max : maxOf(list.map((r) => r.value));
  return (
    <ul className={cx("uk-barlist uk-diverging", className)} aria-label={ariaLabel}>
      {list.map((r) => {
        const dir = directionOf(r.value);
        const v = frac(Math.abs(r.value), top);
        return (
          <li key={r.key ?? String(r.label)} className={cx("uk-bar-row", `is-${dir}`)}>
            <span className="uk-bar-label">
              <BarLabel icon={r.icon} label={r.label} sub={r.sub} />
            </span>
            <span className="uk-bar-track uk-diverging-track" aria-hidden="true">
              {v != null && <span className="uk-bar-fill" style={{ "--v": v }} />}
            </span>
            <span className={cx("uk-bar-value uk-num uk-dir-text", `uk-dir-${dir}`)}>
              <Icon icon={DIR_ICONS[dir]} size="sm" />
              <span>{r.valueText}</span>
            </span>
          </li>
        );
      })}
    </ul>
  );
}

/**
 * A horizontal waterfall: the start bar, every step as a floating segment
 * from the running rate (coloured by sign, with an arrow and the signed
 * change), then the end bar.
 * start, end: { label, value, valueText }
 * steps: [{ key, label, delta, deltaText, valueText, sub }]
 */
export function BridgeChart({ start, steps, end, max, ariaLabel, className = "" }) {
  const list = (steps || []).filter(Boolean);
  if (!start && !end && !list.length) return null;
  let running = isFiniteNumber(start?.value) ? start.value : 0;
  const placed = list.map((s) => {
    const from = running;
    const ok = isFiniteNumber(s.delta);
    const to = ok ? from + s.delta : from;
    running = to;
    return { ...s, from, to, ok };
  });
  const top =
    isFiniteNumber(max) && max > 0
      ? max
      : maxOf([start?.value, end?.value, ...placed.flatMap((p) => [p.from, p.to])]);
  const solidRow = (item, kind) =>
    item && (
      <li key={kind} className={cx("uk-bridge-row", `uk-bridge-${kind}`)}>
        <span className="uk-bridge-label">
          <span className="uk-bar-label-text">{item.label}</span>
          <span className="uk-visually-hidden">: </span>
        </span>
        <span className="uk-bar-track uk-bridge-track" aria-hidden="true">
          {frac(item.value, top) != null && (
            <span className="uk-bridge-solid" style={{ "--v": frac(item.value, top) }} />
          )}
        </span>
        <span className="uk-bridge-value uk-num">
          <strong>{item.valueText}</strong>
        </span>
      </li>
    );
  return (
    <ol className={cx("uk-bridge", className)} aria-label={ariaLabel}>
      {solidRow(start, "start")}
      {placed.map((s, i) => {
        const dir = directionOf(s.delta);
        const lo = Math.min(s.from, s.to);
        const from = frac(s.from, top);
        const left = frac(lo, top);
        const width = frac(Math.abs(s.to - s.from), top);
        return (
          <li key={s.key ?? `${i}-${s.label}`} className={cx("uk-bridge-row uk-bridge-step", `is-${dir}`)}>
            <span className="uk-bridge-label">
              <span className="uk-bar-label-text">
                {s.label}
                {hasContent(s.sub) && <span className="uk-hint">{s.sub}</span>}
              </span>
              <span className="uk-visually-hidden">: </span>
            </span>
            <span
              className="uk-bar-track uk-bridge-track"
              aria-hidden="true"
              style={from != null ? { "--from": from } : undefined}
            >
              {s.ok && left != null && width != null && (
                <span className="uk-bridge-seg" style={{ "--left": left, "--v": width }} />
              )}
            </span>
            <span className="uk-bridge-value uk-num">
              {s.ok ? (
                <span className={cx("uk-dir-text", `uk-dir-${dir}`)}>
                  <Icon icon={DIR_ICONS[dir]} size="sm" />
                  <span>{s.deltaText}</span>
                </span>
              ) : (
                <span className="uk-muted">–</span>
              )}
              {hasContent(s.valueText) && (
                <>
                  <span className="uk-visually-hidden">, </span>
                  <span className="uk-bridge-after">{s.valueText}</span>
                </>
              )}
            </span>
          </li>
        );
      })}
      {solidRow(end, "end")}
    </ol>
  );
}

/**
 * One target row: label, a bar to ``value`` with a labelled marker at
 * ``target``, the value, a DeltaChip for the distance and status chips.
 * The part of the bar beyond the target is hatched (distance, not a
 * judgement).
 */
export function ProgressToTarget({
  label,
  icon,
  value,
  valueText,
  target,
  targetText,
  max,
  chips,
  sub,
  delta,
  deltaText,
  title,
  comparable = true,
  className = "",
}) {
  const top =
    isFiniteNumber(max) && max > 0 ? max : maxOf([value, target]);
  const hasValue = isFiniteNumber(value);
  const hasTarget = isFiniteNumber(target);
  // No excess is drawn against a target the value does not measure.
  const over = comparable && hasValue && hasTarget && value > target;
  const base = over ? target : value;
  const vBase = frac(base, top);
  const vTarget = frac(target, top);
  const vOver = over ? frac(value - target, top) : null;
  return (
    <div className={cx("uk-progress", className)}>
      <div className="uk-progress-head">
        <span className="uk-progress-label" title={title}>
          {icon && <Icon icon={icon} size="md" />}
          <span>
            {label}
            {hasContent(sub) && <span className="uk-hint">{sub}</span>}
          </span>
        </span>
        <span className="uk-progress-value uk-num">{hasValue ? valueText : null}</span>
        <DeltaChip value={delta} text={deltaText} size="sm" />
      </div>
      <div className="uk-progress-track" aria-hidden="true">
        {hasValue && vBase != null && <span className="uk-progress-fill" style={{ "--v": vBase }} />}
        {vOver != null && (
          <span className="uk-progress-over" style={{ "--left": vTarget, "--v": vOver }} />
        )}
        {vTarget != null && (
          <span className="uk-progress-target" style={{ "--v": vTarget }}>
            {hasContent(targetText) && (
              <span className="uk-progress-target-label">Target below {targetText}</span>
            )}
          </span>
        )}
      </div>
      {hasTarget && hasContent(targetText) && (
        <span className="uk-visually-hidden">Target below {targetText}</span>
      )}
      {hasContent(chips) && <div className="uk-progress-chips">{chips}</div>}
    </div>
  );
}

/**
 * A small diverging bar for PolicyEngine minus official: zero in the centre,
 * the gap in its direction colour, and ticks at +/- the review
 * threshold. Decorative: the numbers sit in the adjacent cells; ``title``
 * carries the full text.
 */
export function GapBar({ value, limit, max, title, className = "" }) {
  const top =
    isFiniteNumber(max) && max > 0 ? max : maxOf([value, limit]);
  const dir = directionOf(value);
  const v = frac(Math.abs(value), top);
  const m = frac(Math.abs(limit), top);
  return (
    <span className={cx("uk-gapbar", `is-${dir}`, className)} aria-hidden="true" title={title}>
      {m != null && (
        <>
          <span className="uk-gapbar-limit is-low" style={{ "--v": m }} />
          <span className="uk-gapbar-limit is-high" style={{ "--v": m }} />
        </>
      )}
      {v != null && <span className="uk-gapbar-fill" style={{ "--v": v }} />}
    </span>
  );
}
