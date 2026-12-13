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
        <p className="uk-takeaway-sentence">{children}</p>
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
 * Short bullets, each with an icon, in place of a paragraph.
 * items: [{ key, icon, text, tone }]; falsy items are skipped.
 * ``columns``: "1" or "2" (two columns above 900px).
 */
export function IconBullets({ items, columns = "1", className = "" }) {
  const list = (items || []).filter((it) => it && hasContent(it.text));
  if (!list.length) return null;
  return (
    <ul className={cx("uk-bullets", `uk-bullets-${columns}`, className)}>
      {list.map((it, i) => (
        <li key={it.key ?? (typeof it.text === "string" ? it.text : i)} className="uk-bullet">
          <IconBadge icon={it.icon || "info"} tone={it.tone || "accent"} size="sm" shape="circle" />
          <span className="uk-bullet-text">{it.text}</span>
        </li>
      ))}
    </ul>
  );
}
