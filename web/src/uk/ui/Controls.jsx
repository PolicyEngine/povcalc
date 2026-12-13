import React from "react";
import { PeSelect } from "../../components/PeSelect.jsx";
import { Icon, IconBadge, cx, hasContent } from "./Icon.jsx";

/** Button with optional leading and trailing icons. Variants: outline, primary, ghost, pill. */
export function Button({
  icon,
  iconRight,
  variant = "outline",
  size = "md",
  children,
  className = "",
  ...rest
}) {
  return (
    <button
      type="button"
      className={cx("uk-btn", `uk-btn-${variant}`, `uk-btn-${size}`, className)}
      {...rest}
    >
      {icon && <Icon icon={icon} size={size === "sm" ? "sm" : "md"} />}
      <span className="uk-btn-label">{children}</span>
      {iconRight && (
        <Icon icon={iconRight} size={size === "sm" ? "sm" : "md"} className="uk-btn-icon-right" />
      )}
    </button>
  );
}

/** Square icon-only button; ``label`` is its accessible name and tooltip. */
export function IconButton({ icon, label, variant = "outline", className = "", ...rest }) {
  return (
    <button
      type="button"
      className={cx("uk-btn", `uk-btn-${variant}`, "uk-icon-btn", className)}
      aria-label={label}
      title={label}
      {...rest}
    >
      <Icon icon={icon} size="md" />
    </button>
  );
}

/**
 * The primary tab row. Each tab is a real button whose className is exactly
 * `pov-nav-link ${active ? "active" : ""}` and whose text is its label.
 */
export function TabBar({ tabs, value, onChange, ariaLabel, trailing, className = "" }) {
  return (
    <nav className={cx("pov-nav uk-tabbar", className)} aria-label={ariaLabel}>
      {(tabs || []).map((t) => (
        <button
          key={t.id}
          type="button"
          className={`pov-nav-link ${value === t.id ? "active" : ""}`}
          aria-current={value === t.id ? "page" : undefined}
          onClick={() => onChange?.(t.id)}
        >
          <Icon icon={t.icon} size="md" className="uk-tab-icon" />
          <span className="uk-tab-label">{t.label}</span>
        </button>
      ))}
      {trailing}
    </nav>
  );
}

// Arrow keys move to the previous / next option and select it. DOM
// traversal through the event, so no refs are needed.
function arrowNav(event, index, options, onChange) {
  const key = event.key;
  if (key !== "ArrowRight" && key !== "ArrowLeft" && key !== "Home" && key !== "End") {
    return;
  }
  const n = options.length;
  if (!n) return;
  let next = index;
  if (key === "ArrowRight") next = (index + 1) % n;
  else if (key === "ArrowLeft") next = (index - 1 + n) % n;
  else if (key === "Home") next = 0;
  else next = n - 1;
  event.preventDefault();
  const siblings = event.currentTarget?.parentElement?.querySelectorAll?.(
    ":scope > button",
  );
  siblings?.[next]?.focus?.();
  onChange?.(options[next].id);
}

/**
 * Segmented second-level control. options: [{ id, label, icon, title }].
 * role="tablist" (default) uses role="tab" + aria-selected; role="group"
 * uses aria-pressed (for pickers).
 */
export function SubTabs({
  options,
  value,
  onChange,
  ariaLabel,
  size = "md",
  role = "tablist",
  className = "",
}) {
  const list = options || [];
  const tabs = role === "tablist";
  const anyActive = list.some((o) => o.id === value);
  return (
    <div
      className={cx("segment uk-subtabs", size === "sm" && "sm uk-subtabs-sm", className)}
      role={role}
      aria-label={ariaLabel}
    >
      {list.map((o, i) => {
        const active = o.id === value;
        const focusable = active || (!anyActive && i === 0);
        return (
          <button
            key={o.id}
            type="button"
            className={active ? "active" : ""}
            title={o.title}
            {...(tabs
              ? { role: "tab", "aria-selected": active, tabIndex: focusable ? 0 : -1 }
              : { "aria-pressed": active })}
            onClick={() => onChange?.(o.id)}
            onKeyDown={tabs ? (e) => arrowNav(e, i, list, onChange) : undefined}
          >
            {o.icon && <Icon icon={o.icon} size="sm" />}
            <span>{o.label}</span>
          </button>
        );
      })}
    </div>
  );
}

/**
 * Pill around the shared PeSelect. ``variant``: "band" (on the teal title
 * band) or "light" (on white). ``value`` must be a string.
 */
export function PillSelect({
  icon,
  label,
  ariaLabel,
  value,
  options,
  onValueChange,
  placeholder,
  variant = "light",
  className = "",
}) {
  return (
    <div className={cx("uk-pill-select", `uk-pill-select-${variant}`, className)}>
      {icon && <Icon icon={icon} size="md" className="uk-pill-select-icon" />}
      {hasContent(label) && <span className="uk-pill-select-label">{label}</span>}
      <PeSelect
        ariaLabel={ariaLabel}
        value={value}
        onValueChange={onValueChange}
        options={options || []}
        placeholder={placeholder}
        size="sm"
        className="uk-pill-select-trigger"
      />
    </div>
  );
}

/** Toggle chip (a real button with aria-pressed). */
export function ChoiceChip({ icon, active = false, onClick, children, title, className = "" }) {
  return (
    <button
      type="button"
      className={cx("uk-chip uk-chip-btn", active && "active", className)}
      aria-pressed={Boolean(active)}
      title={title}
      onClick={onClick}
    >
      <Icon icon={active ? "copied" : icon || "chevronRight"} size="xs" />
      <span className="uk-chip-text">{children}</span>
    </button>
  );
}

/**
 * Landing "way in" card: the whole card is a link (so it can open in a new
 * tab); a plain click calls ``onClick`` instead of navigating.
 */
export function LinkCard({ icon, title, description, cta = "Explore", href, onClick, className = "" }) {
  const handle = (e) => {
    if (!onClick) return;
    if (e?.metaKey || e?.ctrlKey || e?.shiftKey || e?.altKey || (e && e.button !== 0)) return;
    e?.preventDefault?.();
    onClick();
  };
  return (
    <a className={cx("uk-link-card", className)} href={href} onClick={handle}>
      <Icon icon="arrowCorner" size="md" className="uk-link-card-corner" />
      <IconBadge icon={icon} shape="circle" size="xl" />
      <span className="uk-link-card-title">{title}</span>
      {hasContent(description) && <span className="uk-link-card-desc">{description}</span>}
      <span className="uk-btn uk-btn-pill uk-link-card-cta">
        <span>{cta}</span>
        <Icon icon="arrowRight" size="sm" className="uk-btn-icon-right" />
      </span>
    </a>
  );
}
