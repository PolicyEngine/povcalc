import React from "react";
import { Icon, cx, hasContent } from "./Icon.jsx";

/** Bordered, horizontally scrolling wrapper for a clean-table uk-table. */
export function TableWrap({ children, className = "" }) {
  return <div className={cx("table-scroll uk-table-wrap", className)}>{children}</div>;
}

/** Row header content: icon, label and an optional hint line. */
export function RowLabel({ icon, children, hint, className = "" }) {
  return (
    <span className={cx("uk-row-label", className)}>
      {icon && <Icon icon={icon} size="md" className="uk-row-label-icon" />}
      <span className="uk-row-label-text">
        {children}
        {hasContent(hint) && <span className="uk-hint">{hint}</span>}
      </span>
    </span>
  );
}

/** Definition list of icon + term + value rows. items: [{ icon, label, value, mono }]. */
export function MetaList({ items, className = "" }) {
  const list = (items || []).filter(Boolean);
  if (!list.length) return null;
  return (
    <dl className={cx("uk-meta-list", className)}>
      {list.map((it) => (
        <div key={String(it.label)} className="uk-meta-row">
          <dt>
            <Icon icon={it.icon || "info"} size="sm" />
            <span>{it.label}</span>
          </dt>
          <dd className={it.mono ? "uk-mono" : undefined}>{it.value}</dd>
        </div>
      ))}
    </dl>
  );
}
