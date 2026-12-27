// The UK unit bundles the page may download: one file per kind and year.
// Every bundle URL comes from ukBundleUrl, which refuses a year or kind
// outside these lists, as bundleUrl does for the US bundles, so the page
// can't request a bundle the publication record doesn't list.

// Policyengine-uk periods: 2024 is FYE 2025 (the validation year), 2025 and
// 2026 are projections from the 2024 base (design D12).
export const UK_BUNDLE_YEARS = Object.freeze([2024, 2025, 2026]);

// The year the workbench opens on and links omit: the validation year (FYE
// 2025), the latest DWP has published, so the page opens with official
// figures beside its own. The later years are projections.
export const UK_DEFAULT_YEAR = UK_BUNDLE_YEARS[0];

// "synthetic": the committed demonstration bundles. "microcosm_uk": real
// bundles, requested only when reference.json lists them under
// published_bundles. "local": real bundles a developer built into the
// gitignored data/uk/local/ folder (Amendment A1.5), dev server only.
const BUNDLE_FILES = Object.freeze({
  synthetic: (year) => `data/uk/units_uk_synthetic_${year}.json.gz`,
  microcosm_uk: (year) => `data/uk/units_uk_${year}.json.gz`,
  local: (year) => `data/uk/local/units_uk_${year}.json.gz`,
});

export const UK_BUNDLE_KINDS = Object.freeze(Object.keys(BUNDLE_FILES));

/** One UK bundle URL for a listed kind and year; throws for any other. */
export function ukBundleUrl(base, kind, year, version) {
  // A string only, as bundleUrl requires, so the kind checked and the file
  // named are the same.
  if (
    typeof kind !== "string" ||
    !Object.prototype.hasOwnProperty.call(BUNDLE_FILES, kind)
  ) {
    throw new RangeError(`No UK bundles of kind ${kind}`);
  }
  if (!UK_BUNDLE_YEARS.includes(year)) {
    throw new RangeError(`No UK ${kind} bundle for ${year}`);
  }
  return `${base}${BUNDLE_FILES[kind](year)}?v=${version}`;
}

const DATA_FILES = Object.freeze(["summary.json", "reference.json"]);

/** URL of the UK summary or reference file, committed or local. */
export function ukDataUrl(base, file, version, { local = false } = {}) {
  if (!DATA_FILES.includes(file)) {
    throw new RangeError(`No UK data file ${file}`);
  }
  return `${base}data/uk/${local ? "local/" : ""}${file}?v=${version}`;
}

/**
 * The bundle kind to load given reference.json: real bundles only for the
 * years it lists under published_bundles, else the synthetic ones.
 */
export function ukBundleKindForYear(refData, year, { local = false } = {}) {
  if (local) return "local";
  const published = refData?.published_bundles;
  const listed = Array.isArray(published)
    ? published.some((entry) =>
        typeof entry === "object" && entry !== null
          ? Number(entry.year) === year
          : Number(entry) === year,
      )
    : false;
  return listed ? "microcosm_uk" : "synthetic";
}
