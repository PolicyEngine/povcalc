import React from "react";
import { Icon, IconBadge, cx, hasContent } from "./Icon.jsx";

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
 * Bordered box in a tone, with an icon, optional title and actions.
 * tone="safeguard" is the calm data banner: white, slate left rule.
 */
export function Callout({
  tone = "info",
  icon,
  title,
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
        {title && <strong className="uk-callout-title">{title}</strong>}
        {children}
      </div>
      {hasContent(actions) && <div className="uk-callout-actions">{actions}</div>}
    </div>
  );
}

/** One line of muted caption text with an icon. */
export function Note({ icon = "info", children, className = "" }) {
  return (
    <p className={cx("uk-note", className)}>
      <Icon icon={icon} size="sm" />
      <span>{children}</span>
    </p>
  );
}

/** Centred placeholder for a panel with nothing to show. */
export function EmptyState({
  icon = "empty",
  title,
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
      {hasContent(children) && <div className="uk-empty-body">{children}</div>}
      {hasContent(action) && <div className="uk-empty-action">{action}</div>}
    </div>
  );
}
