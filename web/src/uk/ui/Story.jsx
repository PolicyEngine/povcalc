import React from "react";
import { Icon, IconBadge, cx, hasContent } from "./Icon.jsx";

/**
 * The one-sentence key finding at the top of a tab or card. Pass a
 * sentence built from data; when the builder returns null, nothing
 * renders. ``size``: "md" (with a lightbulb badge) or "sm" (in a card).
 */
export function Takeaway({ children, icon = "takeaway", chips, size = "md", id, className = "" }) {
  if (!hasContent(children)) return null;
  return (
    <div className={cx("uk-takeaway", `uk-takeaway-${size}`, className)} id={id}>
      {size !== "sm" && <IconBadge icon={icon} shape="circle" size="lg" />}
      <div className="uk-takeaway-text">
        <p className="uk-takeaway-sentence">
          {size === "sm" && typeof children === "string" && (
            <Icon icon={icon} size="sm" className="uk-takeaway-icon" />
          )}
          {children}
        </p>
        {hasContent(chips) && <div className="uk-takeaway-chips">{chips}</div>}
      </div>
    </div>
  );
}

/**
 * One numbered step of a tab's story: a number circle, a short kicker
 * ("How many") with an icon, a full title, an optional subtitle and
 * actions, then the step's cards. Without ``n`` it is a plain section.
 */
export function StoryStep({
  n,
  kicker,
  icon,
  title,
  subtitle,
  id,
  actions,
  children,
  className = "",
}) {
  const numbered = n != null && n !== "";
  return (
    <section
      className={cx("uk-story-step", numbered && "uk-story-numbered", className)}
      aria-labelledby={id}
    >
      <header className="uk-story-head">
        {numbered ? (
          <span className="uk-story-num" aria-hidden="true">
            {n}
          </span>
        ) : (
          icon && <IconBadge icon={icon} shape="circle" size="lg" className="uk-story-badge" />
        )}
        <div className="uk-story-titles">
          {hasContent(kicker) && (
            <div className="uk-story-kicker">
              {icon && <Icon icon={icon} size="sm" />}
              <span>{kicker}</span>
            </div>
          )}
          <h2 id={id} className="uk-h2 uk-story-title">
            {title}
          </h2>
          {hasContent(subtitle) && <p className="uk-story-subtitle">{subtitle}</p>}
        </div>
        {hasContent(actions) && <div className="uk-story-actions">{actions}</div>}
      </header>
      <div className="uk-story-body">{children}</div>
    </section>
  );
}

/**
 * Icon bullets in place of a paragraph: one idea per bullet, each a short
 * fragment on one line with no closing full stop.
 * items: [{ key, icon, text, tone }]; falsy items are skipped.
 * ``columns``: "1" or "2" (two columns above 900px). ``compact``: a plain
 * icon and small text, for callouts, notes, popovers and table captions.
 */
export function IconBullets({ items, columns = "1", compact = false, className = "" }) {
  const list = (items || []).filter((it) => it && hasContent(it.text));
  if (!list.length) return null;
  return (
    <ul
      className={cx(
        "uk-bullets",
        `uk-bullets-${columns}`,
        compact && "uk-bullets-compact",
        className,
      )}
    >
      {list.map((it, i) => (
        <li key={it.key ?? (typeof it.text === "string" ? it.text : i)} className="uk-bullet">
          {compact ? (
            <Icon icon={it.icon || "info"} size="sm" className="uk-bullet-icon" />
          ) : (
            <IconBadge icon={it.icon || "info"} tone={it.tone || "accent"} size="sm" shape="circle" />
          )}
          <span className="uk-bullet-text">{it.text}</span>
        </li>
      ))}
    </ul>
  );
}

/**
 * Split prose from data (a preset description, an engine notice) into
 * bullet items: one per sentence or semicolon clause, closing full stops
 * dropped. Returns [] for empty text.
 */
export function proseItems(text, icon = "info") {
  if (typeof text !== "string" || !text.trim()) return [];
  return text
    .split(/(?<=[.;])\s+(?=[A-Z(])|;\s+/)
    .map((part) => part.trim().replace(/[.;]$/, ""))
    .filter(Boolean)
    .map((part, i) => ({
      key: `${i}-${part.slice(0, 24)}`,
      icon,
      text: part.charAt(0).toUpperCase() + part.slice(1),
    }));
}
