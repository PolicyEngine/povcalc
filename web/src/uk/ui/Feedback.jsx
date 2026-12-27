import React from "react";
import { Icon, IconBadge, cx, hasContent } from "./Icon.jsx";
import { IconBullets, proseItems } from "./Story.jsx";

/** Small inline pill after a title or in a table cell. */
export function Badge({ icon, tone = "neutral", children, title, ariaLabel, className = "" }) {
  return (
    <span
      className={cx("uk-badge", `uk-tone-${tone}`, className)}
      title={title}
      aria-label={ariaLabel}
    >
      {icon && <Icon icon={icon} size="xs" />}
      {children}
    </span>
  );
}

/** Static information pill. Tones: neutral, accent, info, success, danger, warning, safeguard. */
export function Chip({ icon, tone = "neutral", children, title, className = "" }) {
  return (
    <span className={cx("uk-chip", `uk-tone-${tone}`, className)} title={title}>
      {icon && <Icon icon={icon} size="xs" />}
      <span className="uk-chip-text">{children}</span>
    </span>
  );
}

const STATUS = {
  pass: ["success", "pass"],
  flag: ["danger", "flag"],
  pending: ["neutral", "pending"],
  context: ["neutral", "contextOnly"],
  info: ["info", "info"],
};

/** A Badge with a fixed tone and icon per status. Superseded by StatusChip (Status.jsx); kept for old markup. */
export function StatusPill({ status, children, title, className = "" }) {
  const [tone, icon] = STATUS[status] || STATUS.info;
  return (
    <Badge tone={tone} icon={icon} title={title} className={cx("uk-status-pill", className)}>
      {children}
    </Badge>
  );
}

const CALLOUT_ICONS = {
  info: "info",
  warning: "warning",
  danger: "error",
  success: "pass",
  accent: "info",
  neutral: "info",
  safeguard: "dataSource",
};

/**
 * Bordered box in a tone, with an icon, an optional one-line title, icon
 * bullets (``items``, as IconBullets) and actions. Prefer a title plus
 * ``items`` to a sentence in ``children``.
 * tone="safeguard" is the calm data banner: white, slate left rule.
 */
export function Callout({
  tone = "info",
  icon,
  title,
  items,
  children,
  actions,
  role,
  className = "",
  ...rest
}) {
  return (
    <div className={cx("uk-callout", `uk-tone-${tone}`, className)} role={role} {...rest}>
      <Icon icon={icon || CALLOUT_ICONS[tone] || "info"} size="lg" className="uk-callout-icon" />
      <div className="uk-callout-body">
        {hasContent(title) && <strong className="uk-callout-title">{title}</strong>}
        <IconBullets compact items={items} className="uk-callout-bullets" />
        {children}
      </div>
      {hasContent(actions) && <div className="uk-callout-actions">{actions}</div>}
    </div>
  );
}

/**
 * One line of muted caption text with an icon. Text from data that holds
 * several sentences becomes one icon bullet per sentence.
 */
export function Note({ icon = "info", children, className = "" }) {
  if (typeof children === "string") {
    const items = proseItems(children, icon);
    if (items.length > 1) {
      return <IconBullets compact items={items} className={cx("uk-note-list", className)} />;
    }
    if (items.length === 1) children = items[0].text;
  }
  return (
    <p className={cx("uk-note", className)}>
      <Icon icon={icon} size="sm" />
      <span>{children}</span>
    </p>
  );
}

/**
 * Centred placeholder for a panel with nothing to show: an icon, a
 * one-line title and optional icon bullets (``items``) for the detail.
 */
export function EmptyState({
  icon = "empty",
  title,
  items,
  children,
  action,
  role = "status",
  tone = "neutral",
  className = "",
}) {
  return (
    <div className={cx("uk-empty", className)} role={role}>
      <IconBadge icon={icon} tone={tone} size="lg" shape="circle" />
      {title && <div className="uk-empty-title">{title}</div>}
      <IconBullets compact items={items} className="uk-empty-bullets" />
      {hasContent(children) && <div className="uk-empty-body">{children}</div>}
      {hasContent(action) && <div className="uk-empty-action">{action}</div>}
    </div>
  );
}
