// UK scenario links: the query string always carries country=uk (so Root
// opens the UK workbench), the preset, the year when it is not the
// default, view state, and only the spec fields that differ from the
// preset, as the US buildScenarioQuery does. Parsing ignores parameters it
// doesn't know and refuses invalid values with a notice instead of
// guessing.
import { countryFromSearch } from "../../lib/country.js";
import {
  UK_BOOLEAN_FIELDS,
  UK_PRESET_KEYS,
  UK_SPEC_ENUMS,
  defaultUkSpecForPreset,
  normalizeUkSpec,
} from "../engine/ukEngine.js";
import { UK_BUNDLE_YEARS, UK_DEFAULT_YEAR } from "./ukBundleYears.js";
import { UK_DEFAULT_PRESET } from "./ukPresets.js";

// View parameters the workbench may carry; values pass through as strings.
export const UK_VIEW_PARAMS = Object.freeze(["tab", "breakdown", "decomp", "index"]);

// Query keys that are not spec fields.
const RESERVED = new Set(["country", "preset", "year", ...UK_VIEW_PARAMS]);
const NUMBER_FIELDS = new Set([
  "median_share",
  "median_smoothing_years",
  "budget_share",
  "expenditure_share_limit",
  "threshold_multiplier",
]);
const BOOLEAN_SET = new Set(UK_BOOLEAN_FIELDS);

function serialise(value) {
  return value === null ? "null" : String(value);
}

/**
 * The query string for ``spec`` evaluated in ``year`` from ``activePreset``.
 * ``view`` holds the view parameters (tab, breakdown, ...) to carry.
 */
export function buildUkScenarioQuery(spec, activePreset, year, refData, view = {}) {
  const preset = UK_PRESET_KEYS.includes(activePreset) ? activePreset : UK_DEFAULT_PRESET;
  const params = new URLSearchParams();
  params.set("country", "uk");
  if (preset !== UK_DEFAULT_PRESET) params.set("preset", preset);
  if (year !== UK_DEFAULT_YEAR) params.set("year", String(year));
  for (const key of UK_VIEW_PARAMS) {
    if (view[key] !== undefined && view[key] !== null && view[key] !== "") {
      params.set(key, String(view[key]));
    }
  }
  const base = defaultUkSpecForPreset(preset, refData);
  for (const [field, value] of Object.entries(spec)) {
    if (field === "name" || field === "label") continue;
    if (!Object.prototype.hasOwnProperty.call(base, field)) continue;
    if (value !== base[field]) params.set(field, serialise(value));
  }
  return params.toString();
}

function parseField(field, raw, base) {
  if (BOOLEAN_SET.has(field)) {
    if (raw === "true") return { value: true };
    if (raw === "false") return { value: false };
    return { error: `${field} must be true or false` };
  }
  if (Object.prototype.hasOwnProperty.call(UK_SPEC_ENUMS, field)) {
    return UK_SPEC_ENUMS[field].includes(raw)
      ? { value: raw }
      : { error: `povcalc UK has no ${field} option ${JSON.stringify(raw)}` };
  }
  if (field === "anchor_year") {
    if (raw === "null") return { value: null };
    const year = Number(raw);
    return Number.isInteger(year) ? { value: year } : { error: "anchor_year must be a year" };
  }
  if (NUMBER_FIELDS.has(field)) {
    const number = raw.trim() === "" ? NaN : Number(raw);
    return Number.isFinite(number) ? { value: number } : { error: `${field} must be a number` };
  }
  return { error: `${field} cannot be set from a link`, base };
}

/**
 * Read a UK scenario from a query string. Returns null unless the query
 * names country=uk; otherwise ``{ preset, year, spec, view, customised,
 * notices }``.
 */
export function parseUkScenarioQuery(search, refData) {
  const params = new URLSearchParams(search);
  // As Root.jsx picks the country, so "UK" keeps the rest of the link.
  if (countryFromSearch(search) !== "uk") return null;
  const notices = [];
  let preset = params.get("preset") ?? UK_DEFAULT_PRESET;
  if (!UK_PRESET_KEYS.includes(preset)) {
    notices.push(`The link names no povcalc UK measure ${JSON.stringify(preset)}, so it opened ${UK_DEFAULT_PRESET}.`);
    preset = UK_DEFAULT_PRESET;
  }
  let year = UK_DEFAULT_YEAR;
  if (params.has("year")) {
    const linked = Number(params.get("year"));
    if (UK_BUNDLE_YEARS.includes(linked)) year = linked;
    else notices.push(`povcalc UK has no bundle for ${params.get("year")}, so the link opened ${UK_DEFAULT_YEAR}.`);
  }
  const view = {};
  for (const key of UK_VIEW_PARAMS) if (params.has(key)) view[key] = params.get(key);
  const base = defaultUkSpecForPreset(preset, refData);
  const spec = { ...base };
  let customised = false;
  for (const [field, raw] of params) {
    if (RESERVED.has(field) || field === "name" || field === "label") continue;
    // Unknown parameters (another tool's, or a removed setting) are ignored.
    if (!Object.prototype.hasOwnProperty.call(base, field)) continue;
    const parsed = parseField(field, raw, base);
    if (parsed.error) {
      notices.push(`${parsed.error}, so the link keeps the ${preset} value.`);
      continue;
    }
    if (parsed.value !== base[field]) {
      spec[field] = parsed.value;
      customised = true;
    }
  }
  const normalised = normalizeUkSpec(spec, refData);
  notices.push(...normalised.notices);
  const out = normalised.spec;
  out.name = customised ? `${preset}_custom` : preset;
  return { preset, year, spec: out, view, customised, notices };
}
