import React from "react";
import { Icon, IconBadge, cx, hasContent } from "./Icon.jsx";

/**
 * A grid of small fact tiles (versions, hashes, counts).
 * items: [{ key, icon, label, value, mono, title, chip }]; items whose
 * value is null or undefined are skipped. Long mono values are cut by CSS
 * with the full value in ``title`` (defaults to the value when a string).
 */
export function FactGrid({ items, className = "" }) {
  const list = (items || []).filter((it) => it && it.value != null && it.value !== "");
  if (!list.length) return null;
  return (
    <dl className={cx("uk-fact-grid", className)}>
      {list.map((it) => (
        <div key={it.key ?? String(it.label)} className="uk-fact">
          <IconBadge icon={it.icon || "info"} size="sm" />
          <div className="uk-fact-text">
            <dt className="uk-fact-label">{it.label}</dt>
            <dd
              className={cx("uk-fact-value", it.mono && "uk-fact-mono")}
              title={it.title ?? (typeof it.value === "string" ? it.value : undefined)}
            >
              {it.value}
            </dd>
            {hasContent(it.chip) && <dd className="uk-fact-chip">{it.chip}</dd>}
          </div>
        </div>
      ))}
    </dl>
  );
}

/**
 * Single-choice filter pills with icons and counts.
 * options: [{ id, label, icon, count }]
 */
export function FilterPills({ options, value, onChange, ariaLabel, className = "" }) {
  const list = (options || []).filter(Boolean);
  if (!list.length) return null;
  return (
    <div role="group" aria-label={ariaLabel} className={cx("uk-filter-pills", className)}>
      {list.map((o) => {
        const active = o.id === value;
        return (
          <button
            key={o.id}
            type="button"
            className={cx("uk-chip uk-chip-btn uk-filter-pill", active && "active")}
            aria-pressed={active}
            onClick={() => onChange?.(o.id)}
          >
            {o.icon && <Icon icon={o.icon} size="xs" />}
            <span className="uk-chip-text">{o.label}</span>
            {o.count != null && <span className="uk-filter-count uk-num">{o.count}</span>}
          </button>
        );
      })}
    </div>
  );
}
