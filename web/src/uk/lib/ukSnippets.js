// Code export in UK mode (design 5.3): a Python snippet using povcalc.uk for
// any spec, and a Stata .do for the official HBAI presets only. Numbers in
// the generated text come from the spec and the reference data at run time.
import {
  UK_PRESET_KEYS,
  defaultUkSpecForPreset,
  normalizeUkSpec,
  ukLineSpec,
  ukMethodValue,
} from "../engine/ukEngine.js";

// The presets DWP publishes in HBAI, which the Stata export reproduces.
export const UK_STATA_PRESETS = Object.freeze(
  UK_PRESET_KEYS.filter((key) => key.startsWith("hbai_")),
);

function pythonValue(value) {
  if (typeof value === "string") return JSON.stringify(value);
  if (typeof value === "boolean") return value ? "True" : "False";
  if (value === null || value === undefined) return "None";
  return String(value);
}

function specOverrides(spec, preset, refData) {
  const base = defaultUkSpecForPreset(preset, refData);
  return Object.entries(spec).filter(
    ([field, value]) =>
      field !== "name" &&
      field !== "label" &&
      Object.prototype.hasOwnProperty.call(base, field) &&
      value !== base[field],
  );
}

function basePreset(activePreset) {
  return UK_PRESET_KEYS.includes(activePreset) ? activePreset : "hbai_relative_bhc";
}

/**
 * Why povcalc UK cannot export ``spec`` (as code of ``kind`` "python" or
 * "stata"), or null when it can.
 */
export function ukExportRefusalNotice(spec, activePreset, refData, kind = "python", year = null) {
  const { notices } = normalizeUkSpec(spec, refData);
  if (notices.length > 0) return notices[0];
  if (kind !== "stata") return null;
  if (!UK_STATA_PRESETS.includes(activePreset)) {
    return "povcalc UK writes Stata code for the official HBAI measures only.";
  }
  if (specOverrides(spec, activePreset, refData).length > 0) {
    return "povcalc UK writes Stata code for the official HBAI measures only, so it cannot export changed settings.";
  }
  const published =
    refData?.medians_and_lines?.published_median_week?.[
      spec.housing_costs === "none" ? "bhc" : "ahc"
    ] ?? {};
  if (year !== null && published[String(year)] === undefined) {
    return "HBAI has not published this year, so there is no HBAI dataset for the Stata code to read.";
  }
  return null;
}

/** Python code that evaluates ``spec`` with povcalc.uk. */
export function generateUkPythonSnippet(spec, activePreset, year, refData) {
  const refusal = ukExportRefusalNotice(spec, activePreset, refData, "python");
  if (refusal) throw new Error(refusal);
  const preset = basePreset(activePreset);
  const overrides = specOverrides(spec, preset, refData).map(
    ([field, value]) => `    ${field}=${pythonValue(value)},`,
  );
  const body =
    overrides.length > 0
      ? `UKPovertyMeasure.from_preset(\n    "${preset}",\n${overrides.join("\n")}\n)`
      : `UKPovertyMeasure.from_preset("${preset}")`;
  const needsYears =
    spec.anchor === "bundle_year" || Number(spec.median_smoothing_years) > 1;
  // evaluate_uk_measure names a changed preset "<preset>_custom" and holds
  // its line only while the fields that set it are unchanged.
  const heldAt = ukLineSpec({ ...spec, name: preset }, refData);
  const imports = ["UKPovertyMeasure", "evaluate_uk_measure", "load_uk_bundle"];
  if (needsYears) imports.push("UK_BUNDLE_YEARS");
  const lines = [
    "# Prerequisite: build the UK unit bundles into ~/.cache/povcalc/uk/",
    "#   python scripts/uk/build_uk_bundles.py",
    "# Without them, load_uk_bundle falls back to the synthetic demonstration bundles.",
    `from povcalc.uk import ${imports.join(", ")}`,
    "",
  ];
  const options = [];
  if (needsYears) {
    lines.push("bundles = {y: load_uk_bundle(y) for y in UK_BUNDLE_YEARS}");
    lines.push(`bundle = bundles[${year}]`);
    options.push("bundles_by_year=bundles");
  } else {
    lines.push(`bundle = load_uk_bundle(${year})`);
  }
  if (heldAt) {
    lines.push(
      `# evaluate_uk_measure holds this measure at the line of ${heldAt.name}.`,
    );
  }
  lines.push(`spec = ${body}`);
  const extra = options.length > 0 ? `, ${options.join(", ")}` : "";
  lines.push(`print(evaluate_uk_measure(bundle, spec${extra}))`);
  return lines.join("\n");
}

/**
 * A Stata .do reproducing an official HBAI preset on the HBAI dataset (UK
 * Data Service SN 5828), for researchers with their own licence. The
 * variable names are placeholders the user sets: povcalc has not checked
 * them against the SN 5828 variables guide.
 */
export function generateUkStataSnippet(spec, activePreset, year, refData, fiscalYearLabel = null) {
  const refusal = ukExportRefusalNotice(spec, activePreset, refData, "stata", year);
  if (refusal) throw new Error(refusal);
  const hc = spec.housing_costs === "none" ? "bhc" : "ahc";
  const label = fiscalYearLabel ?? String(year);
  const head = [
    `* povcalc UK: ${activePreset}, ${label}`,
    "* Data: DWP Households Below Average Income dataset (UK Data Service",
    "*   SN 5828), used under your own licence.",
    "* povcalc has not checked these variable names against the SN 5828",
    "*   variables guide: set each local to the name your release uses.",
    `local income "EQUIVALISED_${hc.toUpperCase()}_INCOME_WEEKLY"`,
    'local weight "PERSON_GROSSING_FACTOR"',
    "",
    'use "HBAI_HOUSEHOLD_FILE.dta", clear',
  ];
  let lineBlock;
  if (spec.anchor === "contemporary") {
    lineBlock = [
      "* Stata's weighted _pctile averages at an exact half; povcalc takes",
      "*   the lower value (inverse CDF), so ties at the median can differ.",
      "_pctile `income' [pweight=`weight'], percentiles(50)",
      "scalar median = r(r1)",
      `scalar line = ${spec.median_share} * median`,
    ];
  } else {
    const weekly =
      refData.medians_and_lines?.absolute_line_week?.[spec.anchor]?.[hc]?.[String(year)];
    if (weekly === undefined || weekly === null) {
      throw new Error(`povcalc UK has no ${spec.anchor} ${hc.toUpperCase()} line for ${label}.`);
    }
    const headline = ukMethodValue(refData, "headline_median_share");
    const weeklyLine =
      spec.median_share === headline ? weekly : (weekly * spec.median_share) / headline;
    lineBlock = [
      `* The ${spec.anchor} absolute line for ${label}, in pounds per week.`,
      `scalar line = ${weeklyLine}`,
    ];
  }
  return [
    ...head,
    ...lineBlock,
    "generate byte low_income = `income' < line",
    "summarize low_income [aweight=`weight']",
    'display "Individuals below the line: " %5.2f 100 * r(mean) "%"',
  ].join("\n");
}
