import React from "react";
import { Icon, IconBadge, cx, hasContent } from "./Icon.jsx";

/** White card on the grey page. ``accent``: teal left rule; ``flush``: no padding. */
export function Card({
  as: Tag = "section",
  accent = false,
  flush = false,
  className = "",
  children,
  ...rest
}) {
  return (
    <Tag
      className={cx("uk-card", accent && "uk-card-accent", flush && "uk-card-flush", className)}
      {...rest}
    >
      {children}
    </Tag>
  );
}

/** Landing hero: eyebrow, big title, body, chips and an optional aside. */
export function Hero({ icon, eyebrow, title, titleId, chips, children, aside, className = "" }) {
  return (
    <section
      className={cx("uk-card uk-card-accent uk-hero", className)}
      aria-labelledby={titleId}
    >
      <div className="uk-hero-main">
        {hasContent(eyebrow) && (
          <div className="uk-hero-eyebrow">
            {icon && <Icon icon={icon} size="sm" />}
            <span>{eyebrow}</span>
          </div>
        )}
        <h2 id={titleId} className="uk-hero-title">
          {title}
        </h2>
        {hasContent(children) && <div className="uk-hero-body">{children}</div>}
        {hasContent(chips) && <div className="uk-hero-chips">{chips}</div>}
      </div>
      {hasContent(aside) && <div className="uk-hero-aside">{aside}</div>}
    </section>
  );
}

/** Section heading with a circular icon badge, subtitle and actions. */
export function SectionHeader({
  icon,
  title,
  subtitle,
  id,
  level = 2,
  badge,
  actions,
  tone = "accent",
  className = "",
}) {
  const H = level === 3 ? "h3" : "h2";
  return (
    <div className={cx("uk-section-header", className)}>
      <IconBadge icon={icon} tone={tone} shape="circle" size="lg" />
      <div className="uk-section-header-text">
        <H id={id} className={cx(level === 3 ? "uk-h3" : "uk-h2", "uk-section-title")}>
          {title}
          {hasContent(badge) && <> {badge}</>}
        </H>
        {hasContent(subtitle) && <p className="uk-section-subtitle">{subtitle}</p>}
      </div>
      {hasContent(actions) && <div className="uk-section-actions">{actions}</div>}
    </div>
  );
}

/** A white strip of controls: start (or children) on the left, end on the right. */
export function Toolbar({ start, end, children, ariaLabel, className = "" }) {
  const left = hasContent(start) ? start : children;
  return (
    <div className={cx("uk-toolbar", className)} role="group" aria-label={ariaLabel}>
      <div className="uk-toolbar-start">{left}</div>
      {hasContent(end) && <div className="uk-toolbar-end">{end}</div>}
    </div>
  );
}

/** Responsive grid of StatTiles. ``columns``: "auto" | "2" | "3" | "4". */
export function StatGrid({ children, columns = "auto", className = "" }) {
  return (
    <div className={cx("uk-stat-grid", `uk-stat-grid-${columns}`, className)}>
      {children}
    </div>
  );
}

/** Main column plus a side panel that drops below under 900px. */
export function DetailLayout({ children, panel, className = "" }) {
  return (
    <div className={cx("uk-detail-layout", className)}>
      <div className="uk-detail-main">{children}</div>
      {hasContent(panel) && <div className="uk-detail-side">{panel}</div>}
    </div>
  );
}

/** Side panel describing the selected row. */
export function DetailPanel({ icon = "info", title, eyebrow, badges, children, empty, className = "" }) {
  const filled = hasContent(children);
  return (
    <aside
      className={cx("uk-detail-panel", className)}
      aria-label={typeof title === "string" ? title : undefined}
    >
      <div className="uk-detail-head">
        <IconBadge icon={icon} size="md" />
        <div className="uk-detail-head-text">
          {hasContent(eyebrow) && <div className="uk-detail-eyebrow">{eyebrow}</div>}
          {hasContent(title) && <div className="uk-detail-title">{title}</div>}
          {hasContent(badges) && <div className="uk-detail-badges">{badges}</div>}
        </div>
      </div>
      <div className="uk-detail-body">
        {filled ? children : hasContent(empty) ? <p className="uk-detail-empty">{empty}</p> : null}
      </div>
    </aside>
  );
}
