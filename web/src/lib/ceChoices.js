import {
  CE_CHOICE_FIELDS,
  ceChoiceRatios,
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

// Say which of a shared link's CE threshold choices the page could not
// keep, given the ``spec`` it opened with; null when it kept them all.
// ``live`` is the release flag; ``loaded`` says the ratio file arrived.
export function ceChoiceLinkNotice(search, spec, live, loaded = live) {
  const params = new URLSearchParams(search || "");
  const dropped = CE_CHOICE_FIELDS.map(([field]) => field).filter(
    (field) => params.has(field) && params.get(field) !== String(spec[field]),
  );
  if (dropped.length === 0) return null;
  const listed = dropped.map((field) => `${field}=${params.get(field)}`).join(", ");
  if (!live) {
    return (
      `The Explorer does not offer CE threshold choices yet, so it ignored ` +
      `this link's (${listed}) and used BLS's.`
    );
  }
  if (!loaded) {
    return (
      `The CE choice ratios did not load, so the Explorer ignored this ` +
      `link's CE threshold choices (${listed}) and used BLS's.`
    );
  }
  return (
    `The Explorer does not offer this link's CE threshold choices ` +
    `(${listed}) for this measure, so it used BLS's.`
  );
}

// Say how the chosen cell moves BLS's thresholds for ``year``, with the
// replicate standard error, or why it cannot.
export function ceChoiceSummary(refData, year, spec) {
  if (!usesCeChoices(spec)) return null;
  const result = ceChoiceRatios(refData, year, spec);
  if (!result) return null;
  if (result.notice) return result.notice;
  const { ratios, standardErrors } = result;
  const se = (key) =>
    standardErrors ? `, standard error ${(standardErrors[key] * 100).toFixed(1)} points` : "";
  if (!spec.housing_tenure_split) {
    return `Moves BLS's ${year} threshold by ${ratioChange(ratios.pooled)}${se("pooled")}.`;
  }
  const parts = [
    ["renters", 3],
    ["owners with a mortgage", 1],
    ["owners without one", 2],
  ].map(([label, code]) => `${label} ${ratioChange(ratios[code])}${se(code)}`);
  return `Moves BLS's ${year} thresholds for ${parts.join("; ")}.`;
}
