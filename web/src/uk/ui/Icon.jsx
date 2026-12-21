import React from "react";
import { resolveIcon } from "./icons.js";

export const cx = (...parts) => parts.filter(Boolean).join(" ");

/**
 * One icon. ``icon`` is a UK_ICONS key or a lucide component; sizes are
 * CSS tokens (xs, sm, md, lg, xl). Decorative unless ``label`` is given.
 */
export function Icon({ icon, size = "md", className = "", label }) {
  const I = resolveIcon(icon);
  const cls = cx("uk-icon", `uk-icon-${size}`, icon === "loading" && "uk-spin", className);
  if (label) {
    return <I className={cls} role="img" aria-label={label} focusable="false" />;
  }
  return <I className={cls} aria-hidden="true" focusable="false" />;
}

const BADGE_ICON_SIZE = { sm: "sm", md: "md", lg: "lg", xl: "xl" };

/** An icon centred in a tinted square or circle (always decorative). */
export function IconBadge({
  icon,
  tone = "accent",
  size = "md",
  shape = "rounded",
  className = "",
}) {
  return (
    <span
      className={cx(
        "uk-icon-badge",
        `uk-tone-${tone}`,
        `uk-icon-badge-${size}`,
        `uk-icon-badge-${shape}`,
        className,
      )}
      aria-hidden="true"
    >
      <Icon icon={icon} size={BADGE_ICON_SIZE[size] || "md"} />
    </span>
  );
}

/** Whether a children value renders anything (arrays, null, false, ""). */
export function hasContent(node) {
  if (node == null || node === false || node === true || node === "") {
    return false;
  }
  if (Array.isArray(node)) return node.some(hasContent);
  return true;
}
