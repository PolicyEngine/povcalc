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
  wrap = false,
  disabled = false,
}) {
  // An undefined value would let the select go on showing its last choice.
  return (
    <Select
      value={String(value ?? "")}
      onValueChange={onValueChange}
      disabled={disabled}
    >
      <SelectTrigger
        id={id}
        size={size}
        aria-label={ariaLabel}
        className={`bg-background text-foreground border-border ${wrap ? "whitespace-normal text-left data-[size=sm]:h-auto *:data-[slot=select-value]:line-clamp-none" : ""} ${className}`.trim()}
      >
        <SelectValue placeholder={placeholder} />
      </SelectTrigger>
      <SelectContent
        position="popper"
        className={wrap ? "max-h-72 w-[var(--radix-select-trigger-width)]" : "max-h-72"}
      >
        {options.map((opt) => (
          <SelectItem key={String(opt.value)} value={String(opt.value)}>
            {opt.label}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
