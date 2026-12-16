import React from "react";
import { Disclosure } from "./Disclosure.jsx";
import { Icon, IconBadge, cx, hasContent } from "./Icon.jsx";
import { PeMark } from "./PeMark.jsx";
import { SourceKey } from "./SourceTag.jsx";
import { SourceChip } from "./Status.jsx";
import { Takeaway } from "./Story.jsx";

/** PolicyEngine mark and wordmark, bottom right of a chart card. */
export function PeWatermark({ className = "" }) {
  return (
    <span className={cx("uk-watermark", className)} aria-hidden="true">
      <PeMark className="uk-watermark-mark" />
      <span className="uk-watermark-word">PolicyEngine</span>
    </span>
  );
}

/**
 * Chart key. items: [{ label, color, shape, icon }] where color is a CSS
 * value such as "var(--primary)" and shape is dot | line | dash | ring | bar.
 */
export function Legend({ items, ariaLabel = "Legend", className = "" }) {
  const list = (items || []).filter(Boolean);
  if (!list.length) return null;
  return (
    <ul className={cx("uk-legend", className)} aria-label={ariaLabel}>
      {list.map((it) => (
        <li key={String(it.label)} className="uk-legend-item">
          {it.icon ? (
            <Icon icon={it.icon} size="sm" className="uk-legend-icon" />
          ) : (
            <span
              className={cx("uk-legend-swatch", `uk-legend-${it.shape || "dot"}`)}
              style={it.color ? { "--swatch": it.color } : undefined}
              aria-hidden="true"
            />
          )}
          <span>{it.label}</span>
        </li>
      ))}
    </ul>
  );
}

/**
 * Card for a chart or table: icon title, actions, an optional takeaway
 * sentence, legend, body, an optional "Show the table" disclosure, notes,
 * and a foot with "About this chart", the source and the watermark.
 * ``source`` is a {title, url} source (or pass ``sourceRecord``).
 * ``sources`` tags where the numbers come from: an array of SourceTag
 * kinds (["pe", "official"]) or { kinds, publisher }.
 */
export function ChartCard({
  id,
  icon = "chartBar",
  title,
  subtitle,
  badge,
  actions,
  legend,
  about,
  aboutTitle = "About this chart",
  notes,
  watermark = true,
  level = 3,
  takeaway,
  source,
  sourceRecord,
  sources,
  table,
  tableTitle = "Show the table",
  className = "",
  children,
}) {
  const H = level === 2 ? "h2" : "h3";
  const showAbout = hasContent(about);
  const showSource = Boolean(source || sourceRecord);
  return (
    <section className={cx("uk-card uk-chart-card", className)} aria-labelledby={id}>
      <header className="uk-chart-head">
        <IconBadge icon={icon} size="md" />
        <div className="uk-chart-titles">
          <H id={id} className={cx(level === 2 ? "uk-h2" : "uk-h3", "uk-chart-title")}>
            {title}
            {hasContent(badge) && <> {badge}</>}
          </H>
          {hasContent(subtitle) && <p className="chart-sub uk-chart-sub">{subtitle}</p>}
          {sources && (
            <SourceKey
              kinds={Array.isArray(sources) ? sources : sources.kinds}
              publisher={Array.isArray(sources) ? undefined : sources.publisher}
              className="uk-chart-sources"
            />
          )}
        </div>
        {hasContent(actions) && <div className="uk-chart-actions">{actions}</div>}
      </header>
      {hasContent(takeaway) && <Takeaway size="sm">{takeaway}</Takeaway>}
      {hasContent(legend) && <div className="uk-chart-legend">{legend}</div>}
      <div className="uk-chart-body">{children}</div>
      {hasContent(table) && (
        <Disclosure icon="showTable" title={tableTitle} className="uk-chart-table">
          {table}
        </Disclosure>
      )}
      {hasContent(notes) && <div className="uk-chart-notes">{notes}</div>}
      {(showAbout || showSource || watermark) && (
        <footer className="uk-chart-foot">
          {showAbout && (
            <Disclosure compact icon="about" title={aboutTitle}>
              {about}
            </Disclosure>
          )}
          <span className="uk-chart-foot-end">
            {showSource && <SourceChip source={source} record={sourceRecord} />}
            {watermark && <PeWatermark />}
          </span>
        </footer>
      )}
    </section>
  );
}
