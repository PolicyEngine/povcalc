import React from "react";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@policyengine/ui-kit/primitives";

/**
 * PolicyEngine UI-kit Select wrapper with clean string value & placeholder handling.
 */
export function PeSelect({
  value,
  onValueChange,
  options,
  placeholder,
  ariaLabel,
  id,
  size = "default",
  className = "",
}) {
  return (
    <Select
      value={value === "" || value == null ? undefined : String(value)}
      onValueChange={onValueChange}
    >
      <SelectTrigger
        id={id}
        size={size}
        aria-label={ariaLabel}
        className={`bg-background text-foreground border-border ${className}`.trim()}
      >
        <SelectValue placeholder={placeholder} />
      </SelectTrigger>
      <SelectContent position="popper" className="max-h-72">
        {options.map((opt) => (
          <SelectItem key={String(opt.value)} value={String(opt.value)}>
            {opt.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
