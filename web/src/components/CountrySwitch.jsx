import React from "react";
import {
  COUNTRIES,
  COUNTRY_LABELS,
  navigateToCountry,
} from "../lib/country.js";

/**
 * Segmented "United States | United Kingdom" control for the tool bar.
 * Choosing the other country performs a full navigation (see
 * lib/country.js), so the two workbenches never share state. Styled with
 * the existing ``segment sm`` classes only, so the US page needs no new CSS.
 */
export function CountrySwitch({ country, onNavigate = navigateToCountry }) {
  return (
    <div
      className="segment sm pov-country-switch"
      role="group"
      aria-label="Country"
      style={{ flexWrap: "nowrap", flexShrink: 0 }}
    >
      {COUNTRIES.map((c) => {
        const active = c === country;
        return (
          <button
            key={c}
            type="button"
            className={active ? "active" : ""}
            aria-pressed={active}
            aria-current={active ? "page" : undefined}
            title={active ? COUNTRY_LABELS[c] : `Switch to ${COUNTRY_LABELS[c]}`}
            style={{ whiteSpace: "nowrap" }}
            onClick={() => {
              if (!active) onNavigate(c);
            }}
          >
            {COUNTRY_LABELS[c]}
          </button>
        );
      })}
    </div>
  );
}

export default CountrySwitch;
