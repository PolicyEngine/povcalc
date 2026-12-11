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
export function isCeRatioDocument(doc) {
  if (!doc || typeof doc !== "object") return false;
  const keys = CE_CHOICE_FIELDS.map(([, key]) => key);
  const order = ["renter", "owner_with_mortgage", "owner_without_mortgage", "pooled"];
  return (
    Array.isArray(doc.key_order) &&
    doc.key_order.join("|") === keys.join("|") &&
    Array.isArray(doc.ratio_order) &&
    doc.ratio_order.length === order.length &&
    order.every((name) => doc.ratio_order.includes(name)) &&
    Array.isArray(doc.choices) &&
    keys.every((key) =>
      doc.choices.some(
        (choice) =>
          choice?.key === key &&
          Array.isArray(choice.options) &&
          choice.options.every((option) => option && "value" in option),
      ),
    ) &&
    doc.ratios !== null &&
    typeof doc.ratios === "object" &&
    Object.values(doc.ratios).every(
      (cells) => cells !== null && typeof cells === "object",
    )
  );
}

// Say how the chosen cell moves the thresholds for ``year``, with the
// replicate standard error, or why it cannot. The thresholds are BLS's
// only under BLS's own basket.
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
  if (!spec.housing_tenure_split) {
    return `Moves ${whose} ${year} threshold by ${ratioChange(ratios.pooled)}${se("pooled")}.`;
  }
  const parts = [
    ["renters", 3],
    ["owners with a mortgage", 1],
    ["owners without one", 2],
  ].map(([label, code]) => `${label} ${ratioChange(ratios[code])}${se(code)}`);
  return `Moves ${whose} ${year} thresholds for ${parts.join("; ")}.`;
}
