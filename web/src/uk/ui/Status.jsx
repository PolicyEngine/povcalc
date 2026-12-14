import React from "react";
import { recordSource } from "../lib/ukData.js";
import { Icon, cx, hasContent } from "./Icon.jsx";
import { IconBullets, proseItems } from "./Story.jsx";
import { statusIcon } from "./icons.js";
import { directionOf, shortSource } from "./story.js";

// status -> [default label, tone]. The icon comes from statusIcon().
// No status is yellow: "explained" uses the warning tone, which is a
// text-colour tone with no yellow fill (uk.css).
const STATUSES = Object.freeze({
  pass: ["Within threshold", "success"],
  passed: ["Passed", "success"],
  failed: ["Failed", "danger"],
  flag: ["Flagged", "danger"],
  explained: ["Flagged, explained", "warning"],
  unexplained: ["No explanation recorded", "danger"],
  context: ["Context only", "neutral"],
  notComparable: ["Not comparable", "neutral"],
  notComputed: ["Not computed", "neutral"],
  differentlyDefined: ["Differently defined", "neutral"],
  referenceOnly: ["Reference only", "neutral"],
  approximation: ["Approximation", "neutral"],
  legOnly: ["Low-income leg only", "neutral"],
  projection: ["Projection", "info"],
  noPublished: ["No official figure yet (projection)", "info"],
  finalTarget: ["Final target", "accent"],
  interimTarget: ["Interim target", "accent"],
  repealed: ["Repealed", "neutral"],
  inForce: ["In force", "accent"],
  official: ["Official HBAI index", "accent"],
  fixedLine: ["Fixed line", "neutral"],
  floatingLine: ["Floating line", "neutral"],
  withheld: ["Withheld", "neutral"],
  pending: ["Not pinned", "neutral"],
  buildTime: ["Computed at build time", "neutral"],
  live: ["Computed live", "neutral"],
});

/** The statuses StatusChip knows, for callers that validate input. */
export const STATUS_KEYS = Object.freeze(Object.keys(STATUSES));

/**
 * A small pill with a fixed label, tone and icon per status. ``children``
 * replaces the label; ``tip`` turns it into an InfoChip with a popover;
 * ``title`` is for a longer name only, never for a caveat.
 */
export function StatusChip({ status, children, title, tip, className = "" }) {
  const [label, tone] = STATUSES[status] || ["", "neutral"];
  const text = hasContent(children) ? children : label;
  const cls = cx("uk-status-chip", `uk-status-${status}`, className);
  if (hasContent(tip)) {
    return (
      <InfoChip icon={statusIcon(status)} tone={tone} tip={tip} className={cls}>
        {text}
      </InfoChip>
    );
  }
  return (
    <span className={cx("uk-chip", `uk-tone-${tone}`, cls)} title={title}>
      <Icon icon={statusIcon(status)} size="xs" />
      <span className="uk-chip-text">{text}</span>
    </span>
  );
}

/** A text tip (or a list of them) as one-idea icon bullets. */
function tipBullets(tip, icon) {
  const parts = (Array.isArray(tip) ? tip : [tip]).filter(Boolean);
  if (!parts.every((p) => typeof p === "string")) return tip;
  const items = parts.flatMap((p, i) =>
    proseItems(p, icon).map((it) => ({ ...it, key: `${i}-${it.key}` })),
  );
  return <IconBullets items={items} compact />;
}

/**
 * A chip that opens a short note on click, tap, keyboard or hover: a
 * native <details>, so it needs no state. Without ``tip`` it is a plain
 * chip. Never place it inside a <button> or <a>.
 */
export function InfoChip({ icon = "info", children, tip, tone = "neutral", className = "" }) {
  if (!hasContent(tip)) {
    return (
      <span className={cx("uk-chip", `uk-tone-${tone}`, className)}>
        <Icon icon={icon} size="xs" />
        <span className="uk-chip-text">{children}</span>
      </span>
    );
  }
  return (
    <details className={cx("uk-info-chip", `uk-tone-${tone}`, className)}>
      <summary className="uk-chip">
        <Icon icon={icon} size="xs" />
        <span className="uk-chip-text">{children}</span>
        <Icon icon="info" size="xs" className="uk-info-chip-mark" />
      </summary>
      <div className="uk-info-pop" role="note">
        {tipBullets(tip, icon)}
      </div>
    </details>
  );
}

const DELTA_ICONS = { up: "deltaUp", down: "deltaDown", flat: "deltaFlat" };

/**
 * A signed change with an arrow, coloured by direction (above / below,
 * not good / bad). ``text`` arrives formatted ("+1.2 pp"); ``value`` (a
 * number) picks the direction. Renders nothing without text.
 */
export function DeltaChip({ value, text, label, title, size = "md", className = "" }) {
  if (!hasContent(text)) return null;
  const dir = directionOf(value);
  return (
    <span className={cx("uk-delta", `uk-delta-${dir}`, `uk-delta-${size}`, className)} title={title}>
      <Icon icon={DELTA_ICONS[dir]} size={size === "sm" ? "xs" : "sm"} />
      <span className="uk-delta-value uk-num">{text}</span>
      {hasContent(label) && <span className="uk-delta-label">{label}</span>}
    </span>
  );
}

/**
 * A short source label with an external-link icon; the full title is in
 * the title attribute. ``source`` is {title, url}; or pass ``record`` and
 * the source is read from it. Nothing when there is no source.
 */
export function SourceChip({ source, record, label, prefix, className = "" }) {
  const src = source || recordSource(record);
  if (!src || (!src.title && !src.url)) return null;
  const text = (
    <>
      {hasContent(prefix) && <span className="uk-source-prefix">{prefix}</span>}
      <span className="uk-source-text">{label || shortSource(src)}</span>
    </>
  );
  if (src.url) {
    return (
      <a
        className={cx("uk-source-chip", className)}
        href={src.url}
        target="_blank"
        rel="noopener noreferrer"
        title={src.title || src.url}
      >
        <Icon icon="source" size="xs" />
        {text}
        <Icon icon="external" size="xs" label="(opens in a new tab)" />
      </a>
    );
  }
  return (
    <span className={cx("uk-source-chip", className)} title={src.title}>
      <Icon icon="source" size="xs" />
      {text}
    </span>
  );
}
