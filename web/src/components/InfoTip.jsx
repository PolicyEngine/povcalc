import React from "react";
import {
  Popover,
  PopoverContent,
  PopoverTrigger,
} from "@policyengine/ui-kit/primitives";

/**
 * Compact PolicyEngine UI-kit info popover explaining both the conceptual
 * poverty-measurement rule and how povcalc computes it on microdata.
 * Works on desktop click and mobile tap without interfering with parent cards.
 */
export function InfoTip({ title, concept, method, label }) {
  const stop = (e) => {
    e.stopPropagation();
  };
  return (
    <Popover>
      <PopoverTrigger asChild>
        <button
          type="button"
          className="pov-infotip-btn"
          aria-label={label || `How ${title || "this option"} works`}
          onClick={stop}
          onKeyDown={(e) => {
            if (e.key === "Enter" || e.key === " ") e.stopPropagation();
          }}
        >
          ?
        </button>
      </PopoverTrigger>
      <PopoverContent
        align="start"
        side="top"
        sideOffset={6}
        collisionPadding={{ top: 66, right: 8, bottom: 8, left: 8 }} // Clears the 58px site header.
        className="w-80 max-w-[calc(100vw-24px)] max-h-[var(--radix-popover-content-available-height)] overflow-y-auto p-3 text-xs leading-relaxed bg-background text-foreground border border-border shadow-md z-50"
        onClick={stop}
      >
        {title && (
          <div
            style={{
              fontWeight: 600,
              fontSize: "0.78rem",
              marginBottom: 6,
              color: "var(--color-gray-900)",
            }}
          >
            {title}
          </div>
        )}
        {concept && (
          <div style={{ marginBottom: method ? 6 : 0, color: "var(--color-gray-700)" }}>
            <strong style={{ color: "var(--color-gray-900)" }}>Concept: </strong>
            {concept}
          </div>
        )}
        {method && (
          <div style={{ color: "var(--muted-foreground)" }}>
            <strong style={{ color: "var(--primary)" }}>In povcalc: </strong>
            {method}
          </div>
        )}
      </PopoverContent>
    </Popover>
  );
}
