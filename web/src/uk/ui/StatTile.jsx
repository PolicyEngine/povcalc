import React from "react";
import { IconBadge, cx, hasContent } from "./Icon.jsx";
import { DeltaChip } from "./Status.jsx";

/**
 * Icon + label, a formatted value, an optional sub line, a delta chip and
 * a footer (for a mini bar or a chip). ``value``, ``sub`` and
 * ``deltaText`` arrive formatted; ``delta`` (a number) picks the arrow
 * and direction colour. ``title`` is a tooltip on the label (a longer
 * name, never a caveat). ``size``: sm | md | lg | xl.
 */
export function StatTile({
  icon = "measure",
  label,
  value,
  sub,
  delta,
  deltaText,
  deltaLabel = "vs published",
  badge,
  footer,
  title,
  tone = "accent",
  size = "md",
  className = "",
}) {
  return (
    <div className={cx("uk-stat-tile", `uk-stat-tile-${size}`, className)}>
      <div className="uk-stat-head">
        <IconBadge icon={icon} tone={tone} size={size === "xl" ? "md" : "sm"} />
        <span className="uk-stat-label" title={title}>
          {label}
        </span>
        {hasContent(badge) && badge}
      </div>
      <div className="uk-stat-value">{value}</div>
      {hasContent(sub) && <div className="uk-stat-sub">{sub}</div>}
      {hasContent(deltaText) && (
        <div className="uk-stat-delta">
          <DeltaChip value={delta} text={deltaText} label={deltaLabel} size="sm" />
        </div>
      )}
      {hasContent(footer) && <div className="uk-stat-footer">{footer}</div>}
    </div>
  );
}
