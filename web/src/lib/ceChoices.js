import {
  CE_CHOICE_DEFAULTS,
  CE_CHOICE_FIELDS,
  CE_CHOICE_VALUES,
  ceChoiceRatios,
  normalizeCeChoices,
  usesCeChoices,
} from "../engine/povEngine.js";

// A ratio as a signed percent change from the threshold under BLS's
// choices; a change that rounds to 0.0% carries no sign.
export function ratioChange(ratio) {
  const change = (ratio - 1) * 100;
  const shown = Math.abs(change).toFixed(1);
  const sign = Number(shown) === 0 ? "" : change > 0 ? "+" : "−";
  return `${sign}${shown}%`;
}

// A shown link value, cut short so a long one cannot flood the banner.
export function shownValue(raw) {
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
      `this link's CE threshold choices (${listed}) and used BLS's.`;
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
// Real ratios run from about 0.67 to 1.35 and standard errors to about
// 0.06; the bounds leave room while keeping threshold arithmetic finite.
const RATIO_BOUNDS = [0.25, 4];
const MAX_STANDARD_ERROR = 1;
const isRecord = (value) =>
  value !== null && typeof value === "object" && !Array.isArray(value);
const isWords = (value) => typeof value === "string" && value.trim() !== "";
const isRatio = (value) =>
  typeof value === "number" &&
  value >= RATIO_BOUNDS[0] &&
  value <= RATIO_BOUNDS[1];
const isError = (value) =>
  typeof value === "number" && value >= 0 && value < MAX_STANDARD_ERROR;
const sameList = (a, b) =>
  Array.isArray(a) && a.length === b.length && a.every((x, i) => x === b[i]);

// Whether one choice record offers exactly the grid's options for
// ``field``, each once, with a label in words.
function isChoiceRecord(choice, field) {
  if (!isWords(choice.label) || !Array.isArray(choice.options)) return false;
  if (!choice.options.every((o) => isRecord(o) && isWords(o.label))) return false;
  const values = choice.options.map((o) => o.value);
  const wanted = CE_CHOICE_VALUES[field];
  return (
    values.length === wanted.length &&
    new Set(values).size === values.length &&
    wanted.every((value) => values.includes(value))
  );
}

// Whether ``doc`` is a ratio file the page can use. The controls, the link
// parser, the engine and the exports read every choice, cell, standard
// error and reason, so a file that would crash or mislead any of them
// counts as not loaded: the grid's key order; each choice once, offering
// exactly the grid's options with labels; each listed cell four ratios in
// a plausible range or nulls, each ratio with a standard error and each
// null with a reason; each other cell a reason it is unavailable; and no
// standard error or reason for a cell that is not listed.
export function isCeRatioDocument(doc) {
  if (!isRecord(doc)) return false;
  const keys = CE_CHOICE_FIELDS.map(([, key]) => key);
  if (!sameList(doc.key_order, keys)) return false;
  if (
    !Array.isArray(doc.ratio_order) ||
    doc.ratio_order.length !== CE_RATIO_NAMES.length ||
    !CE_RATIO_NAMES.every((name) => doc.ratio_order.includes(name))
  ) {
    return false;
  }
  if (!Array.isArray(doc.choices) || doc.choices.length !== keys.length) return false;
  for (const [field, key] of CE_CHOICE_FIELDS) {
    const records = doc.choices.filter((c) => isRecord(c) && c.key === key);
    if (records.length !== 1 || !isChoiceRecord(records[0], field)) return false;
  }
  const years = isRecord(doc.ratios) ? Object.keys(doc.ratios) : [];
  if (years.length === 0 || !years.every((year) => /^\d{4}$/.test(year))) {
    return false;
  }
  const section = (name) => doc[name] ?? {};
  const sections = ["standard_errors", "suppressed", "no_standard_error"];
  if (
    !sections.every(
      (n) => isRecord(section(n)) && Object.keys(section(n)).every((y) => years.includes(y)),
    )
  ) {
    return false;
  }
  // A cell key names one option of each choice, in key order.
  const isCellKey = (key) => {
    const parts = key.split("|");
    return (
      parts.length === CE_CHOICE_FIELDS.length &&
      CE_CHOICE_FIELDS.every(([field], i) => CE_CHOICE_VALUES[field].includes(parts[i]))
    );
  };
  for (const year of years) {
    const cells = doc.ratios[year];
    if (!isRecord(cells)) return false;
    if (!Object.keys(cells).every(isCellKey)) return false;
    const listed = Object.keys(cells).filter((key) => Array.isArray(cells[key]));
    // Only a ratio needs a standard error, so a year without one may omit
    // the map.
    const anyRatio = listed.some((key) => cells[key].some((v) => v !== null));
    const errors = section("standard_errors")[year] ?? (anyRatio ? null : {});
    const suppressed = section("suppressed")[year] ?? {};
    const lost = section("no_standard_error")[year] ?? {};
    if (![errors, suppressed, lost].every(isRecord)) return false;
    for (const [key, cell] of Object.entries(cells)) {
      if (!Array.isArray(cell)) {
        if (!isRecord(cell) || !isWords(cell.unavailable)) return false;
        continue;
      }
      const se = errors[key] ?? (cell.every((v) => v === null) ? cell : undefined);
      if (cell.length !== CE_RATIO_NAMES.length || !Array.isArray(se) || se.length !== cell.length) {
        return false;
      }
      for (const [i, ratio] of cell.entries()) {
        if (ratio === null ? se[i] !== null : !isRatio(ratio) || !isError(se[i])) {
          return false;
        }
      }
      if (cell.includes(null) && !isWords(suppressed[key])) return false;
    }
    const isListed = (key) => listed.includes(key);
    if (!Object.keys(errors).every(isListed)) return false;
    if (!Object.entries(suppressed).every(([key, why]) => isListed(key) && isWords(why))) {
      return false;
    }
    if (
      !Object.entries(lost).every(
        ([key, names]) =>
          isListed(key) && isRecord(names) && Object.values(names).every(isWords),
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

// Say how the chosen cell moves the measure's base thresholds for
// ``year``, with the replicate standard error, or why it cannot. The ratio
// scales whatever base the measure uses (BLS's thresholds as Census
// applied them, a pooled, harmonized or toggled basket's) before any
// health insurance need is added.
export function ceChoiceSummary(refData, year, spec) {
  if (!usesCeChoices(spec)) return null;
  const result = ceChoiceRatios(refData, year, spec);
  if (!result) return null;
  if (result.notice) return result.notice;
  const { ratios, standardErrors } = result;
  const se = (key) =>
    standardErrors ? `, standard error ${(standardErrors[key] * 100).toFixed(1)} points` : "";
  const before = spec.include_health_insurance_need
    ? " before health insurance need"
    : "";
  if (!spec.housing_tenure_split) {
    return `Moves the ${year} base threshold${before} by ${ratioChange(ratios.pooled)}${se("pooled")}.`;
  }
  const parts = [
    ["renters", 3],
    ["owners with a mortgage", 1],
    ["owners without one", 2],
  ].map(([label, code]) => `${label} ${ratioChange(ratios[code])}${se(code)}`);
  return `Moves the ${year} base thresholds${before} for ${parts.join("; ")}.`;
}
