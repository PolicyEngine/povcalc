// Run node web/buildSubsidyNotices.js after updating presets or CPS bundles.
// Cached rates lack unit thresholds. Ship only the resulting flags so opening
// a preset doesn't require downloading all eight microdata bundles.
import { readFileSync, writeFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { gunzipSync } from "node:zlib";
import { defaultSpecForPreset, evaluateBundle } from "./src/engine/povEngine.js";
import { headlineResult } from "./src/lib/headline.js";
import { VARIANT_PRESETS, YEARS } from "./src/lib/variantPresets.js";

const data = (file) => readFileSync(new URL(`./public/data/${file}`, import.meta.url));
export function buildSubsidyNotices() {
  const ref = JSON.parse(data("reference.json"));
  const presets = [
    ...["opm", "spm", "fpl", "hipm"].map((id) => [id, defaultSpecForPreset(id, ref)]),
    ...Object.entries(VARIANT_PRESETS).map(([id, preset]) => [id, preset.apply(ref)]),
  ];
  const flags = {};
  for (const year of YEARS) {
    const bundle = JSON.parse(gunzipSync(data(`units_${year}.json.gz`)));
    for (const [id, spec] of presets) {
      if (headlineResult(evaluateBundle(bundle, ref, spec))?.housing_subsidy_notice) {
        (flags[id] ??= []).push(year);
      }
    }
  }
  return flags;
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  writeFileSync(
    new URL("./src/lib/subsidyNotices.json", import.meta.url),
    JSON.stringify(buildSubsidyNotices(), null, 2) + "\n",
  );
}
