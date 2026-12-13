// Display helpers for the UK Verification, Inflation and Decompose tabs:
// human labels for audit and gate keys, number formatting that never shows
// raw keys, thousands separators in years or "-0", short index labels, and
// the relative-versus-absolute trend rows. No policy or statistical value
// is held here.

import { codeLabel, isFiniteNumber } from "./ukData.js";

/** Short labels for the inflation indices (the long title is the source). */
export const INDEX_SHORT_LABELS = Object.freeze({
  hbai_deflator: "HBAI deflator",
  cpi: "CPI",
  cpih: "CPIH",
  rpi: "RPI",
  awe: "Average weekly earnings",
});

/** A short human label for an inflation index key. */
export function indexLabel(key) {
  if (INDEX_SHORT_LABELS[key]) return INDEX_SHORT_LABELS[key];
  return String(key ?? "").length <= 5
    ? String(key ?? "").toUpperCase()
    : codeLabel(key);
}

/** "FYE 2025" for policyengine-uk period 2024. */
export function shortYearLabel(year) {
  const y = Number(year);
  return Number.isFinite(y) ? `FYE ${y + 1}` : String(year ?? "");
}

// Tier-1 audit keys (povcalc.uk.bundle.verify_uk_bundle_identities and the
// float audit of scripts/uk/build_uk_bundles.py).
const AUDIT_LABELS = {
  year: "Year",
  synthetic: "Synthetic data",
  n_households: "Households",
  n_benefit_units: "Benefit units",
  n_households_model: "Households in the model",
  n_households_zero_weight: "Zero-weight households dropped",
  n_benefit_units_model: "Benefit units in the model",
  seconds: "Run time (seconds)",
  ok: "All checks pass",
  problems: "Problems",
  skipped: "Checks skipped",
  bhc_pre_mismatches: "BHC income identity: households off",
  max_abs_resid_household: "Largest rounding residual, household (£ a year)",
  max_abs_resid_benefit_unit: "Largest rounding residual, benefit unit (£ a year)",
  reset_mismatches: "Negative-income reset: households off",
  ahc_mismatches: "AHC income identity: households off",
  weight_group_mismatches: "Person weights by age group: units off",
  benefit_unit_sum_mismatches: "Benefit units summing to households: columns off",
  equivalisation_mismatches: "Equivalence factors: households off",
  absolute_flag_mismatches: "Absolute poverty flags differing (any distance)",
  absolute_flag_mismatches_off_band:
    "Absolute poverty flags differing more than £1 from the line",
  relative_flag_mismatches: "Relative poverty flags differing (any distance)",
  relative_flag_mismatches_off_band:
    "Relative poverty flags differing more than £1 from the line",
  median_recomputed: "Median recomputed from the bundle (£ a year)",
  median_bundle: "Median recorded with the bundle (£ a year)",
  median_integer_vs_model_relative_gap:
    "Integer-bundle median versus the model median",
  identity_bhc_max_abs_diff: "BHC identity: largest difference (£ a year)",
  identity_bhc_max_excess_over_tolerance:
    "BHC identity: largest excess over the float tolerance (£)",
  identity_bhc_mismatches: "BHC identity: households off",
  ahc_max_abs_diff: "AHC identity: largest difference (£ a year)",
  float32_relative_tolerance: "Float32 relative tolerance",
  components_unmapped: "Income components not mapped to a column",
  child_count_mismatches: "Child counts: households off",
  adult_type_mismatches: "Adult types: households off",
  household_head_fallbacks: "Household head fallbacks",
  person_weight_total_relative_gap: "Person weight total versus the model",
  adult_child_type_sum_mismatches: "Adult and child type sums: units off",
  absolute_flag_mismatches_float: "Absolute poverty flags differing (float)",
  median_engine_vs_model_relative_gap: "Engine median versus the model median",
  relative_flag_mismatches_float: "Relative poverty flags differing (float)",
};

const PART_LABELS = {
  bhc: "BHC",
  ahc: "AHC",
  abs_bhc: "FYE 2025 anchor BHC",
  abs_ahc: "FYE 2025 anchor AHC",
  abs11_bhc: "FYE 2011 anchor BHC",
  abs11_ahc: "FYE 2011 anchor AHC",
  abs_poor_bhc: "FYE 2025 anchor BHC",
  abs_poor_ahc: "FYE 2025 anchor AHC",
  abs11_poor_bhc: "FYE 2011 anchor BHC",
  abs11_poor_ahc: "FYE 2011 anchor AHC",
};

// Keys whose nonzero count is a reconstruction failure. In-band flag
// differences (within £1 of the line, from integer rounding) are allowed
// by the design, so only the off-band counts fail.
const AUDIT_FAILURE_KEYS = new Set([
  "bhc_pre_mismatches",
  "reset_mismatches",
  "ahc_mismatches",
  "weight_group_mismatches",
  "benefit_unit_sum_mismatches",
  "equivalisation_mismatches",
  "absolute_flag_mismatches_off_band",
  "relative_flag_mismatches_off_band",
  "identity_bhc_mismatches",
  "child_count_mismatches",
  "adult_type_mismatches",
  "adult_child_type_sum_mismatches",
  "absolute_flag_mismatches_float",
  "relative_flag_mismatches_float",
  "components_unmapped",
  "problems",
]);
const ALLOWED_NOTES = {
  absolute_flag_mismatches:
    "Allowed when within £1 of the line (integer rounding); see the next row.",
  relative_flag_mismatches:
    "Allowed when within £1 of the line (integer rounding); see the next row.",
};

const GATE_LABELS = {
  applies_to: "Applies to",
  note: "Note",
  policyengine: "policyengine (policyengine.py)",
  policyengine_uk: "policyengine-uk",
  policyengine_core: "policyengine-core",
  dataset_release: "Dataset release",
  dataset_build: "Dataset build",
  dataset_sha256_verified: "Dataset checksum verified",
  built_on: "Built on",
  tier1_audit_passed: "Tier-1 audit of the Microcosm UK bundles passed",
  year: "Year checked",
  fiscal_year_label: null,
  passed: "Gate passed",
  failures: "Failures",
  variables_checked: "Model variables checked",
  variables_missing: "Model variables missing",
  hbai_adds_count: "HBAI income components found",
  hbai_subtracts_count: "HBAI deductions found",
  ahc_subtracts: "Housing costs deducted after housing costs",
  ahc_subtracts_count: "Housing costs deducted after housing costs",
  components_unmapped: "Components not mapped to a bundle column",
  enums_count: "Enumerations checked",
  enum_mismatches: "Enumeration mismatches",
  dataset_tables: "Dataset columns by table",
  dataset_columns_unknown_to_model_count: "Dataset columns the model does not read",
  dataset_columns_unknown_to_model: "Dataset columns the model does not read",
  hbai_input_variables_absent_from_dataset:
    "HBAI inputs absent from the dataset (model default used)",
  aggregate_tolerance: "Aggregate tolerance (relative)",
  aggregates_checked: "Aggregates checked against the release",
  aggregates_within_tolerance: "Aggregates within tolerance",
  aggregates_max_abs_relative_gap: "Largest aggregate gap (relative)",
  aggregates_without_release_value: "Aggregates without a release value",
  diagnostics_files_count: "Release diagnostics files read",
  seconds: "Run time (seconds)",
};
const GATE_FAILURE_KEYS = new Set([
  "failures",
  "variables_missing",
  "enum_mismatches",
  "components_unmapped",
]);

/** A number for display: separators, no "-0", tiny values as zero. */
export function fmtNumber(v, { digits = 2 } = {}) {
  if (!isFiniteNumber(v)) return "–";
  if (Math.abs(v) < 0.5 * 10 ** -digits && !Number.isInteger(v)) {
    return v === 0 ? "0" : "0 (to rounding)";
  }
  const out = Number.isInteger(v)
    ? v.toLocaleString("en-GB")
    : v.toLocaleString("en-GB", { maximumFractionDigits: digits });
  return out === "-0" ? "0" : out.replace(/^-/, "−");
}

/** Pounds with two decimals and the sign before the pound sign. */
export function fmtMoney(v) {
  if (!isFiniteNumber(v)) return "–";
  const text = Math.abs(v).toLocaleString("en-GB", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  });
  return v < 0 && text !== "0.00" ? `−£${text}` : `£${text}`;
}

/** A relative gap (a share) as a percent, tiny values as zero. */
export function fmtRelative(v) {
  if (!isFiniteNumber(v)) return "–";
  const pct = v * 100;
  if (Math.abs(pct) < 1e-6) return "0% (to rounding)";
  const text = `${Math.abs(pct).toLocaleString("en-GB", { maximumSignificantDigits: 3 })}%`;
  return pct < 0 ? `−${text}` : text;
}

function valueText(key, v) {
  if (v === true) return "Yes";
  if (v === false) return "No";
  if (v === null || v === undefined) return "–";
  if (typeof v === "string") return v;
  if (isFiniteNumber(v)) {
    if (key === "year") return shortYearLabel(v);
    if (/relative_gap|relative_tolerance|aggregate_tolerance/.test(key)) {
      return fmtRelative(v);
    }
    if (/^median_(recomputed|bundle)$|max_abs_diff|excess_over_tolerance/.test(key)) {
      return fmtMoney(v);
    }
    return fmtNumber(v);
  }
  if (Array.isArray(v)) {
    if (!v.length) return "None";
    const shown = v.slice(0, 6).map(String).join(", ");
    return v.length > 6 ? `${shown} and ${v.length - 6} more` : shown;
  }
  if (typeof v === "object") {
    const parts = Object.entries(v).map(
      ([k, x]) => `${PART_LABELS[k] || codeLabel(k)} ${valueText(key, x)}`,
    );
    return parts.length ? parts.join(" · ") : "None";
  }
  return String(v);
}

function hasNonzero(v) {
  if (isFiniteNumber(v)) return v !== 0;
  if (Array.isArray(v)) return v.length > 0;
  if (v && typeof v === "object") return Object.values(v).some(hasNonzero);
  return false;
}

/**
 * Rows {key, label, text, bad, note} for a tier-1 audit record. Nested
 * records (``float``, ``integer``) are returned as their own sections by
 * :func:`auditSections`.
 */
export function auditRows(audit) {
  if (!audit || typeof audit !== "object") return [];
  const rows = [];
  for (const [key, v] of Object.entries(audit)) {
    if (["float", "integer"].includes(key)) continue;
    if (key === "synthetic" && v === false) continue;
    rows.push({
      key,
      label: AUDIT_LABELS[key] || codeLabel(key),
      text: valueText(key, v),
      bad:
        (key === "ok" && v === false) ||
        (AUDIT_FAILURE_KEYS.has(key) && hasNonzero(v)),
      note: hasNonzero(v) ? ALLOWED_NOTES[key] || null : null,
    });
  }
  return rows;
}

/**
 * The audit as titled sections: the bundle audit itself, or for a real
 * build record its float checks (before rounding) and integer checks.
 */
export function auditSections(audit) {
  if (!audit || typeof audit !== "object") return [];
  const out = [];
  const top = auditRows(audit);
  if (top.length) out.push({ title: null, rows: top });
  if (audit.integer) {
    out.push({
      title: "Integer bundle (as published to the browser)",
      rows: auditRows(audit.integer),
    });
  }
  if (audit.float) {
    out.push({
      title: "Float checks at build time (before rounding)",
      rows: auditRows(audit.float),
    });
  }
  return out;
}

/** Whether an audit passes: ``ok`` and no failing count anywhere. */
export function auditPasses(audit) {
  if (!audit || typeof audit !== "object") return null;
  const sections = auditSections(audit);
  if (!sections.length) return null;
  return sections.every((s) => s.rows.every((r) => !r.bad));
}

/** Rows {key, label, text, bad} for the step 0 compatibility gate. */
export function gateRows(gate) {
  if (!gate || typeof gate !== "object") return [];
  const rows = [];
  for (const [key, v] of Object.entries(gate)) {
    if (GATE_LABELS[key] === null) continue;
    if (key === "note" && !v) continue;
    rows.push({
      key,
      label: GATE_LABELS[key] || codeLabel(key),
      text: valueText(key, v),
      bad:
        (key === "passed" && v === false) ||
        (GATE_FAILURE_KEYS.has(key) && hasNonzero(v)),
      note: null,
    });
  }
  return rows;
}

/** Strips a trailing "(preset_key)" from a decomposition step label. */
export function humaniseStepLabel(label) {
  return String(label ?? "")
    .replace(/\s*\(([a-z0-9]+_[a-z0-9_]+)\)\s*$/, "")
    .trim();
}

const GROUP_PART = {
  all: "all",
  child: "child",
  working_age: "working_age",
  pensioner: "pensioner",
};

function part(obj, g) {
  if (isFiniteNumber(obj)) return g === "all" ? obj : null;
  if (obj && typeof obj === "object" && isFiniteNumber(obj[g])) return obj[g];
  return null;
}

/**
 * Relative versus absolute trend rows from ``trend_divergence``: one row
 * per period and housing-cost basis, with the change in each rate and the
 * split of their divergence into income growth and line movement.
 */
export function trendRows(trend, group = "all") {
  const g = GROUP_PART[group] || "all";
  const rows = [];
  for (const [key, entry] of Object.entries(trend || {})) {
    if (!entry || typeof entry !== "object") continue;
    const bases = entry.relative
      ? [[null, entry]]
      : ["bhc", "ahc"]
          .filter((b) => entry[b] && typeof entry[b] === "object")
          .map((b) => [b, entry[b]]);
    for (const [basis, t] of bases) {
      if (t.error) {
        rows.push({ key: `${key}-${basis}`, error: t.error, basis });
        continue;
      }
      const from = t.from_year ?? key.split("_to_")[0];
      const to = t.to_year ?? key.split("_to_")[1];
      rows.push({
        key: `${key}-${basis}`,
        period: `${shortYearLabel(from)} to ${shortYearLabel(to)}`,
        basis: basis ? basis.toUpperCase() : null,
        relative: part(t.relative?.change_pp ?? t.relative_change_pp, g),
        absolute: part(t.absolute?.change_pp ?? t.absolute_change_pp, g),
        divergence: part(t.divergence_pp, g),
        incomeGrowth: part(t.divergence_income_growth_pp, g),
        lineMovement: part(t.divergence_line_movement_pp, g),
      });
    }
  }
  return rows;
}

