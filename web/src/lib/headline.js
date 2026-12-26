import { defaultSpecForPreset } from "../engine/povEngine.js";

export function headlineResult(result) {
  if (
    !result ||
    result.anchor_year_available === false ||
    result.ce_choices_available === false ||
    result.household_unit_available === false ||
    !result.tax_model_available ||
    !result.transfer_source_available
  ) return null;
  return result;
}

// Say why an evaluation has no headline: a base year without threshold
// tables, CE choices without ratios for the year, or a tax or transfer
// model without results for the year.
export function unavailableModelNotice(result, spec, year) {
  if (result?.anchor_year_available === false) {
    return result.anchor_year_notice;
  }
  if (result?.ce_choices_available === false) {
    return result.ce_choices_notice;
  }
  const models = [];
  if (result?.tax_model_available === false) {
    models.push(spec.tax_model === "taxsim"
      ? "NBER TAXSIM 35"
      : "PolicyEngine US tax");
  }
  if (result?.transfer_source_available === false) {
    models.push("PolicyEngine US transfer");
  }
  return models.length
    ? `${models.join(" and ")} results are not available for ${year}.`
    : null;
}

// The threshold each standard measure compares resources with, as a label
// names it.
const THRESHOLD_NAMES = {
  spm: "the SPM threshold",
  opm: "the OPM threshold",
  fpl: "the HHS FPL",
};

export function sameSpec(a, b) {
  return Object.keys({ ...a, ...b }).every((key) => Object.is(a[key], b[key]));
}

// The threshold ``spec`` multiplies, before it does. The multiplier leaves a
// health insurance need whole, so such a measure's lines scale only the rest.
function unmultipliedThreshold(spec, refData) {
  if (spec.include_health_insurance_need) {
    return "the non-health threshold, plus the full health need";
  }
  const plain = { ...spec, threshold_multiplier: 1 };
  const preset = Object.keys(THRESHOLD_NAMES).find((key) =>
    sameSpec(plain, defaultSpecForPreset(key, refData)));
  return THRESHOLD_NAMES[preset] ?? "the unmultiplied threshold";
}

// ``share`` as a percentage with all its digits, or null when it has more than
// the fifteen a number keeps: rounding would name a line the rate doesn't use.
function exactPercent(share) {
  const shown = (100 * share + 0).toLocaleString("en-US", {
    maximumSignificantDigits: 15,
    useGrouping: false,
  });
  return Number(`${shown}e-2`) === share ? `${shown}%` : null;
}

/**
 * Labels for a result's ``deep_50_pct`` and ``near_200_pct``. Without a health
 * insurance need, these are the shares of people below half and twice the
 * measure's poverty line. A threshold multiplier moves that line, so with one
 * the labels give each line as a share of the threshold before it. With a
 * health need, each line scales only the rest of the threshold and adds the
 * full need, so the labels say that whatever the multiplier. A multiplier with
 * too many digits to print gives each line as a share of the measure's own.
 */
export function depthLabels(spec, refData) {
  const multiplier = spec.threshold_multiplier;
  if (multiplier === 1 && !spec.include_health_insurance_need) {
    return { deep: "Deep (<50%)", near: "Below 200%" };
  }
  const threshold = unmultipliedThreshold(spec, refData);
  const own = spec.include_health_insurance_need
    ? "this measure's non-health threshold, plus the full health need"
    : "this measure's threshold";
  const below = (multiple) => {
    const percent = exactPercent(multiple * multiplier);
    return percent
      ? `Below ${percent} of ${threshold}`
      : `Below ${100 * multiple}% of ${own}`;
  };
  return { deep: below(0.5), near: below(2) };
}
