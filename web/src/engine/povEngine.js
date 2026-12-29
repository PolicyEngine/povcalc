/**
 * Client-side measure-agnostic poverty evaluator matching povcalc/engine.py.
 *
 * Zero measure-specific names ("spm", "opm", "fpl", "ppm") exist inside the
 * specification schema; named measures are pure presets over atomic rules.
 */

const TENURE_CODE_TO_KEY = {
  1: "owner_with_mortgage",
  2: "owner_without_mortgage",
  3: "renter",
};

function numericOverride(value, fallback) {
  const parsed = Number(value ?? NaN);
  return (Number.isNaN(parsed) ? null : parsed) ?? fallback;
}

function thresholdMultiplier(value) {
  const multiplier = Number(value ?? NaN);
  // Invalid multipliers use the default, just like a missing multiplier.
  return Number.isFinite(multiplier) && multiplier >= 0 ? multiplier : 1;
}

function betsonThreeParam(adults, kids) {
  const a = adults === 0 && kids > 0 ? 1.0 : Math.max(adults, 0);
  const k = Math.max(kids, 0);
  const ref = Math.pow(3.0, 0.7);
  if (a === 1 && k === 0) return 1.0 / ref;
  if (a === 2 && k === 0) return 1.41 / ref;
  if (a === 1 && k >= 1) return Math.pow(1.0 + 0.8 + 0.5 * (k - 1), 0.7) / ref;
  return Math.pow(a + 0.5 * k, 0.7) / ref;
}

export function getInflationFactor(refData, indexName, fromYear, toYear) {
  if (!fromYear || fromYear === toYear) return 1.0;
  const idx = refData.inflation_indices[indexName];
  return idx.values[String(toYear)] / idx.values[String(fromYear)];
}

/**
 * List the base years that every table evaluateBundle reads for an anchored
 * threshold covers, in order.
 */
export function supportedAnchorYears(refData) {
  const [first, ...rest] = [
    refData.opm_thresholds,
    refData.fpl_guidelines,
    refData.spm_base_thresholds,
    refData.ce_components?.years,
    (refData.hipm_benchmarks || refData.ppm_benchmarks)?.years,
    refData.pe_parameters?.derived?.ak_hi_ratio_4p,
  ];
  return Object.keys(first || {})
    .filter(
      (key) =>
        /^\d+$/.test(key) &&
        first[key] != null &&
        rest.every((table) => table?.[key] != null),
    )
    .map(Number)
    .sort((a, b) => a - b);
}

/** Return ``raw`` as an anchor year if povcalc supports it, or null. */
export function supportedAnchorYear(refData, raw) {
  const year = Number(raw);
  if (!Number.isInteger(year)) return null;
  return supportedAnchorYears(refData).includes(year) ? year : null;
}

export function formatYearRanges(years) {
  const runs = [];
  for (const year of years) {
    const run = runs.at(-1);
    if (run && year === run[1] + 1) run[1] = year;
    else runs.push([year, year]);
  }
  const labels = runs.map(([a, b]) => (a === b ? `${a}` : `${a}–${b}`));
  if (labels.length < 2) return labels[0] ?? "";
  return `${labels.slice(0, -1).join(", ")} and ${labels.at(-1)}`;
}

/**
 * Say which base years povcalc can anchor thresholds to and ``outcome`` for
 * a base year outside them.
 */
export function unsupportedAnchorNotice(refData, outcome) {
  const coverage = formatYearRanges(supportedAnchorYears(refData));
  if (!coverage) {
    return `povcalc has no threshold tables for a base year, so ${outcome}.`;
  }
  return `povcalc has threshold tables for base years ${coverage} only, so ${outcome}.`;
}

/** Whether ``spec`` counts health insurance as a need, a resource or both. */
export function isHealthInclusive(spec) {
  return Boolean(
    spec.include_health_insurance_need || spec.include_health_insurance_benefit,
  );
}

// A base year moves the health insurance need with prices and leaves the
// insurance benefit at the year's own cost, so a fully insured family would
// look poorer or better off, depending on the base year. The Explorer offers
// no base year for these measures.
const NO_HEALTH_BASE_YEAR =
  "The Explorer offers no base year for a measure that counts health insurance";

export const HEALTH_BASE_YEAR_REASON =
  `${NO_HEALTH_BASE_YEAR}, because it would move the insurance need with ` +
  "prices but not the insurance benefit.";

/** Say that the Explorer offers no such base year and ``outcome``. */
export function healthBaseYearNotice(outcome) {
  return `${NO_HEALTH_BASE_YEAR}, so ${outcome}.`;
}

/** ``spec`` without its base year if it is health-inclusive, else as it is. */
export function withoutHealthBaseYear(spec) {
  return isHealthInclusive(spec) && spec.anchor_year != null
    ? { ...spec, anchor_year: null }
    : spec;
}

export function snapGrossIncomeLimit(refData, year) {
  return refData.pe_parameters.values["gov.usda.snap.income.limit.gross"][year];
}

export function fplIncomeLimitOptions(refData, year) {
  const snap = snapGrossIncomeLimit(refData, year);
  const wic =
    refData.pe_parameters.values["gov.usda.school_meals.income.limit.REDUCED"][year];
  return {
    snap: { value: String(snap), label: `${Math.round(snap * 100)}% (SNAP gross)` },
    wic: { value: String(wic), label: `${Math.round(wic * 100)}% (WIC)` },
  };
}

// The five CE threshold choices BLS makes, as povcalc's PovertyMeasure
// defaults them; ``ratioKey`` names each in ce_choice_ratios.json.
export const CE_CHOICE_FIELDS = [
  ["ce_years", "years"],
  ["ce_lag", "lag"],
  ["ce_price_index", "price_index"],
  ["ce_sample", "sample"],
  ["ce_band", "band"],
  ["ce_tenure", "tenure"],
];
export const CE_CHOICE_DEFAULTS = {
  ce_years: 5,
  ce_lag: 1,
  ce_price_index: "fcsuti",
  ce_sample: "with_children",
  ce_band: "47_53",
  ce_tenure: "pooled_band",
};
/**
 * The first threshold year the CE choices apply to, under every basket:
 * the first year whose published CPS ASEC thresholds follow BLS's current
 * choices. The 2018 and 2019 thresholds Census applied in the CPS ASEC
 * follow BLS's original method (the 30th to 36th percentiles among its
 * differences).
 */
export const FIRST_CE_CHOICE_YEAR = 2020;
/** The option values spm-calculator's grid offers, by spec field. */
export const CE_CHOICE_VALUES = {
  ce_years: ["5", "3", "1"],
  ce_lag: ["1", "2", "0"],
  ce_price_index: ["fcsuti", "cpi_u"],
  ce_sample: ["with_children", "two_children", "all_units"],
  ce_band: ["47_53", "45_55", "40_60", "30_36"],
  ce_tenure: ["pooled_band", "own_band", "rent_free_renters", "rent_free_owners"],
};

/** Return the CE choice cell key, e.g. ``5|1|fcsuti|...``. */
export function ceChoiceKey(spec) {
  return CE_CHOICE_FIELDS.map(
    ([field]) => String(spec[field] ?? CE_CHOICE_DEFAULTS[field]),
  ).join("|");
}

/** True if any CE threshold choice differs from BLS's. */
export function usesCeChoices(spec) {
  return ceChoiceKey(spec) !== ceChoiceKey(CE_CHOICE_DEFAULTS);
}

/**
 * Return ``spec`` with BLS's CE choices wherever povcalc cannot honor the
 * spec's: when the option is off (``live`` false), outside the component
 * basket, or for a value the ratio file does not offer. Returns ``spec``
 * itself when nothing changes.
 */
export function normalizeCeChoices(spec, ratioData, live) {
  if (!usesCeChoices(spec)) return spec;
  const options = Object.fromEntries(
    (ratioData?.choices || []).map((choice) => [
      choice.key,
      choice.options.map((option) => option.value),
    ]),
  );
  const keep =
    live && ratioData && spec.threshold_structure === "component_basket";
  const next = { ...spec };
  let changed = false;
  for (const [field, ratioKey] of CE_CHOICE_FIELDS) {
    const valid = keep && options[ratioKey]?.includes(String(spec[field]));
    const value = valid
      ? spec[field]
      : CE_CHOICE_DEFAULTS[field];
    if (value !== spec[field]) {
      next[field] = value;
      changed = true;
    }
  }
  return changed ? next : spec;
}

const CE_GROUP_LABELS = {
  renter: "renters",
  owner_with_mortgage: "owners with a mortgage",
  owner_without_mortgage: "owners without a mortgage",
};

const CE_VALUE_LABELS = {
  ...CE_GROUP_LABELS,
  pooled: "the pooled threshold",
};
const CE_VALUE = "renter|owner_with_mortgage|owner_without_mortgage|pooled";
const CE_NO_STANDARD_ERROR = new RegExp(
  `\\b((?:${CE_VALUE})(?:(?:, | and )(?:${CE_VALUE}))*) ha(?:s|ve) no ` +
    "standard error \\(replicate \\d+: [^)]*\\)",
  "g",
);

// spm-calculator's reason for a suppressed ratio, in readers' words:
// "owner_without_mortgage rests on 27 interviews (fewer than 30)" becomes
// "owners without a mortgage rest on 27 CE interviews (fewer than 30)",
// and "renter has no standard error (replicate 7: ...)" becomes "a CE
// replicate weight leaves renters without a standard error".
function ceSuppressionReason(reason) {
  if (!reason) return "too few CE interviews support them";
  return reason
    .replace(
      /\b(renter|owner_with_mortgage|owner_without_mortgage) rests on (\d+) interviews/g,
      (_, group, n) => `${CE_GROUP_LABELS[group]} rest on ${n} CE interviews`,
    )
    .replace(/the band rests on (\d+) interviews/, "the percentile range rests on $1 CE interviews")
    .replace(CE_NO_STANDARD_ERROR, (_, names) => {
      const labels = names.split(/, | and /).map((name) => CE_VALUE_LABELS[name]);
      const listed =
        labels.length === 1
          ? labels[0]
          : `${labels.slice(0, -1).join(", ")} and ${labels.at(-1)}`;
      return `a CE replicate weight leaves ${listed} without a standard error`;
    });
}

/**
 * Return the CE choice ratios that scale a measure's base thresholds for
 * threshold ``year``: ``{ ratios, standardErrors }`` keyed by tenure code (1-3) and
 * ``pooled``; ``{ notice }`` when the year or cell has none; or null at
 * BLS's choices or outside the component basket.
 */
export function ceChoiceRatios(refData, year, spec) {
  if (spec.threshold_structure !== "component_basket") return null;
  if (!usesCeChoices(spec)) return null;
  const data = refData.ce_choice_ratios;
  if (!data) {
    return {
      notice:
        "The CE choice ratios have not loaded, so povcalc cannot set " +
        "thresholds under these CE choices.",
    };
  }
  if (Number(year) < FIRST_CE_CHOICE_YEAR) {
    return {
      notice:
        `CE choices apply to threshold years from ${FIRST_CE_CHOICE_YEAR}, ` +
        "the first year whose published CPS ASEC thresholds follow BLS's " +
        `current choices, so povcalc cannot set ${year} thresholds under ` +
        "these CE choices.",
    };
  }
  const cells = data.ratios[String(year)];
  if (!cells) {
    return {
      notice:
        `The CE choice ratio file has no ratios for threshold year ${year}, ` +
        "so povcalc cannot set thresholds under these CE choices.",
    };
  }
  const cell = cells[ceChoiceKey(spec)];
  if (!Array.isArray(cell)) {
    const reason = cell?.unavailable
      ? ceSuppressionReason(cell.unavailable)
      : "the ratio file has no such cell";
    return {
      notice: `These CE choices have no ${year} threshold: ${reason}.`,
    };
  }
  const position = Object.fromEntries(
    data.ratio_order.map((name, i) => [name, i]),
  );
  const byTenure = (values) =>
    Array.isArray(values)
      ? {
          1: values[position.owner_with_mortgage],
          2: values[position.owner_without_mortgage],
          3: values[position.renter],
          pooled: values[position.pooled],
        }
      : null;
  const ratios = byTenure(cell);
  // The file suppresses (nulls) a ratio that rests on too few interviews;
  // the spec needs the three tenure ratios, or the pooled one unsplit.
  const needed = spec.housing_tenure_split ? [1, 2, 3] : ["pooled"];
  if (needed.some((code) => typeof ratios[code] !== "number")) {
    const reason = ceSuppressionReason(
      data.suppressed?.[String(year)]?.[ceChoiceKey(spec)],
    );
    if (!spec.housing_tenure_split) {
      return { notice: `These CE choices have no ${year} pooled threshold: ${reason}.` };
    }
    const pooled =
      typeof ratios.pooled === "number"
        ? " Without the housing tenure split, they set a pooled threshold."
        : "";
    return {
      notice: `These CE choices have no ${year} tenure thresholds: ${reason}.${pooled}`,
    };
  }
  return {
    ratios,
    standardErrors: byTenure(data.standard_errors?.[String(year)]?.[ceChoiceKey(spec)]),
  };
}

export const SPM_POOLING = {
  pool_related_subfamilies: true,
  pool_cohabiting_partners: true,
  pool_foster_children: true,
  pool_unrelated_children_under_15: true,
  exclude_unrelated_children_under_15: false,
};

export function defaultSpecForPreset(preset, refData) {
  const afterTaxDefaults = {
    ...SPM_POOLING,
    pool_household: false,
    include_social_security: true,
    include_ssi: true,
    include_tanf: true,
    include_unemployment_insurance: true,
    include_workers_comp: true,
    include_child_support_received: true,
    include_snap: true,
    include_housing_subsidies: true,
    include_school_lunch: true,
    include_liheap: true,
    include_wic: true,
    include_broadband_subsidies: true,
    include_federal_income_tax: true,
    include_eitc: true,
    include_refundable_ctc: true,
    include_other_refundable_credits: true,
    include_state_income_tax: true,
    include_payroll_tax: true,
    deduct_work_and_childcare: true,
    cap_work_and_childcare: true,
    deduct_medical_oop: true,
    deduct_child_support_paid: true,
    include_health_insurance_benefit: false,
    tax_model: "census_tax_model",
    transfer_source: "reported_receipt",
    threshold_structure: "component_basket",
    // Preserve the published variants that subtract original band means.
    ce_include_internet: true,
    ce_include_inkind: true,
    ce_reference_share: refData.methods.ce_reference_share.value,
    harmonize_ce_methodology: false,
    other_needs_multiplier: refData.methods.ce_other_needs_multiplier.value,
    ...CE_CHOICE_DEFAULTS,
    include_health_insurance_need: false,
    geographic_adjustment: "acs_rent_index",
    housing_tenure_split: true,
    equivalence_scale: "three_parameter",
    nas_child_weight: 0.7,
    nas_economy_scale: 0.7,
    anchor_year: null,
    inflation_index: "cpi_u",
    threshold_multiplier: 1.0,
  };

  const cashOnlyDefaults = {
    ...afterTaxDefaults,
    pool_cohabiting_partners: false,
    pool_foster_children: false,
    pool_unrelated_children_under_15: false,
    exclude_unrelated_children_under_15: true,
    include_snap: false,
    include_housing_subsidies: false,
    include_school_lunch: false,
    include_liheap: false,
    include_wic: false,
    include_broadband_subsidies: false,
    include_federal_income_tax: false,
    include_eitc: false,
    include_refundable_ctc: false,
    include_other_refundable_credits: false,
    include_state_income_tax: false,
    include_payroll_tax: false,
    deduct_work_and_childcare: false,
    deduct_medical_oop: false,
    deduct_child_support_paid: false,
    transfer_source: "reported_receipt",
    threshold_structure: "orshansky_food_multiplier",
    geographic_adjustment: "none",
    housing_tenure_split: false,
    equivalence_scale: "orshansky_48cell",
    anchor_year: null,
  };

  if (preset === "opm") return { ...cashOnlyDefaults };
  if (preset === "spm") return { ...afterTaxDefaults };
  if (preset === "fpl") {
    return {
      ...cashOnlyDefaults,
      threshold_structure: "administrative_guideline",
      geographic_adjustment: "alaska_hawaii",
      equivalence_scale: "hhs_guideline",
      anchor_year: null,
    };
  }
  if (preset === "hipm") {
    return {
      ...afterTaxDefaults,
      deduct_medical_oop: false,
      include_health_insurance_benefit: true,
      include_health_insurance_need: true,
    };
  }
  return { ...afterTaxDefaults };
}

export function usesAnyInkind(spec) {
  return (
    spec.include_snap ||
    spec.include_housing_subsidies ||
    spec.include_school_lunch ||
    spec.include_liheap ||
    spec.include_wic ||
    spec.include_broadband_subsidies
  );
}

// The choices that only the full SPM (cohabiting) unit can compute: Census
// in-kind values and the work, childcare and child support deductions exist
// per SPM unit. Link notices name these, so keep them the one list.
export function cohabitingUnitNeeds(spec) {
  return [
    spec.transfer_source === "reported_receipt" &&
      usesAnyInkind(spec) &&
      "census_inkind",
    spec.deduct_work_and_childcare && "work_and_childcare",
    spec.deduct_child_support_paid && "child_support_paid",
  ].filter(Boolean);
}

export function requiresCohabitingUnit(spec) {
  return cohabitingUnitNeeds(spec).length > 0;
}

export function usesCohabitingUnit(spec, calculatedOnly = false) {
  return (
    spec.pool_cohabiting_partners ||
    spec.pool_foster_children ||
    spec.pool_unrelated_children_under_15 ||
    requiresCohabitingUnit(spec) ||
    (calculatedOnly && usesAnyInkind(spec))
  );
}

export function cpsSharingUnitFields(spec) {
  if (spec.pool_household || usesCohabitingUnit(spec)) return SPM_POOLING;
  return {
    pool_related_subfamilies: spec.pool_related_subfamilies,
    pool_cohabiting_partners: false,
    pool_foster_children: false,
    pool_unrelated_children_under_15: false,
    exclude_unrelated_children_under_15: true,
  };
}

// The HHS guideline scale only has meaning inside the HHS guideline structure.
// Under any other structure the spec stores and shows the linear per-person
// scale instead, which the component basket applies; the Orshansky structure
// uses its family matrix whatever the scale. povcalc's
// PovertyMeasure.effective_equivalence_scale does the same in Python.
export function effectiveEquivalenceScale(spec) {
  if (
    spec.equivalence_scale === "hhs_guideline" &&
    spec.threshold_structure !== "administrative_guideline"
  ) {
    return "linear_per_person";
  }
  return spec.equivalence_scale;
}

// A shared link or a structure change can pair the HHS guideline scale with
// another structure. This stores the linear per-person scale instead for the
// selector and summary. The component basket applies that scale; the
// Orshansky structure uses its family matrix whatever the scale. It returns
// the same spec when the stored scale needs no normalization.
export function normalizeEquivalenceScale(spec) {
  const scale = effectiveEquivalenceScale(spec);
  if (scale === spec.equivalence_scale) return spec;
  return { ...spec, equivalence_scale: scale };
}

/**
 * The scale that sets ``spec``'s thresholds. Only the component basket applies
 * the chosen one, and it has no 48-cell matrix of its own, so it uses the
 * three-parameter scale for that choice. The other two structures carry their
 * own size adjustment whatever the choice.
 */
export function appliedEquivalenceScale(spec) {
  if (spec.threshold_structure === "orshansky_food_multiplier") return "orshansky_48cell";
  if (spec.threshold_structure === "administrative_guideline") return "hhs_guideline";
  const scale = effectiveEquivalenceScale(spec);
  return scale === "orshansky_48cell" ? "three_parameter" : scale;
}

/** Why no equivalence scale applies to ``spec``, or null when one does. */
export function fixedScaleReason(spec) {
  if (spec.threshold_structure === "component_basket") return null;
  const lines = spec.threshold_structure === "administrative_guideline"
    ? "The HHS guidelines set their own amount for each family size"
    : "The official thresholds already vary by family size and number of children";
  return `${lines}, so you can't change the scale.`;
}

export function isDefaultBlsCeBasket(spec, methods) {
  return (
    spec.ce_include_internet &&
    spec.ce_include_inkind &&
    Math.abs(Number(spec.ce_reference_share) - methods.ce_reference_share.value) <
      1e-9 &&
    Math.abs(
      Number(spec.other_needs_multiplier) - methods.ce_other_needs_multiplier.value,
    ) < 1e-9
  );
}

function matchesCorrectedBasket(spec, methods, row) {
  const omitted = [];
  if (!spec.ce_include_internet) omitted.push("internet", "broadband");
  if (!spec.ce_include_inkind) {
    omitted.push("nslp", "wic", "liheap", "rental_assistance", "broadband");
  }
  return isDefaultBlsCeBasket(
    { ...spec, ce_include_inkind: true, ce_include_internet: true }, methods,
  ) && [row.pooled, ...Object.values(row.by_tenure)].every((basket) =>
    omitted.every((key) => (basket[key] ?? 0) === 0),
  );
}

export function usesHarmonizedCe(spec, methods) {
  return spec.threshold_structure === "component_basket" &&
    (Boolean(spec.harmonize_ce_methodology) || !isDefaultBlsCeBasket(spec, methods));
}

/** Is this Census's own corrected series, on the CPS ASEC's SPM units? */
export function usesCensusCorrectedThreshold(spec, refData, year) {
  return usesHarmonizedCe(spec, refData.methods) && usesCohabitingUnit(spec) &&
    !spec.pool_household && !usesCeChoices(spec) && spec.housing_tenure_split &&
    spec.geographic_adjustment === "acs_rent_index" &&
    effectiveEquivalenceScale(spec) === "three_parameter" &&
    (!spec.anchor_year || spec.anchor_year === year) &&
    matchesCorrectedBasket(spec, refData.methods, refData.ce_components.years[String(year)]);
}

export function rentIndexMethod() {
  return "For custom CE thresholds, povcalc recovers the ACS rent index with the housing shares Census used to build SPM_GEOADJ. " +
    "It calculates MGI = 1 + (SPM_GEOADJ − 1)/s_h, where s_h is the housing share for the unit's tenure and income reference year.";
}

// A base year, health need or cutoff multiple leaves the cap alone.
// Partial cohabiting pooling resolves to the full SPM unit here, so the cap follows that unit.
export function adjustsHousingSubsidy(spec, methods) {
  return spec.threshold_structure === "component_basket" &&
    spec.include_housing_subsidies && spec.transfer_source !== "reported_dollars_only" &&
    (spec.pool_household || !usesCohabitingUnit(spec) ||
      usesHarmonizedCe(spec, methods) || usesCeChoices(spec) ||
      !spec.housing_tenure_split || spec.geographic_adjustment !== "acs_rent_index" ||
      ["nas_two_parameter", "linear_per_person"].includes(effectiveEquivalenceScale(spec)));
}

function tenantPayment(u, i, cap) {
  const gross = Math.max(u.cash[i], 0);
  const excess = Math.max(0, u.moop[i] - cap.medical_floor * gross);
  const adjusted = gross - u.kids[i] * cap.child_deduction -
    (u.hage[i] >= cap.older_head_age ? cap.older_deduction + excess : 0);
  return Math.max(gross * cap.gross_fraction, adjusted * cap.adjusted_fraction);
}

function componentBasket2a2c(refData, yearStr, spec) {
  const ceYr = refData.ce_components.years[yearStr];
  const p = ceYr.pooled;
  const bt = ceYr.by_tenure;

  const share = Number(spec.ce_reference_share);
  const mult = Number(spec.other_needs_multiplier);
  const incIk = Boolean(spec.ce_include_inkind);

  const food4p = share * (p.food + (incIk ? p.nslp + p.wic : 0.0));
  const clothing4p = share * p.clothing;
  const telephone4p = share * p.telephone;
  const internet4p = spec.ce_include_internet
    ? share * (p.internet + (incIk ? p.broadband : 0.0))
    : 0.0;

  const housingPooled4p =
    share *
    (p.shelter +
      p.utilities +
      (incIk ? p.liheap + p.rental_assistance : 0.0));
  const housingByTenure = { 1: 0, 2: 0, 3: 0 };
  for (const tCode of [1, 2, 3]) {
    const tKey = TENURE_CODE_TO_KEY[tCode];
    if (spec.housing_tenure_split) {
      housingByTenure[tCode] =
        share *
        (bt[tKey].shelter +
          bt[tKey].utilities +
          (incIk ? bt[tKey].liheap + bt[tKey].rental_assistance : 0.0));
    } else {
      housingByTenure[tCode] = housingPooled4p;
    }
  }

  const corePooled =
    food4p + clothing4p + telephone4p + internet4p + housingPooled4p;
  const other4p = (mult - 1.0) * corePooled;
  const nonFoodNonHousing4p = clothing4p + telephone4p + internet4p + other4p;
  const nonHousing4p = food4p + nonFoodNonHousing4p;

  const totalByTenure = {
    1: nonHousing4p + housingByTenure[1],
    2: nonHousing4p + housingByTenure[2],
    3: nonHousing4p + housingByTenure[3],
  };
  const housingShareByTenure = {};
  for (const t of [1, 2, 3]) {
    const share = totalByTenure[t] > 0 ? housingByTenure[t] / totalByTenure[t] : 0;
    housingShareByTenure[t] = Math.round(share * 1000) / 1000;
    housingByTenure[t] = totalByTenure[t] * housingShareByTenure[t];
  }

  const pub = ceYr.published_bls_thresholds_082;
  const defaultBlsByTenure = {
    1: pub.owner_with_mortgage,
    2: pub.owner_without_mortgage,
    3: pub.renter,
  };
  const mix = ceYr.tenure_mix;
  const defaultBlsPooled =
    mix.owner_with_mortgage * pub.owner_with_mortgage +
    mix.owner_without_mortgage * pub.owner_without_mortgage +
    mix.renter * pub.renter;

  return {
    food4p,
    nonFoodNonHousing4p,
    nonHousing4p,
    housingByTenure,
    housingShareByTenure,
    totalByTenure,
    defaultBlsByTenure,
    defaultBlsPooled,
    mix,
  };
}

export function recoverMgiAt(geoVal, ten, factorShares, calculatedOnly = false) {
  // Census uses thousandths for the factor even where the threshold
  // share has more precision. Microcosm uses its model's own shares.
  const raw = factorShares[TENURE_CODE_TO_KEY[ten]];
  const share = calculatedOnly ? raw : Math.round(raw * 1000) / 1000;
  return Math.min(Math.max(1 + (geoVal - 1) / share, 0.4), 3);
}

function roundHalfEven(value) {
  const lower = Math.floor(value);
  return value - lower === 0.5 && lower % 2 === 0
    ? lower
    : Math.round(value);
}

const HOUSEHOLD_REFERENCE_COLUMNS = new Set([
  "hage", "ten", "geo10k", "fips", "eq10k", "ce_thresh", "c_thresh",
]);

function aggregateHouseholdUnitData(cohabiting, baseThresholds) {
  const { hh, hh_ref: hhRef, ...columns } = cohabiting;
  const counts = [];
  const references = [];
  for (let i = 0; i < hh.length; i++) {
    const household = hh[i];
    counts[household] = (counts[household] ?? 0) + 1;
    if (hhRef[i]) references[household] = i;
  }

  const units = {};
  for (const [column, values] of Object.entries(columns)) {
    if (HOUSEHOLD_REFERENCE_COLUMNS.has(column)) {
      units[column] = references.map((i) => values[i]);
    } else {
      const sums = new Array(counts.length).fill(0);
      for (let i = 0; i < hh.length; i++) sums[hh[i]] += values[i];
      units[column] = sums;
    }
  }

  // Keep all sources of a subsidized household, including units with no benefit.
  const subsidySources = [];
  for (let i = 0; i < hh.length; i++) {
    const h = hh[i];
    if (units.house?.[h] > 0 || units.c_house?.[h] > 0 || units.pe_house?.[h] > 0) {
      (subsidySources[h] ??= []).push(i);
    }
  }

  const pooledScales = [];
  for (let h = 0; h < counts.length; h++) {
    if (counts[h] === 1) continue;
    const scale = betsonThreeParam(units.adults[h], units.kids[h]);
    const geo = units.geo10k[h] / 10000;
    pooledScales[h] = scale;
    units.eq10k[h] = roundHalfEven(scale * 10000);
    units.ce_thresh[h] = roundHalfEven(
      baseThresholds[units.ten[h]] * scale * geo,
    );
  }
  return { units, pooledScales, subsidySources };
}

/** Sum unit columns by household and keep the reference unit's attributes. */
export function aggregateHouseholdUnits(cohabiting, baseThresholds) {
  return aggregateHouseholdUnitData(cohabiting, baseThresholds).units;
}

const householdUnitsByBundle = new WeakMap();

function householdUnitData(bundle, baseThresholds) {
  const cached = householdUnitsByBundle.get(bundle);
  if (cached && cached.baseThresholds === baseThresholds) return cached;
  const data = {
    baseThresholds,
    ...aggregateHouseholdUnitData(bundle.cohabiting, baseThresholds),
  };
  householdUnitsByBundle.set(bundle, data);
  return data;
}

// Name the first threshold rule in ``spec`` the engine does not have, or
// null. Without this check an unknown structure sets every threshold to zero
// and an unknown geography applies the AK/HI ratios. The inflation index
// counts only with a base year.
function unknownRuleNotice(spec, refData) {
  const known = {
    threshold_structure: [
      "orshansky_food_multiplier",
      "administrative_guideline",
      "component_basket",
    ],
    geographic_adjustment: ["none", "acs_rent_index", "alaska_hawaii"],
    ...(spec.anchor_year && {
      inflation_index: Object.keys(refData.inflation_indices),
    }),
  };
  const field = Object.keys(known).find((f) => !known[f].includes(spec[f]));
  return field ? `Unknown ${field} '${spec[field]}'.` : null;
}

// The line at `multiple` times the poverty threshold. `withNeed` is the
// threshold including the health insurance need, or null for a measure
// without one. The multiplier and `multiple` scale only `base`, the
// threshold before the need, because a family needs one policy whatever the
// line. Rounding to a millionth of a dollar drops the floating-point error that
// would put someone exactly on the line below it. Python's poverty_line does
// the same.
export function povertyLine(base, withNeed, multiplier, multiple = 1) {
  if (withNeed === null) return multiple * (base * multiplier);
  if (multiple * multiplier === 1) return withNeed;
  return roundHalfEven((multiple * (base * multiplier) + (withNeed - base)) * 1e6) / 1e6;
}

// A unit's gap as a share of its scaled non-health threshold, like Python's
// poverty_gap. With a health need, a gap over 50% then means deep poverty,
// as it does for every other measure.
export function povertyGap(resources, base, withNeed, multiplier) {
  const line = povertyLine(base, withNeed, multiplier);
  if (!(resources < line)) return 0;
  const scale = base * multiplier;
  if (!(scale > 0)) return withNeed === null ? 0 : 1;
  return Math.min(Math.max((line - Math.max(resources, 0)) / scale, 0), 1);
}

/**
 * Evaluate any measure-agnostic ``spec`` on a year's decoded unit bundle.
 * Throws for a threshold rule the engine does not have.
 */
export function evaluateBundle(
  bundle, refData, spec, { includeUnitResults = false } = {},
) {
  const t0 = performance.now();
  const unknownRule = unknownRuleNotice(spec, refData);
  if (unknownRule) throw new Error(unknownRule);
  const yr = bundle.reference_year ?? bundle.year;
  const yrStr = String(yr);
  // A base year equal to the year shown inflates nothing.
  if (spec.anchor_year === yr) spec = { ...spec, anchor_year: null };
  const ancYr = spec.anchor_year;
  // Without the base year's tables the thresholds cannot be set, so report
  // the year unavailable instead of reading tables that are not there.
  if (ancYr && supportedAnchorYear(refData, ancYr) === null) {
    return {
      reference_year: yr,
      n_units: 0,
      anchor_year_available: false,
      anchor_year_notice: unsupportedAnchorNotice(
        refData,
        `it cannot anchor thresholds to ${ancYr}`,
      ),
      elapsed_ms: Math.round((performance.now() - t0) * 10) / 10,
    };
  }
  // Thresholds under non-BLS CE choices need that cell's ratios for the
  // base year; without them, report the year unavailable instead of
  // falling back to the thresholds under BLS's choices.
  const ceChoices = ceChoiceRatios(refData, ancYr || yr, spec);
  if (ceChoices?.notice) {
    return {
      reference_year: yr,
      n_units: 0,
      ce_choices_available: false,
      ce_choices_notice: ceChoices.notice,
      elapsed_ms: Math.round((performance.now() - t0) * 10) / 10,
    };
  }
  const ceRatios = ceChoices?.ratios ?? null;
  const ceScaled = (value, tCode, ratios = ceRatios) =>
    ratios === null
      ? value
      : value * ratios[spec.housing_tenure_split ? tCode : "pooled"];
  const isCalculatedOnly = Boolean(bundle.calculated_only);
  const useHousehold = Boolean(spec.pool_household);
  const householdUnitAvailable =
    !useHousehold || (!isCalculatedOnly && bundle.cohabiting?.hh != null);
  const ceBaseCur = refData.spm_base_thresholds[yrStr];
  const household = useHousehold && householdUnitAvailable
    ? householdUnitData(bundle, ceBaseCur)
    : null;

  const useCohab = useHousehold || usesCohabitingUnit(spec, isCalculatedOnly);
  let u;
  if (useHousehold) {
    u = household?.units ?? { w_all: [] };
  } else if (useCohab) {
    u = bundle.cohabiting;
  } else {
    u = spec.pool_related_subfamilies || !bundle.split_related
      ? bundle.related
      : bundle.split_related;
  }
  const n = u.w_all.length;
  const unitResults = includeUnitResults ? [] : null;

  const wAll = u.w_all;
  const wChild = u.w_child;
  const wWork = u.w_work;
  const wOld = u.w_old;
  const wIns = u.w_ins;
  const wUnins = u.w_unins;
  // w_unins counts infants born after the reference year, as Census's OPM and
  // SPM tables do. Its HIPM tables leave them out, so a measure with a health
  // need subtracts them. Older and Microcosm bundles have no such column.
  const wCov0 = (spec.include_health_insurance_need && u.w_cov0) || null;
  const wWhite = u.w_white || null;
  const wBlack = u.w_black || null;
  const wHisp = u.w_hisp || null;
  const wAsian = u.w_asian || null;
  const wOther = u.w_other || null;
  const wMetro = u.w_metro || null;
  const wNonMetro = u.w_nonmetro || null;
  const tenArr = u.ten;
  const fipsArr = u.fips;
  const nperArr = u.nper;
  const kidsArr = u.kids;
  const adultsArr = u.adults;
  const hageArr = u.hage;
  const geo10k = u.geo10k;

  const targetYrStr = String(ancYr || yr);
  const infFactor = ancYr
    ? getInflationFactor(refData, spec.inflation_index, ancYr, yr)
    : 1.0;
  const mult = thresholdMultiplier(spec.threshold_multiplier);
  const methods = refData.methods;
  const linearIncrement = methods.linear_per_person_increment.value;

  const orshMat = refData.opm_thresholds[targetYrStr];
  const hhsInfo = refData.fpl_guidelines[targetYrStr];
  const hhsC48Base = hhsInfo.contiguous_48_dc.base_1;
  const hhsC48Inc = hhsInfo.contiguous_48_dc.increment;
  const hhsAkBase = hhsInfo.alaska.base_1;
  const hhsAkInc = hhsInfo.alaska.increment;
  const hhsHiBase = hhsInfo.hawaii.base_1;
  const hhsHiInc = hhsInfo.hawaii.increment;

  const ceBaseTarget = refData.spm_base_thresholds[targetYrStr];
  // Undo the factor the dataset supplies, even for a different base year.
  const factorShares = isCalculatedOnly
    ? bundle.geoadj_housing_share ?? refData.ce_components.microcosm_geoadj_housing_share
    : refData.ce_components.years[yrStr].census_geoadj_housing_shares;

  const hipmRef = refData.hipm_benchmarks || refData.ppm_benchmarks;
  const polYr = hipmRef.years[yrStr];
  const polTarget = hipmRef.years[targetYrStr];
  const healthNeedScale = ancYr
    ? (polTarget.aca_silver_40_monthly / polYr.aca_silver_40_monthly) * infFactor
    : 1.0;

  const comp =
    spec.threshold_structure === "component_basket"
      ? componentBasket2a2c(refData, targetYrStr, spec)
      : null;

  const useHarmonizedCe = usesHarmonizedCe(spec, methods);
  const recoverRentIndex = useHarmonizedCe && spec.geographic_adjustment === "acs_rent_index";

  const ceRefBaseByTen = { 1: 0, 2: 0, 3: 0 };
  if (comp) {
    const asecPooledTarget = refData.spm_all_tenure_bases?.[targetYrStr];
    if (!spec.housing_tenure_split && !Number.isFinite(asecPooledTarget)) {
      throw new Error(`Missing all-tenure SPM base for ${targetYrStr}`);
    }
    for (const tCode of [1, 2, 3]) {
      if (useHarmonizedCe) {
        ceRefBaseByTen[tCode] =
          ceScaled(comp.totalByTenure[tCode], tCode) * infFactor;
      } else if (spec.housing_tenure_split) {
        ceRefBaseByTen[tCode] =
          ceScaled(ceBaseTarget[String(tCode)], tCode) * infFactor;
      } else {
        ceRefBaseByTen[tCode] = ceScaled(asecPooledTarget, tCode) * infFactor;
      }
    }
  }

  const nasP = numericOverride(spec.nas_child_weight, 0.7);
  const nasF = numericOverride(spec.nas_economy_scale, 0.7);
  const nasRefNorm = Math.pow(2.0 + 2.0 * nasP, nasF);
  const eqScale = effectiveEquivalenceScale(spec);

  const isExactCensusCe =
    spec.threshold_structure === "component_basket" &&
    !useHarmonizedCe &&
    ceRatios === null &&
    useCohab &&
    spec.geographic_adjustment === "acs_rent_index" &&
    spec.housing_tenure_split &&
    eqScale === "three_parameter" &&
    !ancYr;

  const correctedCps = !isCalculatedOnly && useCohab && useHarmonizedCe;
  const exactCorrected = correctedCps && usesCensusCorrectedThreshold(spec, refData, yr);
  const hasExtract = yr >= 2019 && yr <= 2024;
  const correctedResources = correctedCps && hasExtract &&
    spec.transfer_source === "reported_receipt";
  if (hasExtract && (exactCorrected || correctedResources)) {
    for (const key of ["c_thresh", "c_house", "c_other"]) {
      if (u[key]?.length !== n || !u[key].every(Number.isFinite)) {
        throw new Error(`Missing or invalid ${key} from spm_${yr}_extract.xlsx`);
      }
    }
  }

  const isReportedDollarsOnly =
    !isCalculatedOnly && spec.transfer_source === "reported_dollars_only";
  const isPeTransfers =
    !isCalculatedOnly &&
    spec.transfer_source === "policyengine" &&
    Boolean(u.pe_snap);

  // CPS PolicyEngine transfers retain Census caps. Microcosm computes its own.
  // Census's corrected files hold the subsidies capped at the corrected
  // thresholds. A base year moves only the threshold, so it changes neither.
  const censusCapped = correctedCps && spec.transfer_source === "reported_receipt" &&
    usesCensusCorrectedThreshold({ ...spec, anchor_year: null }, refData, yr);
  // An anchored measure can show a year without CE choice ratios of its own.
  // It then keeps the subsidies Census capped.
  const capChoices = ancYr ? ceChoiceRatios(refData, yr, spec) : ceChoices;
  const recap = !isCalculatedOnly && adjustsHousingSubsidy(spec, methods) &&
    !censusCapped && !capChoices?.notice;
  // The cap follows the basket of the year shown.
  const housingNeedByTen = { 1: 0, 2: 0, 3: 0 };
  if (recap) {
    const basket = ancYr ? componentBasket2a2c(refData, yrStr, spec) : comp;
    for (const tCode of [1, 2, 3]) {
      const need = useHarmonizedCe
        ? basket.housingByTenure[tCode]
        : (spec.housing_tenure_split ? ceBaseCur[tCode] : refData.spm_all_tenure_bases[yrStr]) *
          factorShares[TENURE_CODE_TO_KEY[tCode]];
      housingNeedByTen[tCode] = ceScaled(need, tCode, capChoices?.ratios ?? null);
    }
  }

  // Select tax model arrays (Census Tax Model, NBER TAXSIM 35, or PolicyEngine US).
  // For calculated-only datasets (Microcosm), base arrays are already PolicyEngine US calculated.
  // With every tax line off no model is read, so a missing one hides nothing.
  const readsTaxModel = !isCalculatedOnly && usesAnyTax(spec);
  let taxFedBc = u.fedtax_bc;
  let taxEitc = u.eitc;
  let taxActc = u.actc;
  let taxOthCred = u.oth_cred;
  let taxSt = u.sttax;
  let taxFica = u.fica;
  let taxModelAvailable = true;
  if (readsTaxModel && spec.tax_model === "taxsim") {
    if (u.ts_fedtax_bc) {
      taxFedBc = u.ts_fedtax_bc;
      taxEitc = u.ts_eitc;
      taxActc = u.ts_actc;
      taxOthCred = u.ts_oth_cred;
      taxSt = u.ts_sttax;
      taxFica = u.ts_fica;
    } else {
      taxModelAvailable = false;
    }
  } else if (readsTaxModel && spec.tax_model === "policyengine") {
    if (u.pe_fedtax_bc) {
      taxFedBc = u.pe_fedtax_bc;
      taxEitc = u.pe_eitc;
      taxActc = u.pe_actc;
      taxOthCred = u.pe_oth_cred;
      taxSt = u.pe_sttax;
      taxFica = u.pe_fica;
    } else {
      taxModelAvailable = false;
    }
  }
  const transferSourceAvailable =
    isCalculatedOnly ||
    spec.transfer_source !== "policyengine" ||
    isPeTransfers;

  // Apply HHS's AK/HI convention to non-HHS thresholds using four-person
  // ratios from the year the threshold base uses (the anchor year if any).
  const akHiMultAt = (i, year = targetYrStr) => {
    const ratios = refData.pe_parameters.derived.ak_hi_ratio_4p[year];
    const fp = fipsArr[i];
    return fp === 2 ? ratios.AK : fp === 15 ? ratios.HI : 1.0;
  };

  const geoMultAt = (i) => {
    if (spec.geographic_adjustment === "none") return 1.0;
    if (spec.geographic_adjustment === "acs_rent_index") {
      return geo10k[i] / 10000.0;
    }
    return akHiMultAt(i);
  };

  const mgiMultAt = (i) => {
    if (spec.geographic_adjustment === "none") return 1.0;
    if (spec.geographic_adjustment === "acs_rent_index") {
      return recoverMgiAt(geo10k[i] / 10000.0, tenArr[i], factorShares, isCalculatedOnly);
    }
    return akHiMultAt(i);
  };

  const pooledScales = household?.pooledScales;
  const spmEqAt = (i) => pooledScales?.[i] ?? u.eq10k[i] / 10000.0;

  const eqScaleAt = (i) => {
    if (eqScale === "three_parameter") {
      return useCohab
        ? spmEqAt(i)
        : betsonThreeParam(adultsArr[i], kidsArr[i]);
    }
    if (eqScale === "nas_two_parameter") {
      const ad =
        adultsArr[i] === 0 && kidsArr[i] > 0 ? 1 : Math.max(adultsArr[i], 0);
      return Math.pow(ad + nasP * kidsArr[i], nasF) / nasRefNorm;
    }
    if (eqScale === "linear_per_person") {
      return (
        (1.0 + linearIncrement * (nperArr[i] - 1.0)) /
        (1.0 + linearIncrement * 3.0)
      );
    }
    return useCohab
      ? spmEqAt(i)
      : betsonThreeParam(adultsArr[i], kidsArr[i]);
  };

  const source = bundle.cohabiting;
  const housingAt = (i, benefit) => {
    if (!(benefit > 0) || !recap) return benefit;
    if (!isCalculatedOnly && !useCohab && !u.spm_index) {
      throw new Error("Missing spm_index column for legal-family housing subsidies.");
    }
    const local = spec.geographic_adjustment === "alaska_hawaii"
      ? akHiMultAt(i, yrStr)
      : mgiMultAt(i);
    const selected = housingNeedByTen[tenArr[i]] * (eqScaleAt(i) * local);
    const indices = household
      ? household.subsidySources[i]
      : [useCohab ? i : u.spm_index[i]];
    let original = 0;
    let payment = 0;
    for (const j of indices) {
      if (!Number.isInteger(j) || j < 0 || j >= source.ten.length) {
        throw new Error("Invalid spm_index for housing subsidy.");
      }
      const t = source.ten[j];
      const key = TENURE_CODE_TO_KEY[t];
      const row = refData.ce_components.years[yrStr];
      const share = correctedResources
        ? Math.round(row.housing_share_of_threshold[key] * 1000) / 1000
        : factorShares[key];
      const base = correctedResources ? row.published_bls_thresholds_082[key] : ceBaseCur[t];
      const rent = recoverMgiAt(source.geo10k[j] / 10000, t, factorShares);
      original += base * share * (source.eq10k[j] / 10000 * rent);
      payment += tenantPayment(source, j, refData.ce_components.census_housing_cap);
    }
    // Apply the selected allowance once, bounded by the fall in housing need.
    return benefit - Math.min(benefit, Math.max(0, original - selected),
      Math.max(0, benefit + payment - selected));
  };

  let totAll = 0,
    poorAll = 0;
  let totChild = 0,
    poorChild = 0;
  let totWork = 0,
    poorWork = 0;
  let totOld = 0,
    poorOld = 0;
  let totIns = 0,
    poorIns = 0;
  let totUnins = 0,
    poorUnins = 0;
  let totWhite = 0,
    poorWhite = 0;
  let totBlack = 0,
    poorBlack = 0;
  let totHisp = 0,
    poorHisp = 0;
  let totAsian = 0,
    poorAsian = 0;
  let totOther = 0,
    poorOther = 0;
  let totMetro = 0,
    poorMetro = 0;
  let totNonMetro = 0,
    poorNonMetro = 0;
  let poorDeep50 = 0;
  let poorNear200 = 0;
  let fgt1Num = 0;
  const stateTot = new Float64Array(60);
  const statePoor = new Float64Array(60);
  let totMort = 0,
    poorMort = 0;
  let totNoMort = 0,
    poorNoMort = 0;
  let totRent = 0,
    poorRent = 0;

  for (let i = 0; i < n; i++) {
    // 1. Resources
    let res = u.cash[i];
    if (correctedResources) res += u.c_other[i];
    if (!spec.include_social_security) res -= u.ss[i];
    if (isPeTransfers) {
      if (spec.include_ssi) res += u.pe_ssi[i] - u.ssi[i];
      else res -= u.ssi[i];
      if (spec.include_tanf) res += u.pe_tanf[i] - u.tanf[i];
      else res -= u.tanf[i];
    } else {
      if (!spec.include_ssi) res -= u.ssi[i];
      if (!spec.include_tanf) res -= u.tanf[i];
    }
    if (!spec.include_unemployment_insurance) res -= u.ui[i];
    if (!spec.include_workers_comp) res -= u.wc[i];
    if (!spec.include_child_support_received) res -= u.csp_rec[i];

    // Taxes, credits, and MOOP work on BOTH sharing units
    if (spec.include_federal_income_tax) res -= taxFedBc[i];
    if (spec.include_eitc) res += taxEitc[i];
    if (spec.include_refundable_ctc) res += taxActc[i];
    if (spec.include_other_refundable_credits) res += taxOthCred[i];
    if (spec.include_state_income_tax) res -= taxSt[i];
    if (spec.include_payroll_tax) res -= taxFica[i];
    if (spec.deduct_medical_oop) res -= u.moop[i];

    // In-kind transfers: PolicyEngine US, reported-dollars-only, or CPS ASEC reported receipt
    if (isPeTransfers) {
      if (spec.include_snap) res += u.pe_snap[i];
      if (spec.include_housing_subsidies) res += housingAt(i, u.pe_house?.[i] ?? 0);
      if (spec.include_school_lunch) res += u.pe_lunch[i];
      if (spec.include_liheap) res += u.pe_liheap[i];
      if (spec.include_wic) res += u.pe_wic[i];
      if (spec.include_broadband_subsidies) res += u.pe_bb[i];
    } else if (isReportedDollarsOnly) {
      if (spec.include_snap) res += u.rep_snap[i];
      if (spec.include_liheap) res += u.rep_liheap[i];
      // Housing, school lunch, WIC, broadband are yes/no-only in ASEC ($0 here)
    } else if (useCohab) {
      if (spec.include_snap) res += u.snap[i];
      if (spec.include_housing_subsidies) res += housingAt(i, correctedResources ? u.c_house[i] : u.house[i]);
      if (spec.include_school_lunch) res += u.lunch[i];
      if (spec.include_liheap) res += u.liheap[i];
      if (spec.include_wic) res += u.wic[i];
      if (spec.include_broadband_subsidies) res += u.bb[i];
    }

    if (useCohab) {
      if (spec.deduct_work_and_childcare) {
        res -= spec.cap_work_and_childcare ? u.wkcc_cap[i] : u.wkcc_uncap[i];
      }
      if (spec.deduct_child_support_paid) res -= u.csp_paid[i];
    }

    if (spec.include_health_insurance_benefit) {
      res += u.hib[i] - u.prem[i] - u.nonprem[i];
    }

    const ten = tenArr[i];

    // 2. Threshold
    let baseThresh = 0;
    if (spec.threshold_structure === "orshansky_food_multiplier") {
      // Python rounds anchored OPM inflation and geography half up.
      const roundOpm = ancYr ? Math.round : roundHalfEven;
      if (!useCohab && !ancYr) {
        baseThresh = u.orsh_thresh[i];
      } else {
        const np = Math.min(Math.max(nperArr[i], 1), 9);
        const kd = Math.min(Math.max(Math.min(kidsArr[i], np - 1), 0), 8);
        const eld = np <= 2 && hageArr[i] >= 65 ? 1 : 0;
        const val = orshMat[`${np}|${kd}|${eld}`];
        baseThresh = ancYr ? roundOpm(val * infFactor) : val;
      }
      if (spec.geographic_adjustment !== "none") {
        baseThresh = roundOpm(baseThresh * geoMultAt(i));
      }
    } else if (spec.threshold_structure === "administrative_guideline") {
      const sz = Math.max(nperArr[i], 1);
      if (spec.geographic_adjustment === "alaska_hawaii") {
        const fp = fipsArr[i];
        let b = hhsC48Base,
          inc = hhsC48Inc;
        if (fp === 2) {
          b = hhsAkBase;
          inc = hhsAkInc;
        } else if (fp === 15) {
          b = hhsHiBase;
          inc = hhsHiInc;
        }
        baseThresh = b + inc * (sz - 1);
      } else {
        baseThresh = hhsC48Base + hhsC48Inc * (sz - 1);
        if (spec.geographic_adjustment === "acs_rent_index") {
          baseThresh *= geo10k[i] / 10000.0;
        }
      }
      if (ancYr) {
        baseThresh = Math.round(baseThresh * infFactor);
      }
    } else if (spec.threshold_structure === "component_basket") {
      if (isExactCensusCe || exactCorrected) {
        baseThresh = exactCorrected && hasExtract ? u.c_thresh[i] : u.ce_thresh[i];
      } else if (useHarmonizedCe) {
        const targetB = ceRefBaseByTen[ten];
        let gCustom = geoMultAt(i);
        if (recoverRentIndex) {
          const sh = comp.housingShareByTenure[ten];
          gCustom = sh * mgiMultAt(i) + (1.0 - sh);
        }
        baseThresh = roundHalfEven(targetB * eqScaleAt(i) * gCustom);
      } else {
        const targetB = ceRefBaseByTen[ten];
        if (
          useCohab &&
          (spec.geographic_adjustment === "acs_rent_index" ||
            spec.geographic_adjustment === "none")
        ) {
          const curB = ceBaseCur[String(ten)];
          let t = u.ce_thresh[i] * (targetB / curB);
          if (spec.geographic_adjustment === "none") {
            const g = geo10k[i] / 10000.0;
            if (g > 0) t /= g;
          }
          if (eqScale !== "three_parameter") {
            const spmEq = spmEqAt(i);
            if (spmEq > 0) t *= eqScaleAt(i) / spmEq;
          }
          baseThresh = roundHalfEven(t);
        } else {
          baseThresh = roundHalfEven(targetB * eqScaleAt(i) * geoMultAt(i));
        }
      }
    }

    // Optional orthogonal Health Insurance Need
    const withNeed = spec.include_health_insurance_need
      ? roundHalfEven(baseThresh + u.hin[i] * healthNeedScale)
      : null;

    const thresh = povertyLine(baseThresh, withNeed, mult);
    const isPoor = res < thresh;
    if (unitResults) {
      unitResults.push({ resources: res, threshold: thresh, poor: isPoor });
    }

    // 3. Accumulate subgroup weights
    const wa = wAll[i];
    const wc = wChild[i];
    const ww = wWork[i];
    const wo = wOld[i];
    const wi = wIns[i];
    const wu = wCov0 ? wUnins[i] - wCov0[i] : wUnins[i];
    const wwh = wWhite ? wWhite[i] : 0;
    const wbl = wBlack ? wBlack[i] : 0;
    const whi = wHisp ? wHisp[i] : 0;
    const was = wAsian ? wAsian[i] : 0;
    const wot = wOther ? wOther[i] : 0;
    const wme = wMetro ? wMetro[i] : 0;
    const wnm = wNonMetro ? wNonMetro[i] : 0;
    const fp = fipsArr[i];

    totAll += wa;
    totChild += wc;
    totWork += ww;
    totOld += wo;
    totIns += wi;
    totUnins += wu;
    totWhite += wwh;
    totBlack += wbl;
    totHisp += whi;
    totAsian += was;
    totOther += wot;
    totMetro += wme;
    totNonMetro += wnm;
    if (fp >= 1 && fp < 60) stateTot[fp] += wa;
    if (ten === 1) totMort += wa;
    else if (ten === 2) totNoMort += wa;
    else totRent += wa;

    if (res < povertyLine(baseThresh, withNeed, mult, 0.5)) poorDeep50 += wa;
    if (res < povertyLine(baseThresh, withNeed, mult, 2)) poorNear200 += wa;
    if (isPoor) {
      poorAll += wa;
      poorChild += wc;
      poorWork += ww;
      poorOld += wo;
      poorIns += wi;
      poorUnins += wu;
      poorWhite += wwh;
      poorBlack += wbl;
      poorHisp += whi;
      poorAsian += was;
      poorOther += wot;
      poorMetro += wme;
      poorNonMetro += wnm;
      if (fp >= 1 && fp < 60) statePoor[fp] += wa;
      if (ten === 1) poorMort += wa;
      else if (ten === 2) poorNoMort += wa;
      else poorRent += wa;
      fgt1Num += wa * povertyGap(res, baseThresh, withNeed, mult);
    }
  }

  const pct = (p, t) => (t > 0 ? (p / t) * 100.0 : 0.0);
  const byState = {};
  for (let f = 1; f < 60; f++) {
    if (stateTot[f] > 0) {
      byState[String(f)] = {
        poor_w: statePoor[f],
        tot_w: stateTot[f],
        pct: pct(statePoor[f], stateTot[f]),
      };
    }
  }
  return {
    reference_year: yr,
    n_units: n,
    household_unit_available: householdUnitAvailable,
    tax_model_available: taxModelAvailable,
    transfer_source_available: transferSourceAvailable,
    elapsed_ms: Math.round((performance.now() - t0) * 10) / 10,
    all_pct: pct(poorAll, totAll),
    child_pct: pct(poorChild, totChild),
    working_age_pct: pct(poorWork, totWork),
    older_adult_pct: pct(poorOld, totOld),
    white_pct: pct(poorWhite, totWhite),
    black_pct: pct(poorBlack, totBlack),
    hispanic_pct: pct(poorHisp, totHisp),
    asian_pct: pct(poorAsian, totAsian),
    other_race_pct: pct(poorOther, totOther),
    metro_pct: pct(poorMetro, totMetro),
    nonmetro_pct: pct(poorNonMetro, totNonMetro),
    owner_with_mortgage_pct: pct(poorMort, totMort),
    owner_without_mortgage_pct: pct(poorNoMort, totNoMort),
    renter_pct: pct(poorRent, totRent),
    insured_pct: pct(poorIns, totIns),
    uninsured_pct: pct(poorUnins, totUnins),
    deep_50_pct: pct(poorDeep50, totAll),
    near_200_pct: pct(poorNear200, totAll),
    fgt1_pct: pct(fgt1Num, totAll),
    by_state: byState,
    poor_thousands: poorAll / 100000.0,
    universe_thousands: totAll / 100000.0,
    ...(unitResults && { unit_results: unitResults }),
  };
}

export async function fetchGzipJson(url, onProgress, signal) {
  const res = await fetch(url, { signal });
  if (!res.ok) throw new Error(`HTTP ${res.status} fetching ${url}`);
  const total = Number(res.headers.get("Content-Length")) || 0;
  let buf;
  if (res.body && typeof res.body.getReader === "function") {
    const reader = res.body.getReader();
    const chunks = [];
    let loaded = 0;
    let lastEmit = 0;
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      chunks.push(value);
      loaded += value.byteLength;
      const now = performance.now();
      if (onProgress && (now - lastEmit > 80 || (total > 0 && loaded >= total))) {
        lastEmit = now;
        onProgress({
          stage: "downloading",
          loaded,
          total,
          pct: total > 0 ? Math.min(99, Math.round((loaded / total) * 100)) : null,
        });
      }
    }
    buf = new Uint8Array(loaded);
    let offset = 0;
    for (const c of chunks) {
      buf.set(c, offset);
      offset += c.byteLength;
    }
  } else {
    buf = new Uint8Array(await res.arrayBuffer());
  }
  if (onProgress) {
    onProgress({ stage: "parsing", loaded: buf.byteLength, total: total || buf.byteLength, pct: 99 });
  }
  if (buf.length >= 2 && buf[0] === 0x1f && buf[1] === 0x8b) {
    const ds = new DecompressionStream("gzip");
    const stream = new Blob([buf]).stream().pipeThrough(ds);
    const text = await new Response(stream).text();
    return JSON.parse(text);
  }
  return JSON.parse(new TextDecoder("utf-8").decode(buf));
}

// Keep these flags in sync with PovertyMeasure.uses_any_tax in povcalc/spec.py.
export function usesAnyTax(spec) {
  return Boolean(
    spec.include_federal_income_tax ||
      spec.include_eitc ||
      spec.include_refundable_ctc ||
      spec.include_other_refundable_credits ||
      spec.include_state_income_tax ||
      spec.include_payroll_tax,
  );
}

// Mirror PE_TAX_OVERLAY_YEARS and PE_TRANSFER_OVERLAY_YEARS in
// povcalc/engine.py, which gate the overlays load_cached_overlays reads.
export const PE_TAX_OVERLAY_YEARS = [2021, 2022, 2023, 2024, 2025];
export const PE_TRANSFER_OVERLAY_YEARS = [2024, 2025];

/**
 * Say why povcalc cannot load a PolicyEngine US overlay for ``year``. The
 * tax overlay counts only when the spec uses a tax, as in Python.
 */
export function overlayCoverageNotice(spec, year, dataset = "cps") {
  if (dataset !== "cps") return null;
  const windows = [];
  const coverage = (kind, years) =>
    `${kind} overlays cover ${years[0]}–${years.at(-1)}`;
  if (
    usesAnyTax(spec) &&
    spec.tax_model === "policyengine" &&
    !PE_TAX_OVERLAY_YEARS.includes(year)
  ) {
    windows.push(coverage("tax", PE_TAX_OVERLAY_YEARS));
  }
  if (
    spec.transfer_source === "policyengine" &&
    !PE_TRANSFER_OVERLAY_YEARS.includes(year)
  ) {
    windows.push(coverage("transfer", PE_TRANSFER_OVERLAY_YEARS));
  }
  if (windows.length === 0) return null;
  const overlay = windows.length === 1 ? "one" : "either overlay";
  return `PolicyEngine US ${windows.join(" and ")}, so povcalc cannot load ${overlay} for ${year}.`;
}

/**
 * Say why no export can reproduce ``spec`` for reference ``year``: a
 * threshold rule povcalc does not have, an overlay it cannot load, CE
 * choices the engines refuse for the thresholds' base year, or sharing rules
 * the CPS bundle cannot represent.
 */
export function exportRefusalNotice(spec, year, refData, dataset = "cps") {
  const sharingUnitMismatch =
    dataset === "cps" &&
    Object.entries(cpsSharingUnitFields(spec)).some(
      ([field, value]) => spec[field] !== value,
    );
  return (
    unknownRuleNotice(spec, refData) ??
    (withoutHealthBaseYear(spec) === spec
      ? null
      : healthBaseYearNotice("povcalc cannot export these settings")) ??
    overlayCoverageNotice(spec, year, dataset) ??
    ceChoiceRatios(refData, spec.anchor_year || year, spec)?.notice ??
    (sharingUnitMismatch
      ? "The Explorer sets CPS pooling and exclusions together, so povcalc cannot export these sharing-unit settings."
      : null)
  );
}

function pythonSpecLiteral(spec, activePreset, refData) {
  const baseName = activePreset || "spm";
  const baseDef = defaultSpecForPreset(baseName, refData);
  const overrides = [];
  for (const [k, v] of Object.entries(spec)) {
    if (v !== baseDef[k]) {
      const val =
        typeof v === "string"
          ? JSON.stringify(v)
          : typeof v === "boolean"
            ? v
              ? "True"
              : "False"
            : v === null
              ? "None"
              : String(v);
      overrides.push(`    ${k}=${val},`);
    }
  }
  const presetKey = baseName === "fpl" ? "fpl_100pct" : baseName;
  return overrides.length > 0
    ? `PovertyMeasure.from_preset(\n    "${presetKey}",\n${overrides.join("\n")}\n)`
    : `PovertyMeasure.from_preset("${presetKey}")`;
}

// povcalc isn't on PyPI, so each export that runs it says where to get it.
export const INSTALL_POVCALC =
  `Install povcalc from GitHub (it isn't on PyPI): pip install "git+https://github.com/PolicyEngine/povcalc"`;

export function generatePythonSnippetFromSpec(
  spec,
  activePreset,
  year,
  refData,
  dataset = "cps",
) {
  // Code for a scenario the engines refuse would raise when run.
  const refusal = exportRefusalNotice(spec, year, refData, dataset);
  if (refusal) throw new Error(refusal);
  const effectiveSpec =
    dataset === "microcosm"
      ? { ...spec, tax_model: "policyengine", transfer_source: "policyengine" }
      : spec;
  const body = pythonSpecLiteral(effectiveSpec, activePreset, refData);
  if (dataset === "microcosm") {
    return `# ${INSTALL_POVCALC}
# Prerequisite: build or download units_microcosm_${year}.json.gz into ~/.cache/povcalc/microcosm/
#   python scripts/build_microcosm_bundles.py
from povcalc import PovertyMeasure, evaluate_microcosm_measure

# Microcosm US (populace-us-2024-spm-20260915): policyengine-us calculated taxes & calibrated take-up
spec = ${body}
print(evaluate_microcosm_measure(${year}, spec))`;
  }
  // The tax and transfer overlays are separate files; list each one needed.
  const overlays = [];
  const taxModel = usesAnyTax(spec) ? spec.tax_model : null;
  if (taxModel === "taxsim") {
    overlays.push(
      `NBER TAXSIM 35 tax overlay (taxsim_${year}.csv.gz) via scripts/build_taxsim_overlays.py`,
    );
  } else if (taxModel === "policyengine") {
    overlays.push(
      `PolicyEngine US tax overlay (policyengine_tax_${year}.csv.gz) via scripts/build_policyengine_overlays.py`,
    );
  }
  if (spec.transfer_source === "policyengine") {
    overlays.push(
      `PolicyEngine US transfer overlay (policyengine_transfer_${year}.csv.gz) via scripts/build_policyengine_overlays.py`,
    );
  }
  const ovNote = overlays
    .map((overlay) => `# Prerequisite: precompute the ${overlay}\n`)
    .join("");
  return `# ${INSTALL_POVCALC}
${ovNote}from povcalc import PovertyMeasure, evaluate_measure, load_asec_microdata, verify_microdata_identities

df = load_asec_microdata(${year}, download=True)
assert verify_microdata_identities(df).all_core_zero

spec = ${body}
print(evaluate_measure(df, spec))`;
}

const BLS_CE_BASKET_FIELDS = [
  "ce_include_internet",
  "ce_include_inkind",
  "ce_reference_share",
  "harmonize_ce_methodology",
  "other_needs_multiplier",
];
const YES_NO_INKIND_FIELDS = [
  "include_housing_subsidies",
  "include_school_lunch",
  "include_wic",
  "include_broadband_subsidies",
];

// The spec as the native template's measure sees it: settings evaluateBundle
// ignores, given the rest of the spec, take the published value, so they
// don't warn. A test checks on every bundle that each single change this
// leaves differing moves some unit's resources or threshold, and that each
// change it absorbs moves none.
function nativeTemplateView(spec, year, identity, useCohab) {
  const view = { ...spec };
  const ignore = (field) => {
    view[field] = identity[field];
  };
  // A measure anchored to its own year inflates by exactly 1.
  if (view.anchor_year === year) view.anchor_year = null;
  if (view.anchor_year == null) ignore("inflation_index");
  if (!view.deduct_work_and_childcare) ignore("cap_work_and_childcare");
  if (!usesAnyTax(view)) ignore("tax_model");
  // Reported dollars exist only for SNAP and LIHEAP.
  if (view.transfer_source === "reported_dollars_only") {
    YES_NO_INKIND_FIELDS.forEach(ignore);
    if (!useCohab && !view.include_snap && !view.include_liheap) {
      ignore("transfer_source");
    }
  }
  if (useCohab) {
    // The component basket scales the Census threshold by the SPM scale
    // over itself for a scale it doesn't define.
    if (view.equivalence_scale === "orshansky_48cell") ignore("equivalence_scale");
  } else if (view.threshold_structure === "orshansky_food_multiplier") {
    // Census's family cutoff has no scale, tenure split or CE basket.
    ["equivalence_scale", "housing_tenure_split", ...BLS_CE_BASKET_FIELDS].forEach(
      ignore,
    );
  }
  if (effectiveEquivalenceScale(view) !== "nas_two_parameter") {
    ignore("nas_child_weight");
    ignore("nas_economy_scale");
  }
  return view;
}

export function generateStataSnippetFromSpec(
  spec,
  activePreset,
  year,
  refData,
  dataset = "cps",
  stataMode = "native",
) {
  if (spec.pool_household) {
    throw new Error(
      "Stata export does not support the whole household sharing unit.",
    );
  }
  if (dataset === "microcosm" || stataMode === "bridge") {
    const py = generatePythonSnippetFromSpec(
      spec,
      activePreset,
      year,
      refData,
      dataset,
    );
    return `* Reproducible Stata 16+ Python bridge (${dataset === "microcosm" ? "Microcosm US" : "CPS ASEC"} ${year})
version 16.0
clear all
python:
${py}
end`;
  }
  const refusal = exportRefusalNotice(spec, year, refData, dataset);
  if (refusal) throw new Error(refusal);

  const yy = String((year + 1) % 100).padStart(2, "0");
  const useCohab = usesCohabitingUnit(spec);
  const mult = thresholdMultiplier(spec.threshold_multiplier);
  const isHhs = spec.threshold_structure === "administrative_guideline";
  const identity = defaultSpecForPreset(useCohab ? "spm" : "opm", refData);
  const unsupported = [];
  // Both templates hard-code the published unit, resources and threshold.
  // The SPM template also applies the requested threshold multiplier.
  const view = nativeTemplateView(spec, year, identity, useCohab);
  for (const [field, expected] of Object.entries(identity)) {
    if (
      field === "threshold_multiplier" ||
      Object.hasOwn(CE_CHOICE_DEFAULTS, field) ||
      (isHhs && field === "threshold_structure")
    ) {
      continue;
    }
    if (view[field] !== expected) {
      unsupported.push(
        `${field}=${JSON.stringify(spec[field])} (native Stata uses ${JSON.stringify(expected)})`,
      );
    }
  }
  if (!useCohab && mult !== 1) {
    unsupported.push(`threshold_multiplier=${mult} (native Stata uses 1)`);
  }
  if (spec.threshold_structure === "component_basket" && usesCeChoices(spec)) {
    unsupported.push(
      `CE threshold choices ${ceChoiceKey(spec)} (spm-calculator CE choice ratios)`,
    );
  }
  if (isHhs) unsupported.push("HHS poverty guideline thresholds");
  const adjustsSubsidy = adjustsHousingSubsidy(spec, refData.methods);
  const recoversRent = usesHarmonizedCe(spec, refData.methods) &&
    spec.geographic_adjustment === "acs_rent_index";
  if (adjustsSubsidy) unsupported.push("recomputing the housing subsidy cap");
  if (recoversRent) unsupported.push("recovering the ACS rent index for a custom basket");
  const needsBridge = adjustsSubsidy || recoversRent;
  const warnBlock =
    unsupported.length > 0
      ? `*\n* WARNING: Native Stata cannot replicate these options in this template:\n${unsupported.map((u) => `*   - ${u}`).join("\n")}\n* Switch to "Stata 16+ bridge" or Python povcalc for exact replication.\n`
      : "";
  const literal = pythonSpecLiteral(
    { ...spec, threshold_multiplier: mult },
    activePreset,
    refData,
  ).replace(/\n\s*/g, " ");
  const mode = needsBridge ? "python_bridge" : "native";
  const command = `from povcalc import PovertyMeasure, generate_stata_do; print(generate_stata_do(${literal}, ${year}, mode="${mode}"))`;
  const footer = `* ${INSTALL_POVCALC}
* For the full ${needsBridge ? "Python bridge" : "native"} .do file from povcalc:
*   python -c '${command.replaceAll("'", "'\\''")}'`;
  const header = `* Native Stata .do snippet for CPS ASEC RY${year} (survey year ${year + 1})`;
  if (needsBridge) {
    return `${header}
${warnBlock}display as error "Use the Stata Python bridge for this housing adjustment."
exit 198
${footer}`;
  }
  if (isHhs) {
    return `${header}\n${warnBlock}${footer}`;
  }
  return `${header}
* Prerequisite: unzip asecpub${yy}csv.zip into your working directory.
${yy === "19" ? "*   This zip stores its CSVs in cpspb/asec/prod/data/2019/; move them up.\n" : ""}* IPUMS-CPS crosswalk: MARSUPWT/100 -> ASECWT, SPM_ID -> SPMFAMUNIT, SPM_POVTHRESHOLD -> SPMTHRESH
${warnBlock}version 16.0
clear all
import delimited using "pppub${yy}.csv", case(upper) clear
capture confirm variable SPM_BBSUBVAL
if _rc gen double SPM_BBSUBVAL = 0
gen double pwgt = MARSUPWT / 100
${
  useCohab
    ? `* Cohabiting-unit (SPM) identity (0 diffs across 2019-2025)
bysort SPM_ID: egen double rec_totval = total(PTOTVAL)
gen double rec_res = rec_totval + SPM_SNAPSUB + SPM_CAPHOUSESUB + SPM_SCHLUNCH ///
    + SPM_ENGVAL + SPM_WICVAL + SPM_BBSUBVAL - SPM_FEDTAX - SPM_STTAX - SPM_FICA ///
    - SPM_CAPWKCCXPNS - SPM_MEDXPNS - SPM_CHILDSUPPD
assert rec_res == SPM_RESOURCES
gen byte poor = (rec_res < SPM_POVTHRESHOLD * ${mult})
summarize poor [aw=pwgt]`
    : `* Related-family (OPM) identity (run full povcalc.generate_stata_do for FTYPE 3->1 family merge)
gen byte poor = (PERLIS == 1) if POV_UNIV == 1
summarize poor [aw=pwgt] if POV_UNIV == 1`
}
${footer}`;
}
