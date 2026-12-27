import React from "react";
import { Icon, cx, hasContent } from "./Icon.jsx";

// kind -> [label, compact label, icon key, tooltip without a publisher]
const KINDS = Object.freeze({
  pe: ["PolicyEngine", "PE", "engineUk", "PolicyEngine estimate on the data this page names"],
  "pe-approx": [
    "PolicyEngine (approximation)",
    "PE (approx.)",
    "engineUk",
    "PolicyEngine approximation on the data this page names",
  ],
  official: ["Official", "Official", "published", "Published official statistic"],
  published: ["Published", "Published", "published", "Published figure, not an official statistic"],
});

/** The kinds SourceTag knows. */
export const SOURCE_KINDS = Object.freeze(Object.keys(KINDS));

/** Column headers for the two number sources and their gap. */
export const SOURCE_HEADERS = Object.freeze({
  pe: "PolicyEngine",
  official: "Official",
  gap: "PolicyEngine minus official",
});

function tooltip(kind, publisher) {
  const base = (KINDS[kind] || KINDS.pe)[3];
  return hasContent(publisher) ? `${base}: ${publisher}` : base;
}

/**
 * Where a number comes from, as a small pill: a teal "PolicyEngine" tag
 * (cpu icon) for model estimates, "PolicyEngine
 * (approximation)" for approximations, and a grey "Official" tag
 * (landmark icon) for published statistics, with the publisher (DWP HBAI,
 * Scottish Government, DESNZ, ...) in the tooltip and for screen readers.
 * ``compact`` shortens the label for table cells ("PE", "Official").
 * ``children`` (a value or a period) follow the label inside the pill.
 */
export function SourceTag({ kind = "pe", publisher, compact = false, children, className = "" }) {
  const k = KINDS[kind] ? kind : "pe";
  const [label, short, icon] = KINDS[k];
  const official = k === "official" || k === "published";
  return (
    <span
      className={cx(
        "uk-source-tag",
        official ? "uk-source-tag-official" : "uk-source-tag-pe",
        compact && "uk-source-tag-compact",
        className,
      )}
      title={tooltip(k, publisher)}
    >
      <Icon icon={icon} size="xs" />
      <span className="uk-source-tag-text">{compact ? short : label}</span>
      {hasContent(children) && <span className="uk-source-tag-value uk-num">{children}</span>}
      {hasContent(publisher) && (
        <span className="uk-visually-hidden">{`, ${publisher}`}</span>
      )}
    </span>
  );
}

/**
 * Legend entries naming the two sources, for Legend({ items }). Pass the
 * official publisher to name it ("Official: DWP HBAI").
 */
export function sourceLegendItems({ pe = true, approx = false, official = true, publisher } = {}) {
  return [
    pe && { label: "PolicyEngine estimate", icon: "engineUk" },
    approx && { label: "PolicyEngine (approximation)", icon: "approximation" },
    official && {
      label: hasContent(publisher) ? `Official: ${publisher}` : "Official statistic",
      icon: "published",
    },
  ].filter(Boolean);
}

/** A row of SourceTags, the legend form used under a card title. */
export function SourceKey({ kinds = ["pe", "official"], publisher, className = "" }) {
  const list = (kinds || []).filter((k) => KINDS[k]);
  if (!list.length) return null;
  return (
    <span className={cx("uk-source-key", className)} aria-label="Number sources">
      {list.map((k) => (
        <SourceTag key={k} kind={k} publisher={k === "official" ? publisher : undefined} />
      ))}
    </span>
  );
}
