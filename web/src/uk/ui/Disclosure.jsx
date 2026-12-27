import React from "react";
import { Icon, cx, hasContent } from "./Icon.jsx";

/**
 * Native <details> disclosure: keyboard and screen-reader support with no
 * state. ``compact`` is the teal text-link style used for "About this
 * chart" (its default title); otherwise it is a bordered card. Callers
 * pass "About this page", "About this table", "Show the table" or "Show
 * all checks" as the title.
 */
export function Disclosure({
  title,
  icon = "info",
  preview,
  defaultOpen = false,
  compact = false,
  id,
  className = "",
  children,
}) {
  return (
    <details
      className={cx("uk-disclosure", compact && "uk-disclosure-compact", className)}
      id={id}
      open={defaultOpen || undefined}
    >
      <summary className="uk-disclosure-summary">
        <Icon icon={icon} size="md" className="uk-disclosure-icon" />
        <span className="uk-disclosure-label">
          <span className="uk-disclosure-title">
            {hasContent(title) ? title : compact ? "About this chart" : null}
          </span>
          {hasContent(preview) && (
            <span className="uk-disclosure-preview">{preview}</span>
          )}
        </span>
        <Icon icon="chevronDown" size="md" className="uk-disclosure-chevron" />
      </summary>
      <div className="uk-disclosure-content">{children}</div>
    </details>
  );
}
