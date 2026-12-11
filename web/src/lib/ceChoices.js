import {
  CE_CHOICE_DEFAULTS,
  CE_CHOICE_FIELDS,
  ceChoiceRatios,
  isDefaultBlsCeBasket,
  normalizeCeChoices,
  usesCeChoices,
} from "../engine/povEngine.js";

// A ratio as a signed percent change from BLS's threshold; a change that
// rounds to 0.0% carries no sign.
export function ratioChange(ratio) {
  const change = (ratio - 1) * 100;
  const shown = Math.abs(change).toFixed(1);
  const sign = Number(shown) === 0 ? "" : change > 0 ? "+" : "−";
  return `${sign}${shown}%`;
}

// A shown link value, cut short so a long one cannot flood the banner.
function shownValue(raw) {
  return raw.length > 24 ? `${raw.slice(0, 24)}…` : raw;
}

/**
 * Apply the CE threshold choices a shared link carries to ``spec``.
 *
 * A link value counts only when it is exactly one of the ratio file's
 * option strings (or BLS's own), so ``ce_lag=`` or ``ce_years=3.0`` never
 * becomes a choice. ``normalizeCeChoices`` then keeps what this measure
 * can honor. Returns ``{ spec, notice }``: the spec with the kept choices,
 * and a notice naming each choice the page dropped, or null.
 */
export function applyCeLinkChoices(params, spec, ratioData, live) {
  const options = Object.fromEntries(
    ((live && ratioData?.choices) || []).map((choice) => [
      choice.key,
      choice.options.map((option) => String(option.value)),
    ]),
  );
  const requested = { ...spec };
  const named = [];
  const read = {};
  for (const [field, ratioKey] of CE_CHOICE_FIELDS) {
    if (!params.has(field)) continue;
    const raw = params.get(field);
    named.push([field, raw]);
    const fallback = String(CE_CHOICE_DEFAULTS[field]);
    if (raw === fallback || options[ratioKey]?.includes(raw)) {
      read[field] =
        typeof CE_CHOICE_DEFAULTS[field] === "number" ? Number(raw) : raw;
      requested[field] = read[field];
    }
  }
  const kept = normalizeCeChoices(requested, ratioData, live);
  const dropped = named.filter(
    ([field]) => !(field in read) || kept[field] !== read[field],
  );
  if (dropped.length === 0) return { spec: kept, notice: null };
  const listed = dropped
    .map(([field, raw]) => `${field}=${shownValue(raw)}`)
    .join(", ");
  const one = dropped.length === 1;
  let notice;
  if (!live) {
    notice =
      `The Explorer does not offer CE threshold choices yet, so it ignored ` +
      `this link's (${listed}) and used BLS's.`;
  } else if (!ratioData) {
    notice =
      `The CE choice ratios did not load, so the Explorer ignored this ` +
      `link's CE threshold choices (${listed}) and used BLS's.`;
  } else {
    notice =
      `The Explorer does not offer this link's CE threshold ` +
      `${one ? "choice" : "choices"} (${listed}) for this measure, so it ` +
      `used BLS's ${one ? "choice" : "choices"} there.`;
  }
  return { spec: kept, notice };
}

/**
 * True for a ratio document povcalc can read: the five choices with their
 * options in ``key_order``, four values per cell in ``ratio_order``, and
 * ratios by year. Anything else counts as a failed load.
 */
const CE_RATIO_NAMES = [
  "renter",
  "owner_with_mortgage",
  "owner_without_mortgage",
  "pooled",
];
const isRecord = (value) =>
  value !== null && typeof value === "object" && !Array.isArray(value);
const isRatio = (value) =>
  typeof value === "number" && Number.isFinite(value) && value > 0;
const isError = (value) =>
  typeof value === "number" && Number.isFinite(value) && value >= 0;

// Whether ``doc`` is a ratio file the page can use. The controls, the link
// parser and the engine read every choice, cell, standard error and
// reason, so a file that would crash or mislead any of them counts as not
// loaded: every choice once, with string options; every cell four ratios
// or nulls, or a reason it is unavailable; a standard error beside every
// ratio and nowhere else; and a reason, in words, for every null.
export function isCeRatioDocument(doc) {
  if (!isRecord(doc)) return false;
  const keys = CE_CHOICE_FIELDS.map(([, key]) => key);
  if (!Array.isArray(doc.key_order) || doc.key_order.join("|") !== keys.join("|")) {
    return false;
  }
  if (
    !Array.isArray(doc.ratio_order) ||
    doc.ratio_order.length !== CE_RATIO_NAMES.length ||
    !CE_RATIO_NAMES.every((name) => doc.ratio_order.includes(name))
  ) {
    return false;
  }
  if (!Array.isArray(doc.choices) || doc.choices.length !== keys.length) return false;
  const seen = new Set();
  for (const choice of doc.choices) {
    if (!isRecord(choice) || !keys.includes(choice.key) || seen.has(choice.key)) {
      return false;
    }
    seen.add(choice.key);
    if (typeof choice.label !== "string") return false;
    if (
      !Array.isArray(choice.options) ||
      choice.options.length === 0 ||
      !choice.options.every(
        (option) =>
          isRecord(option) &&
          typeof option.value === "string" &&
          typeof option.label === "string",
      )
    ) {
      return false;
    }
  }
  const years = isRecord(doc.ratios) ? Object.keys(doc.ratios) : [];
  if (years.length === 0 || !years.every((year) => /^\d{4}$/.test(year))) {
    return false;
  }
  const reasons = (section, year) =>
    section === undefined ? {} : isRecord(section) ? section[year] ?? {} : null;
  for (const year of years) {
    const cells = doc.ratios[year];
    const errors = doc.standard_errors?.[year];
    const suppressed = reasons(doc.suppressed, year);
    const lost = reasons(doc.no_standard_error, year);
    if (!isRecord(cells) || !isRecord(errors) || !isRecord(suppressed) || !isRecord(lost)) {
      return false;
    }
    for (const [key, cell] of Object.entries(cells)) {
      if (isRecord(cell)) {
        if (typeof cell.unavailable !== "string" || !cell.unavailable) return false;
        continue;
      }
      if (!Array.isArray(cell) || cell.length !== CE_RATIO_NAMES.length) return false;
      const se = errors[key];
      if (!Array.isArray(se) || se.length !== cell.length) return false;
      for (const [i, ratio] of cell.entries()) {
        if (ratio === null ? se[i] !== null : !isRatio(ratio) || !isError(se[i])) {
          return false;
        }
      }
      if (cell.includes(null) && typeof suppressed[key] !== "string") return false;
    }
    if (!Object.values(suppressed).every((reason) => typeof reason === "string")) {
      return false;
    }
    if (
      !Object.values(lost).every(
        (names) =>
          isRecord(names) &&
          Object.values(names).every((reason) => typeof reason === "string"),
      )
    ) {
      return false;
    }
  }
  return true;
}

// Name a spec's CE threshold choices that differ from BLS's, in the ratio
// file's labels where it has loaded ("Three years (12 quarters)").
export function ceChoiceLabels(spec, ratioData) {
  return CE_CHOICE_FIELDS.filter(
    ([field]) => spec[field] !== CE_CHOICE_DEFAULTS[field],
  ).map(([field, key]) => {
    const choice = ratioData?.choices?.find((c) => c.key === key);
    const option = choice?.options.find(
      (o) => o.value === String(spec[field]),
    );
    return option ? option.label : `${field}=${spec[field]}`;
  });
}

// Say how the chosen cell moves the thresholds for ``year``, with the
// replicate standard error, or why it cannot. The thresholds are BLS's
// only under BLS's own basket, and the ratio scales them before any health
// insurance need is added.
export function ceChoiceSummary(refData, year, spec) {
  if (!usesCeChoices(spec)) return null;
  const result = ceChoiceRatios(refData, year, spec);
  if (!result) return null;
  if (result.notice) return result.notice;
  const { ratios, standardErrors } = result;
  const se = (key) =>
    standardErrors ? `, standard error ${(standardErrors[key] * 100).toFixed(1)} points` : "";
  const whose =
    isDefaultBlsCeBasket(spec, refData.methods) &&
    !spec.harmonize_ce_methodology
      ? "BLS's"
      : "the";
  const before = spec.include_health_insurance_need
    ? " before health insurance need"
    : "";
  if (!spec.housing_tenure_split) {
    return `Moves ${whose} ${year} threshold${before} by ${ratioChange(ratios.pooled)}${se("pooled")}.`;
  }
  const parts = [
    ["renters", 3],
    ["owners with a mortgage", 1],
    ["owners without one", 2],
  ].map(([label, code]) => `${label} ${ratioChange(ratios[code])}${se(code)}`);
  return `Moves ${whose} ${year} thresholds${before} for ${parts.join("; ")}.`;
}
