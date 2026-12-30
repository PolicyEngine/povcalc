// Run with: npm test (node --test). The engine reads the browser's shipped
// reference.json, and the cases mirror tests/test_povcalc.py so the browser
// and Python engines stay in step.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { gunzipSync } from "node:zlib";
import {
  recoverMgiAt,
  defaultSpecForPreset,
  appliedEquivalenceScale,
  effectiveEquivalenceScale,
  fixedScaleReason,
  INSTALL_POVCALC,
  evaluateBundle,
  fplIncomeLimitOptions,
  exportRefusalNotice,
  generatePythonSnippetFromSpec,
  generateStataSnippetFromSpec,
  healthBaseYearNotice,
  isHealthInclusive,
  normalizeEquivalenceScale,
  overlayCoverageNotice,
  povertyGap,
  povertyLine,
  rentIndexMethod,
  supportedAnchorYear,
  usesCohabitingUnit,
  withoutHealthBaseYear,
} from "./povEngine.js";
import { depthLabels, headlineResult, unavailableModelNotice } from "../lib/headline.js";
import { VARIANT_PRESETS, withCeShare } from "../lib/variantPresets.js";

const REF = JSON.parse(
  readFileSync(new URL("../../public/data/reference.json", import.meta.url), "utf8"),
);

const ZERO_COLUMNS = [
  "ss",
  "ssi",
  "tanf",
  "ui",
  "wc",
  "csp_rec",
  "snap",
  "house",
  "lunch",
  "liheap",
  "wic",
  "bb",
  "fedtax_bc",
  "eitc",
  "actc",
  "oth_cred",
  "sttax",
  "fica",
  "wkcc_cap",
  "wkcc_uncap",
  "csp_paid",
  "hib",
  "prem",
  "nonprem",
  "moop",
  "hin",
  "orsh_thresh",
  "ce_thresh",
  "w_child",
  "w_old",
  "w_unins",
];

// Build a bundle of renters that differ only in the given columns.
const unitBundle = (year, { fips, nper, kids, adults, cash }) => {
  const fill = (value) => cash.map(() => value);
  const units = {
    fips,
    nper,
    kids,
    adults,
    cash,
    hage: fill(40),
    ten: fill(3),
    geo10k: fill(10000),
    eq10k: fill(10000),
    w_all: fill(1),
    w_work: fill(1),
    w_ins: fill(1),
    c_thresh: fill(0), c_house: fill(0), c_other: fill(0),
    ...Object.fromEntries(ZERO_COLUMNS.map((column) => [column, fill(0)])),
  };
  return { reference_year: year, related: units, cohabiting: units };
};

const BUNDLE_YEARS = [2018, 2019, 2020, 2021, 2022, 2023, 2024, 2025];
const PUBLISHED = JSON.parse(
  readFileSync(new URL("../../public/data/summary.json", import.meta.url), "utf8"),
).presets;
for (const year of BUNDLE_YEARS) {
  // The page shows a preset's rates from summary.json and any other measure's
  // from this engine, so the two files must come from one build.
  test(`the shipped ${year} bundle gives the published preset rates`, () => {
    const file = new URL(`../../public/data/units_${year}.json.gz`, import.meta.url);
    const bundle = JSON.parse(gunzipSync(readFileSync(file)));
    for (const preset of ["opm", "spm", "hipm"]) {
      const result = evaluateBundle(bundle, REF, defaultSpecForPreset(preset, REF));
      for (const [key, published] of Object.entries(PUBLISHED[year][preset])) {
        if (!key.endsWith("_pct")) continue;
        // summary.json rounds to four decimals, so half a unit is the most
        // that a matching rate can differ.
        assert.ok(
          Math.abs(result[key] - published) < 0.5e-4 + 1e-9,
          `${preset} ${key}: ${result[key]} here, ${published} in summary.json`,
        );
      }
    }
  });

  test(`the shipped ${year} bundle has households and one rent index`, () => {
    const file = new URL(`../../public/data/units_${year}.json.gz`, import.meta.url);
    const { fips, ten, geo10k, hh, hh_ref } = JSON.parse(gunzipSync(readFileSync(file))).cohabiting;
    // The page offers household pooling before it loads a year's bundle.
    assert.equal(hh?.length, ten.length);
    assert.equal(hh_ref?.length, ten.length);
    const byState = new Map();
    for (let i = 0; i < ten.length; i++) {
      if (!byState.has(fips[i])) {
        byState.set(fips[i], [new Set(), new Set(), new Set()]);
      }
      byState.get(fips[i])[ten[i] - 1].add(geo10k[i]);
    }

    // Area IDs are unavailable. Positive shares preserve rank, so match
    // sorted factors within state only when all three counts agree. Even
    // then, different tenures could be missing different areas.
    const shares = REF.ce_components.years[year].census_geoadj_housing_shares;
    let matched = 0;
    for (const [state, sets] of byState) {
      if (!sets.every((s) => s.size === sets[0].size)) continue;
      const sorted = sets.map((s) => [...s].sort((a, b) => a - b));
      for (let i = 0; i < sets[0].size; i++) {
        const indices = sorted.map((values, t) =>
          recoverMgiAt(values[i] / 10000, t + 1, shares),
        );
        const gap = Math.max(...indices) - Math.min(...indices);
        assert.ok(gap <= 0.0005, `state ${state}, rank ${i + 1}, gap ${gap}`);
        matched++;
      }
    }
    assert.ok(matched > 0);
  });
}

for (const year of [2024, 2025]) {
  test(`Microcosm uses fixed district shares in ${year}`, () => {
    const bundle = unitBundle(year, {
      fips: [6, 6, 6], nper: [4, 4, 4], kids: [2, 2, 2], adults: [2, 2, 2],
      cash: [0, 0, 0],
    });
    bundle.calculated_only = true;
    const u = bundle.cohabiting;
    u.ten = [1, 2, 3];
    // A rent ratio of 1.5 with fixed shares of 0.434, 0.323 and 0.443.
    u.geo10k = [12170, 11615, 12215];
    const shares = REF.ce_components.microcosm_geoadj_housing_share;
    for (const [i, factor] of u.geo10k.entries()) {
      const index = recoverMgiAt(factor / 10000, u.ten[i], shares);
      assert.ok(Math.abs(index - 1.5) < 1e-12);
    }

    // All three tenures should face the same pooled threshold. Passing
    // these district factors through the CPS inversion would split them.
    const spec = {
      ...defaultSpecForPreset("spm", REF),
      harmonize_ce_methodology: true,
      housing_tenure_split: false,
    };
    const result = evaluateBundle(bundle, REF, spec, { includeUnitResults: true });
    const thresholds = result.unit_results.map((unit) => unit.threshold);
    assert.ok(thresholds[0] > 0);
    assert.deepEqual(thresholds, Array(3).fill(thresholds[0]));

    // A newer bundle can encode the same rent ratio with other shares.
    bundle.geoadj_housing_share = {
      owner_with_mortgage: 0.40, owner_without_mortgage: 0.32, renter: 0.42,
    };
    u.geo10k = [12000, 11600, 12100];
    const updated = evaluateBundle(bundle, REF, spec, { includeUnitResults: true });
    assert.deepEqual(updated.unit_results.map((unit) => unit.threshold), thresholds);
  });
}

test("the reference family gets BLS's all-tenure amount in each tenure", () => {
  const spm = defaultSpecForPreset("spm", REF);
  const pooled = { ...spm, housing_tenure_split: false };
  const missing = { ...REF, spm_all_tenure_bases: undefined };
  for (const year of REF.reference_years) {
    const bundle = unitBundle(year, {
      fips: [6, 6, 6], nper: [4, 4, 4], kids: [2, 2, 2], adults: [2, 2, 2],
      cash: [0, 0, 0],
    });
    const u = bundle.cohabiting;
    u.ten = [1, 2, 3];
    u.ce_thresh = u.ten.map((t) => REF.spm_base_thresholds[year][t]);
    const result = evaluateBundle(bundle, REF, pooled, { includeUnitResults: true });
    assert.deepEqual(result.unit_results.map((r) => r.threshold),
      Array(3).fill(REF.spm_all_tenure_bases[year]));
    assert.throws(() => evaluateBundle(bundle, missing, pooled), /all-tenure/);
    assert.doesNotThrow(() => evaluateBundle(bundle, missing, spm));
  }
});

test("corrected measures require the extract columns on CPS only", () => {
  const bundle = unitBundle(2019, {
    fips: [6], nper: [4], kids: [2], adults: [2], cash: [10000],
  });
  const spec = VARIANT_PRESETS.spm_consistent_2026.apply(REF);
  const u = bundle.cohabiting;
  u.house = [9000];
  u.c_house = [8000];
  u.c_other = [-20];
  u.c_thresh = [28913];
  const { resources, threshold } = evaluateBundle(bundle, REF, spec,
    { includeUnitResults: true }).unit_results[0];
  assert.equal(resources, 17980);
  assert.equal(threshold, 28913);
  delete u.c_house;
  assert.throws(() => evaluateBundle(bundle, REF, spec), /spm_2019_extract/);
  bundle.calculated_only = true;
  assert.doesNotThrow(() => evaluateBundle(bundle, REF, spec));
});

test("custom baskets use the shares behind the income reference year's factor", () => {
  assert.match(rentIndexMethod(), /housing shares Census used/);
  const bundle = unitBundle(2019, {
    fips: [11], nper: [4], kids: [2], adults: [2], cash: [0],
  });
  bundle.cohabiting.geo10k = [13073];
  const spec = withCeShare(defaultSpecForPreset("spm", REF), "0.78", REF);
  const cutoff = (ref) => evaluateBundle(bundle, ref, spec, { includeUnitResults: true })
    .unit_results[0].threshold;
  const ref = structuredClone(REF);
  const row = ref.ce_components.years[2019];
  row.census_geoadj_housing_shares = row.housing_share_of_threshold;
  assert.notEqual(cutoff(ref), cutoff(REF));
});

test("the HHS guideline scale is linear outside the HHS structure", () => {
  const scale = (threshold_structure, equivalence_scale = "hhs_guideline") =>
    effectiveEquivalenceScale({ threshold_structure, equivalence_scale });
  assert.equal(scale("administrative_guideline"), "hhs_guideline");
  assert.equal(scale("component_basket"), "linear_per_person");
  assert.equal(scale("orshansky_food_multiplier"), "linear_per_person");
  assert.equal(scale("component_basket", "three_parameter"), "three_parameter");
});

// parseScenarioQuery in Wizard.jsx copies a link's text settings onto the SPM
// default and passes the result to normalizeEquivalenceScale. Wizard.jsx also
// imports UI-kit components, so these cases build the same spec here.
const linkSpec = (query) => ({
  ...defaultSpecForPreset("spm", REF),
  ...Object.fromEntries(new URLSearchParams(query)),
});

test("a link with the HHS scale on another structure opens with the linear scale", () => {
  for (const structure of ["component_basket", "orshansky_food_multiplier"]) {
    const raw = linkSpec(
      `threshold_structure=${structure}&equivalence_scale=hhs_guideline`,
    );
    assert.equal(raw.equivalence_scale, "hhs_guideline");
    const spec = normalizeEquivalenceScale(raw);
    assert.deepEqual(spec, { ...raw, equivalence_scale: "linear_per_person" });
    // The parsed link object stays as it was.
    assert.equal(raw.equivalence_scale, "hhs_guideline");
  }
});

test("a link with the HHS scale on the HHS structure keeps the HHS scale", () => {
  const raw = linkSpec(
    "threshold_structure=administrative_guideline&equivalence_scale=hhs_guideline",
  );
  assert.equal(normalizeEquivalenceScale(raw), raw);
  assert.equal(normalizeEquivalenceScale(raw).equivalence_scale, "hhs_guideline");
  const fpl = defaultSpecForPreset("fpl", REF);
  assert.equal(normalizeEquivalenceScale(fpl).equivalence_scale, "hhs_guideline");
});

test("switching the FPL preset to another structure stores the linear scale", () => {
  // App's updateToggle passes each edited spec through the same helper.
  const fpl = defaultSpecForPreset("fpl", REF);
  for (const structure of ["component_basket", "orshansky_food_multiplier"]) {
    const next = normalizeEquivalenceScale({ ...fpl, threshold_structure: structure });
    assert.equal(next.equivalence_scale, "linear_per_person");
  }
});

test("the scale the page names is the one that sets the thresholds", () => {
  const cash = Array.from({ length: 81 }, (_, step) => step * 1000);
  const bundle = unitBundle(2025, {
    fips: cash.map(() => 6), nper: cash.map(() => 3), kids: cash.map(() => 0),
    adults: cash.map(() => 3), cash,
  });
  const rate = (spec) => evaluateBundle(bundle, REF, spec).all_pct;
  const opm = defaultSpecForPreset("opm", REF);
  const own = {
    orshansky_food_multiplier: "orshansky_48cell",
    administrative_guideline: "hhs_guideline",
  };
  for (const threshold_structure of ["component_basket", ...Object.keys(own)]) {
    const seen = new Set();
    for (const equivalence_scale of [
      "three_parameter", "orshansky_48cell", "nas_two_parameter", "linear_per_person", "hhs_guideline",
    ]) {
      const spec = { ...opm, threshold_structure, equivalence_scale };
      const applied = appliedEquivalenceScale(spec);
      assert.equal(rate(spec), rate({ ...spec, equivalence_scale: applied }), `${threshold_structure} ${equivalence_scale}`);
      assert.equal(Boolean(fixedScaleReason(spec)), threshold_structure in own);
      if (own[threshold_structure]) assert.equal(applied, own[threshold_structure]);
      seen.add(rate(spec));
    }
    assert.equal(seen.size > 1, !(threshold_structure in own), threshold_structure);
  }
  // The basket has no 48-cell matrix, so that choice gives the Betson scale.
  assert.equal(
    appliedEquivalenceScale({ threshold_structure: "component_basket", equivalence_scale: "orshansky_48cell" }),
    "three_parameter",
  );
});

test("every export that runs povcalc says how to install it", () => {
  assert.match(INSTALL_POVCALC, /git\+https:\/\/github\.com\/PolicyEngine\/povcalc/);
  const spec = defaultSpecForPreset("spm", REF);
  const python = generatePythonSnippetFromSpec(spec, "spm", 2025, REF);
  assert.ok(python.startsWith(`# ${INSTALL_POVCALC}\nfrom povcalc import`));
  assert.ok(generatePythonSnippetFromSpec(spec, "spm", 2025, REF, "microcosm").startsWith(`# ${INSTALL_POVCALC}\n`));
  assert.ok(generateStataSnippetFromSpec(spec, "spm", 2025, REF).includes(`\n* ${INSTALL_POVCALC}\n`));
  assert.ok(generateStataSnippetFromSpec(spec, "spm", 2025, REF, "cps", "bridge").includes(`# ${INSTALL_POVCALC}\n`));
  // The README says the same.
  const readme = readFileSync(new URL("../../../README.md", import.meta.url), "utf8");
  assert.ok(readme.includes(INSTALL_POVCALC.split(": ")[1]));
});

test("the stored scale follows the threshold structure", () => {
  const structures = [
    "component_basket",
    "orshansky_food_multiplier",
    "administrative_guideline",
  ];
  const scales = [
    "three_parameter",
    "orshansky_48cell",
    "nas_two_parameter",
    "linear_per_person",
    "hhs_guideline",
  ];
  for (const threshold_structure of structures) {
    for (const equivalence_scale of scales) {
      const spec = { threshold_structure, equivalence_scale };
      const shown = effectiveEquivalenceScale(spec);
      const stored = normalizeEquivalenceScale(spec);
      assert.equal(stored.equivalence_scale, shown);
      assert.equal(effectiveEquivalenceScale(stored), shown);
      assert.equal(normalizeEquivalenceScale(stored), stored);
      if (threshold_structure !== "administrative_guideline") {
        assert.notEqual(shown, "hhs_guideline");
      }
    }
  }
});

test("the engine applies the linear scale to an HHS spec on a CE basket", () => {
  const hhs = {
    ...defaultSpecForPreset("fpl", REF),
    threshold_structure: "component_basket",
  };
  const linear = { ...hhs, equivalence_scale: "linear_per_person" };
  const betson = { ...hhs, equivalence_scale: "three_parameter" };
  // Three adults in California on an income ladder that crosses both
  // thresholds: the linear scale gives about 0.83 and Betson gives 1.0.
  const cash = Array.from({ length: 81 }, (_, step) => step * 1000);
  const bundle = unitBundle(2025, {
    fips: cash.map(() => 6),
    nper: cash.map(() => 3),
    kids: cash.map(() => 0),
    adults: cash.map(() => 3),
    cash,
  });
  const [hhsRate, linearRate, betsonRate] = [hhs, linear, betson].map(
    (spec) => evaluateBundle(bundle, REF, spec).all_pct,
  );
  assert.equal(hhsRate, linearRate);
  assert.ok(linearRate < betsonRate, `${linearRate} < ${betsonRate}`);
});

test("an anchored Alaska threshold uses the anchor year's AK/HI ratio", () => {
  // The review's case: a four-person Alaska family with two children under
  // a 2021-anchored OPM threshold, evaluated in 2025.
  const ratios = REF.pe_parameters.derived.ak_hi_ratio_4p;
  const cpi = REF.inflation_indices.cpi_u.values;
  const uprated = Math.round(
    REF.opm_thresholds["2021"]["4|2|0"] * (cpi["2025"] / cpi["2021"]),
  );
  const at2021 = Math.round(uprated * ratios["2021"].AK);
  const at2025 = Math.round(uprated * ratios["2025"].AK);
  // The Python test expects the same two values.
  assert.deepEqual([at2021, at2025], [40816, 40813]);

  const spec = {
    ...defaultSpecForPreset("opm", REF),
    anchor_year: 2021,
    geographic_adjustment: "alaska_hawaii",
  };
  assert.equal(spec.inflation_index, "cpi_u");
  // A unit $1 below the 2021-ratio threshold is poor and a unit at it is
  // not. Under the 2025 ratio neither unit would be poor.
  const bundle = unitBundle(2025, {
    fips: [2, 2],
    nper: [4, 4],
    kids: [2, 2],
    adults: [2, 2],
    cash: [at2021 - 1, at2021],
  });
  assert.equal(evaluateBundle(bundle, REF, spec).all_pct, 50);
});

test("anchored OPM and HHS keep half-up rounding before health need", () => {
  const ref = structuredClone(REF);
  ref.opm_thresholds[2021]["4|2|0"] = 1003;
  ref.fpl_guidelines[2021].contiguous_48_dc = { base_1: 1003, increment: 0 };
  ref.inflation_indices.cpi_u.values[2021] = 2;
  ref.inflation_indices.cpi_u.values[2025] = 3;
  const health = (ref.hipm_benchmarks || ref.ppm_benchmarks).years;
  health[2021].aca_silver_40_monthly = health[2025].aca_silver_40_monthly;

  const bundle = unitBundle(2025, {
    fips: [6], nper: [4], kids: [2], adults: [2], cash: [1506],
  });
  bundle.related.geo10k = [5000];
  bundle.related.hin = [1];
  const [opm, fpl] = ["opm", "fpl"].map((preset) => ({
    ...defaultSpecForPreset(preset, ref), anchor_year: 2021,
  }));
  const unit = (spec) => evaluateBundle(
    bundle, ref, spec, { includeUnitResults: true },
  ).unit_results[0];

  // Inflation gives 1504.5 → 1505, then OPM geography gives 752.5 → 753.
  assert.equal(
    unit({ ...opm, geographic_adjustment: "acs_rent_index" }).threshold, 753,
  );
  assert.equal(unit(fpl).threshold, 1505);
  // Health need adds 1.5 to 1505 and rounds the total to the even dollar.
  assert.deepEqual(unit({ ...opm, include_health_insurance_need: true }), {
    resources: 1506, threshold: 1506, poor: false,
  });
});

test("the health need is added whole at every line and the multiplier skips it", () => {
  // A $38,000 non-health threshold and a $24,000 health need, as in the
  // Python test of the same rule.
  const rates = (preset, cash, threshold_multiplier = 1) => {
    const bundle = unitBundle(2025, {
      fips: [6], nper: [4], kids: [2], adults: [2], cash: [cash],
    });
    bundle.cohabiting.ce_thresh = [38000];
    bundle.cohabiting.hin = [24000];
    const spec = { ...defaultSpecForPreset(preset, REF), threshold_multiplier };
    const result = evaluateBundle(bundle, REF, spec, { includeUnitResults: true });
    return [
      result.unit_results[0].threshold, result.deep_50_pct, result.all_pct,
      result.near_200_pct, result.fgt1_pct,
    ].map((value) => Math.round(value * 100) / 100);
  };
  assert.deepEqual(rates("hipm", 20000), [62000, 100, 100, 100, 100]);
  assert.deepEqual(rates("hipm", 40000), [62000, 100, 100, 100, 57.89]);
  assert.deepEqual(rates("hipm", 43000), [62000, 0, 100, 100, 50]);
  assert.deepEqual(rates("hipm", 62000), [62000, 0, 0, 100, 0]);
  assert.deepEqual(rates("hipm", 100000), [62000, 0, 0, 0, 0]);
  assert.deepEqual(rates("hipm", 46000, 1.2), [69600, 100, 100, 100, 51.75]);
  assert.deepEqual(rates("hipm", 116000, 1.2), [69600, 0, 0, 0, 0]);
  assert.deepEqual(rates("hipm", 23999, 0), [24000, 100, 100, 100, 100]);
  // Measures without a health need keep plain multiples of the threshold.
  assert.deepEqual(rates("spm", 18999), [38000, 100, 100, 100, 50]);
  assert.deepEqual(rates("spm", 19000), [38000, 0, 100, 100, 50]);
  assert.deepEqual(rates("spm", 75999), [38000, 0, 0, 100, 0]);
  assert.deepEqual(rates("spm", 76000), [38000, 0, 0, 0, 0]);
  assert.deepEqual(rates("spm", 0, 0), [0, 0, 0, 0, 0]);
});

test("someone on the deep-poverty line is not below it, as in Python", () => {
  assert.equal(povertyLine(23000, 28000, 0.6, 0.5), 11900);
  assert.equal(povertyLine(23000, 26100, 1.1, 0.5), 15750);
  assert.equal(povertyGap(11900, 23000, 28000, 0.6), 0.5);
  assert.equal(povertyLine(23000.1, 28000, 1), 28000);
  assert.deepEqual([4999, 5000].map((r) => povertyGap(r, 0, 5000, 1)), [1, 0]);
});

test("infants without a coverage answer leave the uninsured group only with a health need", () => {
  // Two units: a poor one holding an infant and an uninsured person,
  // and one above the line holding an uninsured person.
  const bundle = unitBundle(2025, {
    fips: [6, 6], nper: [2, 1], kids: [1, 0], adults: [1, 1], cash: [0, 900000],
  });
  bundle.cohabiting.ce_thresh = [38000, 20000];
  bundle.cohabiting.w_unins = [2, 1];
  const uninsured = (preset) =>
    evaluateBundle(bundle, REF, defaultSpecForPreset(preset, REF)).uninsured_pct;
  // Without the column, as in older and Microcosm bundles, no one is left out.
  assert.equal(uninsured("hipm").toFixed(4), "66.6667");
  bundle.cohabiting.w_cov0 = [1, 0];
  assert.equal(uninsured("hipm").toFixed(4), "50.0000");
  assert.equal(uninsured("spm").toFixed(4), "66.6667");
});

test("recomputed CE thresholds round both half-dollar ties to even before scaling", () => {
  const bundle = unitBundle(2025, {
    fips: [6, 6], nper: [4, 4], kids: [2, 2], adults: [2, 2],
    cash: [8025, 8025],
  });
  bundle.cohabiting.ce_thresh = [32101, 32103];
  bundle.cohabiting.geo10k = [20000, 20000];
  const spec = {
    ...defaultSpecForPreset("spm", REF),
    geographic_adjustment: "none",
    threshold_multiplier: 0.5,
  };
  const result = evaluateBundle(bundle, REF, spec, { includeUnitResults: true });
  assert.deepEqual(result.unit_results, [
    { resources: 8025, threshold: 8025, poor: false },
    { resources: 8025, threshold: 8026, poor: true },
  ]);
  assert.equal(result.all_pct, 50);
});

test("an anchor year needs every reference table for that base year", () => {
  // parseScenarioQuery drops a link's base year that fails this check, and
  // the engine reports such a year unavailable.
  const spm = defaultSpecForPreset("spm", REF);
  const bundle = unitBundle(2025, {
    fips: [6], nper: [4], kids: [2], adults: [2], cash: [31234],
  });
  for (const year of REF.reference_years) {
    assert.equal(supportedAnchorYear(REF, String(year)), year);
    assert.equal(supportedAnchorYear(REF, year), year);
    const anchored = { ...spm, anchor_year: year };
    assert.ok(Number.isFinite(evaluateBundle(bundle, REF, anchored).all_pct));
  }
  for (const raw of ["2026", "2017", "1", "2019.5", "abc", "", "null"]) {
    assert.equal(supportedAnchorYear(REF, raw), null, raw);
  }
});

test("named OPM+ reports its 2021 base year unavailable when tables are missing", () => {
  const ref = structuredClone(REF);
  delete ref.opm_thresholds[2021];
  const spec = VARIANT_PRESETS.opm_plus.apply(ref);
  assert.equal(spec.anchor_year, 2021);
  assert.equal(spec.inflation_index, "cpi_u");
  assert.equal(supportedAnchorYear(ref, spec.anchor_year), null);

  const bundle = unitBundle(2025, {
    fips: [6], nper: [4], kids: [2], adults: [2], cash: [32648],
  });
  const result = evaluateBundle(bundle, ref, spec);
  assert.equal(result.anchor_year_available, false);
  assert.equal(headlineResult(result), null);
  assert.match(result.anchor_year_notice, /cannot anchor thresholds to 2021/);
});

test("an unsupported base year leaves the headline unavailable", () => {
  const spm = defaultSpecForPreset("spm", REF);
  const bundle = unitBundle(2025, {
    fips: [6], nper: [4], kids: [2], adults: [2], cash: [31234],
  });
  for (const anchor of [2026, 2017, 1, "abc"]) {
    for (const poolHousehold of [false, true]) {
      const spec = { ...spm, anchor_year: anchor, pool_household: poolHousehold };
      const label = `${anchor}, pool_household=${poolHousehold}`;
      const result = evaluateBundle(bundle, REF, spec);
      const notice =
        "povcalc has threshold tables for base years 2018–2025 only, so it " +
        `cannot anchor thresholds to ${anchor}.`;
      assert.equal(result.anchor_year_available, false, label);
      assert.equal(result.anchor_year_notice, notice, label);
      assert.equal(headlineResult(result), null, label);
      assert.equal(unavailableModelNotice(result, spec, 2025), notice, label);
    }
  }

  const supported = evaluateBundle(bundle, REF, { ...spm, anchor_year: 2019 });
  assert.equal(supported.anchor_year_available, undefined);
  assert.equal(headlineResult(supported), supported);
  assert.equal(unavailableModelNotice(supported, spm, 2025), null);

  // The notice reads the same tables as the check, gaps included.
  const gap = structuredClone(REF);
  delete gap.ce_components.years["2020"];
  assert.equal(supportedAnchorYear(gap, 2020), null);
  assert.equal(
    evaluateBundle(bundle, gap, { ...spm, anchor_year: 2020 })
      .anchor_year_notice,
    "povcalc has threshold tables for base years 2018–2019 and 2021–2025 " +
      "only, so it cannot anchor thresholds to 2020.",
  );
});

test("invalid threshold multipliers use the default and zero is applied", () => {
  const spec = defaultSpecForPreset("fpl", REF);
  const units = unitBundle(2025, {
    fips: [6, 6],
    nper: [1, 1],
    kids: [0, 0],
    adults: [1, 1],
    cash: [-1, 0],
  });
  const expected = REF.fpl_guidelines["2025"].contiguous_48_dc.base_1;
  for (const calculated_only of [false, true]) {
    const bundle = { ...units, calculated_only };
    const evaluate = (threshold_multiplier) =>
      evaluateBundle(
        bundle, REF, { ...spec, threshold_multiplier }, { includeUnitResults: true },
      );
    for (const invalid of [-1, Infinity, -Infinity, NaN]) {
      const result = evaluate(invalid);
      assert.deepEqual(result.unit_results, [
        { resources: -1, threshold: expected, poor: true },
        { resources: 0, threshold: expected, poor: true },
      ], String(invalid));
      assert.equal(result.all_pct, 100, String(invalid));
    }

    const zero = evaluate(0);
    assert.deepEqual(zero.unit_results, [
      { resources: -1, threshold: 0, poor: true },
      { resources: 0, threshold: 0, poor: false },
    ]);
    assert.equal(zero.all_pct, 50);
    assert.equal(evaluate(2).unit_results[0].threshold, expected * 2);
  }
});

test("Python export lists the tax and transfer overlays separately", () => {
  const base = defaultSpecForPreset("spm", REF);
  const spec = {
    ...base,
    pool_household: true,
    tax_model: "taxsim",
    transfer_source: "policyengine",
  };
  const py = generatePythonSnippetFromSpec(spec, null, 2025, REF);
  assert.match(
    py,
    /taxsim_2025\.csv\.gz\) via scripts\/build_taxsim_overlays\.py/,
  );
  assert.match(
    py,
    /policyengine_transfer_2025\.csv\.gz\) via scripts\/build_policyengine_overlays\.py/,
  );
  assert.doesNotMatch(py, /policyengine_tax_2025/);
  const both = generatePythonSnippetFromSpec(
    { ...spec, tax_model: "policyengine" }, null, 2025, REF,
  );
  assert.match(both, /policyengine_tax_2025\.csv\.gz/);
  assert.match(both, /policyengine_transfer_2025\.csv\.gz/);
  assert.doesNotMatch(
    generatePythonSnippetFromSpec(base, "spm", 2025, REF),
    /Prerequisite/,
  );
});

const TAX_FLAGS = [
  "include_federal_income_tax",
  "include_eitc",
  "include_refundable_ctc",
  "include_other_refundable_credits",
  "include_state_income_tax",
  "include_payroll_tax",
];
const spmWithoutTaxes = {
  ...defaultSpecForPreset("spm", REF),
  ...Object.fromEntries(TAX_FLAGS.map((flag) => [flag, false])),
};

for (const taxModel of ["taxsim", "policyengine"]) {
  test(`Python export omits the unused ${taxModel} tax prerequisite`, () => {
    const spec = {
      ...spmWithoutTaxes,
      tax_model: taxModel,
      transfer_source: "policyengine",
    };
    const py = generatePythonSnippetFromSpec(spec, "spm", 2025, REF);
    assert.doesNotMatch(py, /tax overlay/);
    assert.match(py, /policyengine_transfer_2025\.csv\.gz/);
  });
}

test("Python export needs PolicyEngine taxes only when a tax flag is on", () => {
  const spec = { ...spmWithoutTaxes, tax_model: "policyengine" };
  for (const year of [2018, 2019, 2020]) {
    for (const flag of TAX_FLAGS) {
      assert.throws(
        () =>
          generatePythonSnippetFromSpec({ ...spec, [flag]: true }, "spm", year, REF),
        /tax overlays cover 2021–2025/,
        flag,
      );
    }
    const transferSpec = { ...spec, transfer_source: "policyengine" };
    const transferNotice = exportRefusalNotice(transferSpec, year, REF);
    assert.match(transferNotice, /transfer overlays cover 2024–2025/);
    assert.doesNotMatch(transferNotice, /tax overlays/);
    assert.equal(exportRefusalNotice(spec, year, REF), null);
    const py = generatePythonSnippetFromSpec(spec, "spm", year, REF);
    assert.match(py, /tax_model="policyengine"/);
    for (const flag of TAX_FLAGS) assert.match(py, new RegExp(`${flag}=False`));
  }
});

test("the page needs a tax model's results only when a tax flag is on", () => {
  const year = 2020;
  // One unit below the threshold, one above, and no tax model's columns.
  const bundle = unitBundle(year, {
    fips: [6, 6], nper: [4, 4], kids: [2, 2], adults: [2, 2], cash: [1, 99999],
  });
  bundle.cohabiting.ce_thresh = [31234, 31234];
  const rate = evaluateBundle(bundle, REF, spmWithoutTaxes).all_pct;
  assert.equal(rate, 50);
  for (const tax_model of ["policyengine", "taxsim"]) {
    const spec = { ...spmWithoutTaxes, tax_model };
    const result = evaluateBundle(bundle, REF, spec);
    assert.equal(headlineResult(result)?.all_pct, rate, tax_model);
    assert.equal(unavailableModelNotice(result, spec, year), null, tax_model);
    assert.equal(overlayCoverageNotice(spec, year), null, tax_model);
    for (const flag of TAX_FLAGS) {
      const taxed = { ...spec, [flag]: true };
      const missing = evaluateBundle(bundle, REF, taxed);
      assert.equal(headlineResult(missing), null, `${tax_model} ${flag}`);
      assert.match(
        unavailableModelNotice(missing, taxed, year),
        /results are not available for 2020/,
        `${tax_model} ${flag}`,
      );
    }
  }
});

test("the engine and the exports refuse a threshold rule povcalc does not have", () => {
  const year = 2025;
  const bundle = unitBundle(year, {
    fips: [6], nper: [4], kids: [2], adults: [2], cash: [31234],
  });
  for (const preset of ["spm", "opm", "fpl"]) {
    const base = defaultSpecForPreset(preset, REF);
    for (const value of ["junk", "constructor", "__proto__", undefined]) {
      for (const [field, spec] of [
        ["threshold_structure", base],
        ["geographic_adjustment", base],
        ["inflation_index", { ...base, anchor_year: 2021 }],
        ["inflation_index", { ...base, anchor_year: year }],
      ]) {
        const unknown = { ...spec, [field]: value };
        const message = `Unknown ${field} '${value}'.`;
        const refused = { message };
        const label = `${preset} ${field}=${value}`;
        assert.throws(() => evaluateBundle(bundle, REF, unknown), refused, label);
        assert.equal(exportRefusalNotice(unknown, year, REF), message, label);
        for (const generate of [
          () => generatePythonSnippetFromSpec(unknown, null, year, REF),
          () => generateStataSnippetFromSpec(unknown, null, year, REF),
          () => generateStataSnippetFromSpec(
            unknown, null, year, REF, "cps", "bridge",
          ),
        ]) {
          assert.throws(generate, refused, label);
        }
      }
      // Without a base year, no threshold reads the index.
      const { elapsed_ms: _a, ...expected } = evaluateBundle(bundle, REF, base);
      const { elapsed_ms: _b, ...unanchored } = evaluateBundle(
        bundle, REF, { ...base, inflation_index: value },
      );
      assert.deepEqual(unanchored, expected, preset);
    }
  }
});

test("Python export refuses years the overlay cache cannot supply", () => {
  // App.jsx shows this notice, through exportRefusalNotice, in place of the
  // code for these years.
  const base = defaultSpecForPreset("spm", REF);
  const transfers = { ...base, transfer_source: "policyengine" };
  const taxes = { ...base, tax_model: "policyengine" };
  for (const [spec, years, message] of [
    [transfers, [2024, 2025], /transfer overlays cover 2024–2025/],
    [taxes, [2021, 2022, 2023, 2024, 2025], /tax overlays cover 2021–2025/],
  ]) {
    for (const year of REF.reference_years) {
      // BLS's CE choices add no notice of their own.
      assert.equal(
        exportRefusalNotice(spec, year, REF),
        overlayCoverageNotice(spec, year),
        String(year),
      );
      if (years.includes(year)) {
        assert.equal(overlayCoverageNotice(spec, year), null, String(year));
        assert.doesNotThrow(
          () => generatePythonSnippetFromSpec(spec, null, year, REF),
        );
      } else {
        assert.match(overlayCoverageNotice(spec, year), message);
        assert.throws(
          () => generatePythonSnippetFromSpec(spec, null, year, REF),
          message,
        );
      }
    }
  }
  // Microcosm builds its own PolicyEngine US results for 2024 and 2025.
  assert.equal(overlayCoverageNotice(transfers, 2024, "microcosm"), null);
  assert.match(
    generatePythonSnippetFromSpec(base, null, 2024, REF, "microcosm"),
    /evaluate_microcosm_measure\(2024/,
  );
});

test("CPS export refuses partial pooling", () => {
  const spm = defaultSpecForPreset("spm", REF);
  for (const field of [
    "pool_cohabiting_partners",
    "pool_foster_children",
    "pool_unrelated_children_under_15",
    "pool_related_subfamilies",
  ]) {
    const spec = { ...spm, [field]: false };
    const notice = exportRefusalNotice(spec, 2025, REF);
    assert.match(notice, /so povcalc cannot export/i, field);
    assert.equal(exportRefusalNotice(spec, 2025, REF, "microcosm"), null, field);
  }
});

test("CPS export refuses exclusion flags that disagree with the computed unit", () => {
  for (const preset of ["spm", "opm"]) {
    const base = defaultSpecForPreset(preset, REF);
    const spec = {
      ...base,
      exclude_unrelated_children_under_15:
        !base.exclude_unrelated_children_under_15,
    };
    assert.match(
      exportRefusalNotice(spec, 2025, REF),
      /so povcalc cannot export/i,
      preset,
    );
  }
});

test("CPS sharing units available through links pass the export check", () => {
  for (const preset of ["opm", "spm", "fpl", "hipm"]) {
    assert.equal(
      exportRefusalNotice(defaultSpecForPreset(preset, REF), 2025, REF),
      null,
      preset,
    );
  }
  for (const [name, variant] of Object.entries(VARIANT_PRESETS)) {
    assert.equal(
      exportRefusalNotice(variant.apply(REF), 2025, REF),
      null,
      name,
    );
  }

  const opm = defaultSpecForPreset("opm", REF);
  const split = { ...opm, pool_related_subfamilies: false };
  const pooled = {
    ...opm,
    pool_cohabiting_partners: true,
    pool_foster_children: true,
    pool_unrelated_children_under_15: true,
    exclude_unrelated_children_under_15: false,
  };
  for (const spec of [split, pooled, { ...pooled, pool_household: true }]) {
    assert.equal(exportRefusalNotice(spec, 2025, REF), null);
  }
});

test("each depth label names the line its rate uses, however precise the multiplier", () => {
  const spm = defaultSpecForPreset("spm", REF);
  const health = { include_health_insurance_need: true };
  // Single renters with the given cash, a $17,000 SPM threshold and a $3,000
  // health need.
  const renters = (cash) => {
    const same = (value) => cash.map(() => value);
    const bundle = unitBundle(2025, {
      fips: same(6), nper: same(1), kids: same(0), adults: same(1), cash,
    });
    Object.assign(bundle.cohabiting, { ce_thresh: same(17000), hin: same(3000) });
    return bundle;
  };
  const lineAt = (spec) => evaluateBundle(renters([0]), REF, spec, { includeUnitResults: true })
    .unit_results[0].threshold;
  const line = lineAt(spm);
  assert.equal(line, 17000);
  for (const [fields, need] of [[{}, 0], [health, lineAt({ ...spm, ...health }) - line]]) {
    assert.equal(need > 0, Boolean(fields.include_health_insurance_need));
    const plain = { ...spm, ...fields };
    for (const multiplier of [1.00001, 0.00001, 1.23456, 0.999996, 1.1, 1 / 3]) {
      const spec = { ...plain, threshold_multiplier: multiplier };
      // Two renters a hundredth of a cent to either side of each depth line.
      const cash = [0.5, 2].flatMap((multiple) =>
        [-1e-4, 1e-4].map((gap) => line * multiple * multiplier + need + gap));
      const bundle = renters(cash);
      const result = evaluateBundle(bundle, REF, spec);
      assert.deepEqual([result.deep_50_pct, result.near_200_pct], [25, 75], `${multiplier}`);
      const labels = depthLabels(spec, REF);
      for (const [label, rate] of [
        [labels.deep, result.deep_50_pct], [labels.near, result.near_200_pct],
      ]) {
        const [, stated, whose] = /^Below ([\d.]+)% of (this measure's)?/.exec(label);
        assert.equal(Boolean(whose), multiplier === 1 / 3, label);
        const share = Number(`${stated}e-2`) * (whose ? multiplier : 1);
        const own = { ...plain, threshold_multiplier: share };
        assert.equal(evaluateBundle(bundle, REF, own).all_pct, rate, `${label}, ${multiplier}`);
      }
    }
  }
});

test("a depth label never rounds its line, even in the last digit", () => {
  const spm = defaultSpecForPreset("spm", REF);
  const labels = (threshold_multiplier, fields = {}) =>
    Object.values(depthLabels({ ...spm, ...fields, threshold_multiplier }, REF));
  const need = { include_health_insurance_need: true };
  const rest = "non-health threshold, plus the full health need";
  // 1 + 2^-52 lifts the half line above a renter whose resources are exactly
  // half the threshold, so "Below 50% of the SPM threshold" would be untrue.
  assert.deepEqual(labels(1 + 2 ** -52), [
    "Below 50% of this measure's threshold", "Below 200% of this measure's threshold",
  ]);
  // Doubling a 15-digit multiplier can take a sixteenth digit.
  assert.equal(labels(0.666666666666667)[1], "Below 200% of this measure's threshold");
  assert.deepEqual(labels(1 / 3, need), [
    `Below 50% of this measure's ${rest}`, `Below 200% of this measure's ${rest}`,
  ]);
  assert.deepEqual(labels(-0), ["Below 0% of the SPM threshold", "Below 0% of the SPM threshold"]);
  // Every multiplier with up to six decimals prints in full.
  for (let i = 0; i < 4000; i += 1) {
    const written = (i * 0.000997).toFixed(6);
    if (Number(written) === 1) continue;
    for (const [k, label] of labels(Number(written)).entries()) {
      const digits = (BigInt(written.replace(".", "")) * [50n, 200n][k]).toString().padStart(7, "0");
      const exact = `${digits.slice(0, -6)}.${digits.slice(-6)}`.replace(/\.?0+$/, "");
      assert.equal(label, `Below ${exact}% of the SPM threshold`, written);
    }
  }
});

test("no export pairs health insurance with a base year", () => {
  const notice = healthBaseYearNotice("povcalc cannot export these settings");
  const spm = defaultSpecForPreset("spm", REF);
  const health = [
    { include_health_insurance_need: true },
    { include_health_insurance_benefit: true },
    { include_health_insurance_need: true, include_health_insurance_benefit: true },
  ];
  for (const fields of health) {
    const annual = { ...spm, ...fields };
    const anchored = { ...annual, anchor_year: 2019 };
    assert.ok(isHealthInclusive(annual));
    assert.equal(exportRefusalNotice(annual, 2025, REF), null);
    assert.equal(exportRefusalNotice(anchored, 2025, REF), notice);
    for (const generate of [generatePythonSnippetFromSpec, generateStataSnippetFromSpec]) {
      assert.throws(() => generate(anchored, null, 2025, REF), new Error(notice));
    }
    assert.deepEqual(withoutHealthBaseYear(anchored), annual);
    assert.equal(withoutHealthBaseYear(annual), annual);
  }
  // Every named measure keeps the base year it has.
  for (const { apply } of Object.values(VARIANT_PRESETS)) {
    const spec = apply(REF);
    assert.equal(withoutHealthBaseYear(spec), spec);
  }
  const anchored = { ...spm, anchor_year: 2019 };
  assert.equal(withoutHealthBaseYear(anchored), anchored);
  assert.equal(exportRefusalNotice(anchored, 2025, REF), null);
});

test("native Stata uses the default for an invalid threshold multiplier", () => {
  const spec = defaultSpecForPreset("spm", REF);
  const exportedMultiplier = (threshold_multiplier) => {
    const snippet = generateStataSnippetFromSpec(
      { ...spec, threshold_multiplier }, "spm", 2025, REF,
    );
    return snippet.match(/SPM_POVTHRESHOLD \* ([^)]+)\)/)?.[1];
  };
  for (const invalid of [-1, Infinity, -Infinity, NaN]) {
    assert.equal(exportedMultiplier(invalid), "1", String(invalid));
  }
  assert.equal(exportedMultiplier(0), "0");
});

test("the native Stata closing command uses the normalized multiplier", () => {
  const spec = { ...defaultSpecForPreset("spm", REF), threshold_multiplier: NaN };
  const native = generateStataSnippetFromSpec(spec, null, 2025, REF);
  assert.match(
    native.split("\n").at(-1),
    /generate_stata_do\(PovertyMeasure\.from_preset\("spm"\), 2025, mode="native"\)/,
  );
});

const NATIVE_WARNING = /WARNING: Native Stata cannot replicate these options/;

test("native Stata stops before estimating with the published housing values", () => {
  const spm = defaultSpecForPreset("spm", REF);
  for (const year of BUNDLE_YEARS) {
    const unadjusted = { ...spm, geographic_adjustment: "none" };
    const custom = {
      ...spm, harmonize_ce_methodology: true, include_housing_subsidies: false,
    };
    for (const [spec, reason] of [
      [custom, /recovering the ACS rent index/],
      [unadjusted, /recomputing the housing subsidy cap/],
    ]) {
      const native = generateStataSnippetFromSpec(spec, null, year, REF);
      assert.match(native, NATIVE_WARNING);
      assert.match(native, reason);
      assert.match(native, /^exit 198$/m);
      assert.doesNotMatch(native, /import delimited|summarize poor/);
      assert.match(native, /mode="python_bridge"/);
      const bridge = generateStataSnippetFromSpec(spec, null, year, REF, "cps", "bridge");
      assert.ok(bridge.includes(generatePythonSnippetFromSpec(spec, null, year, REF)));
    }
    const noHousing = { ...unadjusted, include_housing_subsidies: false };
    assert.doesNotMatch(
      generateStataSnippetFromSpec(noHousing, null, year, REF),
      /housing subsidy cap|exit 198/,
    );
  }
});

for (const preset of ["opm", "spm", "fpl", "hipm"]) {
  test(`native Stata export for the ${preset} preset`, () => {
    const spec = defaultSpecForPreset(preset, REF);
    const native = generateStataSnippetFromSpec(spec, preset, 2025, REF);
    if (preset === "opm") {
      assert.equal(NATIVE_WARNING.test(native), false);
      assert.match(native, /gen byte poor = \(PERLIS == 1\) if POV_UNIV == 1/);
    } else if (preset === "spm") {
      assert.equal(NATIVE_WARNING.test(native), false);
      assert.match(native, /gen byte poor = \(rec_res < SPM_POVTHRESHOLD \* 1\)/);
    } else {
      assert.equal(NATIVE_WARNING.test(native), true, "missing native warning");
    }
  });
}

for (const [name, variant] of Object.entries(VARIANT_PRESETS)) {
  test(`native Stata identifies whether it reproduces ${name}`, () => {
    const spec = variant.apply(REF);
    const native = generateStataSnippetFromSpec(spec, null, 2025, REF);
    if (["spm_deep_50pct", "spm_200pct"].includes(name)) {
      assert.equal(NATIVE_WARNING.test(native), false);
      assert.ok(
        native.includes(`rec_res < SPM_POVTHRESHOLD * ${spec.threshold_multiplier}`),
      );
    } else {
      assert.equal(NATIVE_WARNING.test(native), true, "missing native warning");
    }
  });

  test(`native Stata includes the Python spec literal for ${name}`, () => {
    const spec = variant.apply(REF);
    const native = generateStataSnippetFromSpec(spec, null, 2025, REF);
    const python = generatePythonSnippetFromSpec(spec, null, 2025, REF);
    const literal = python.match(/^spec = ([\s\S]+)\nprint\(/m)[1];
    const command = native.split("\n").at(-1);
    assert.ok(
      command.includes(`generate_stata_do(${literal.replace(/\n\s*/g, " ")}, 2025`),
      "closing command must pass the spec literal",
    );
  });
}

// Each change the page can make to one setting of the published SPM or OPM
// spec, on every shipped bundle. The template computes the published measure
// (the SPM template with the requested multiplier), so the export must warn,
// naming the setting, whenever the change moves some unit's resources or
// threshold, and must not warn when it moves none in any year. A component
// that is zero in one year's data still warns. Where the export check refuses
// a spec (a year without the overlay it needs, or sharing fields the page's
// controls never set alone), the export throws its notice.
const SETTING_OPTIONS = {
  tax_model: ["census_tax_model", "taxsim", "policyengine"],
  transfer_source: ["reported_receipt", "reported_dollars_only", "policyengine"],
  threshold_structure: [
    "component_basket",
    "orshansky_food_multiplier",
    "administrative_guideline",
  ],
  geographic_adjustment: ["acs_rent_index", "none", "alaska_hawaii"],
  equivalence_scale: [
    "three_parameter",
    "nas_two_parameter",
    "linear_per_person",
    "orshansky_48cell",
    "hhs_guideline",
  ],
  inflation_index: Object.keys(REF.inflation_indices),
  nas_child_weight: [0.5],
  nas_economy_scale: [0.6],
  threshold_multiplier: [0.5, 2],
};

function singleSettingChanges(base, year) {
  const changes = [];
  for (const [field, value] of Object.entries(base)) {
    if (field === "pool_household") continue;
    let alternatives;
    if (typeof value === "boolean") alternatives = [!value];
    else if (field === "anchor_year") alternatives = [year, year - 1];
    else if (field === "ce_reference_share") alternatives = [value * 0.9];
    else if (field === "other_needs_multiplier") alternatives = [value * 1.1];
    else alternatives = (SETTING_OPTIONS[field] ?? []).filter((v) => v !== value);
    for (const alternative of alternatives) changes.push([field, alternative]);
  }
  return changes;
}

function unitsMatch(a, b) {
  const ua = a.unit_results;
  const ub = b.unit_results;
  if (!ua || !ub || ua.length !== ub.length) return false;
  return ua.every(
    (unit, i) =>
      unit.resources === ub[i].resources && unit.threshold === ub[i].threshold,
  );
}

test("native Stata warns exactly for single changes that move a unit", () => {
  // key -> {moves: years where some unit moves, outcomes: per year}
  const seen = new Map();
  for (const year of BUNDLE_YEARS) {
    const bundle = JSON.parse(
      gunzipSync(
        readFileSync(
          new URL(`../../public/data/units_${year}.json.gz`, import.meta.url),
        ),
      ),
    );
    const evaluate = (spec) =>
      evaluateBundle(bundle, REF, spec, { includeUnitResults: true });
    for (const preset of ["spm", "opm"]) {
      const base = defaultSpecForPreset(preset, REF);
      for (const [field, value] of singleSettingChanges(base, year)) {
        const spec = { ...base, [field]: value };
        const key = `${preset} ${field}=${field === "anchor_year" ? (value === year ? "own year" : "prior year") : JSON.stringify(value)}`;
        const entry = seen.get(key) ?? { moves: [], outcomes: [] };
        seen.set(key, entry);
        let native;
        try {
          native = generateStataSnippetFromSpec(spec, null, year, REF);
        } catch (err) {
          assert.equal(err.message, exportRefusalNotice(spec, year, REF), key);
          entry.outcomes.push("refused");
          continue;
        }
        const cohab = usesCohabitingUnit(spec);
        const template = {
          ...defaultSpecForPreset(cohab ? "spm" : "opm", REF),
          threshold_multiplier: cohab ? spec.threshold_multiplier : 1,
        };
        if (!unitsMatch(evaluate(spec), evaluate(template))) entry.moves.push(year);
        if (!NATIVE_WARNING.test(native)) {
          entry.outcomes.push("clean");
          continue;
        }
        entry.outcomes.push("warn");
        const bullet =
          field === "threshold_structure" && value === "administrative_guideline"
            ? /^\*   - HHS poverty guideline thresholds$/m
            : new RegExp(`^\\*   - ${field}=`, "m");
        assert.match(native, bullet, `${key} (${year})`);
      }
    }
  }
  const silent = [];
  const noisy = [];
  for (const [key, { moves, outcomes }] of seen) {
    if (moves.length > 0 && outcomes.includes("clean")) silent.push(`${key} moves units in ${moves.join(", ")}`);
    if (moves.length === 0 && outcomes.includes("warn")) noisy.push(key);
  }
  assert.deepEqual(silent, [], "warning-free exports that change the measure");
  assert.deepEqual(noisy, [], "warnings for changes no unit sees in any year");
  // Refused in every year: a sharing unit other than the one the page
  // computes. Turning on an OPM benefit or deduction that needs the full SPM
  // unit makes the controls pool it too.
  assert.deepEqual(
    [...seen]
      .filter(([, e]) => e.outcomes.every((o) => o === "refused"))
      .map(([k]) => k)
      .sort(),
    [
      "opm deduct_child_support_paid=true",
      "opm deduct_work_and_childcare=true",
      "opm exclude_unrelated_children_under_15=false",
      "opm include_broadband_subsidies=true",
      "opm include_housing_subsidies=true",
      "opm include_liheap=true",
      "opm include_school_lunch=true",
      "opm include_snap=true",
      "opm include_wic=true",
      "opm pool_cohabiting_partners=true",
      "opm pool_foster_children=true",
      "opm pool_unrelated_children_under_15=true",
      "spm exclude_unrelated_children_under_15=true",
      "spm pool_cohabiting_partners=false",
      "spm pool_foster_children=false",
      "spm pool_related_subfamilies=false",
      "spm pool_unrelated_children_under_15=false",
    ],
  );
});

// The settings whose effect depends on another one, changed two at a time:
// a do-file without a warning must still compute the published measure.
const CONDITIONAL_SETTINGS = [
  "transfer_source",
  "include_snap",
  "include_liheap",
  "include_housing_subsidies",
  "include_school_lunch",
  "include_wic",
  "include_broadband_subsidies",
  "anchor_year",
  "inflation_index",
  "deduct_work_and_childcare",
  "cap_work_and_childcare",
  "equivalence_scale",
  "nas_child_weight",
  "nas_economy_scale",
  "threshold_structure",
  "tax_model",
  "include_federal_income_tax",
  "include_payroll_tax",
  "housing_tenure_split",
  "harmonize_ce_methodology",
];

test("native Stata stays silent only for the published measure when two settings change", () => {
  for (const year of [2020, 2025]) {
    const bundle = JSON.parse(
      gunzipSync(
        readFileSync(
          new URL(`../../public/data/units_${year}.json.gz`, import.meta.url),
        ),
      ),
    );
    const evaluate = (spec) =>
      evaluateBundle(bundle, REF, spec, { includeUnitResults: true });
    for (const preset of ["spm", "opm"]) {
      const base = defaultSpecForPreset(preset, REF);
      const changes = singleSettingChanges(base, year).filter(([field]) =>
        CONDITIONAL_SETTINGS.includes(field),
      );
      let silentChecked = 0;
      for (let i = 0; i < changes.length; i++) {
        for (let j = i + 1; j < changes.length; j++) {
          const [f1, v1] = changes[i];
          const [f2, v2] = changes[j];
          if (f1 === f2) continue;
          const spec = { ...base, [f1]: v1, [f2]: v2 };
          let native;
          try {
            native = generateStataSnippetFromSpec(spec, null, year, REF);
          } catch {
            continue;
          }
          if (NATIVE_WARNING.test(native)) continue;
          const cohab = usesCohabitingUnit(spec);
          const template = {
            ...defaultSpecForPreset(cohab ? "spm" : "opm", REF),
            threshold_multiplier: cohab ? spec.threshold_multiplier : 1,
          };
          assert.ok(
            unitsMatch(evaluate(spec), evaluate(template)),
            `${year} ${preset} ${f1}=${JSON.stringify(v1)} ${f2}=${JSON.stringify(v2)}`,
          );
          silentChecked++;
        }
      }
      assert.ok(silentChecked > 10, `${year} ${preset}: ${silentChecked} pairs`);
    }
  }
});

test("related families ignore yes/no in-kind benefits under reported dollars", () => {
  // Reported dollars cover only SNAP and LIHEAP, and related families never
  // count the Census values of the other benefits, so turning one on changes
  // no unit.
  const base = {
    ...defaultSpecForPreset("opm", REF),
    transfer_source: "reported_dollars_only",
  };
  const template = defaultSpecForPreset("opm", REF);
  for (const year of BUNDLE_YEARS) {
    const bundle = JSON.parse(
      gunzipSync(
        readFileSync(
          new URL(`../../public/data/units_${year}.json.gz`, import.meta.url),
        ),
      ),
    );
    const evaluate = (spec) =>
      evaluateBundle(bundle, REF, spec, { includeUnitResults: true });
    const expected = evaluate(template);
    for (const field of [
      "include_housing_subsidies",
      "include_school_lunch",
      "include_wic",
      "include_broadband_subsidies",
    ]) {
      const spec = { ...base, [field]: true };
      assert.ok(unitsMatch(evaluate(spec), expected), `${year} ${field}`);
      assert.doesNotMatch(
        generateStataSnippetFromSpec(spec, null, year, REF),
        NATIVE_WARNING,
        `${year} ${field}`,
      );
    }
  }
});

test("reported dollars without SNAP or LIHEAP drop in-kind values only on SPM units", () => {
  const changes = {
    transfer_source: "reported_dollars_only",
    include_snap: false,
    include_liheap: false,
  };
  // SPM units lose the Census values of housing, school lunch, WIC and
  // broadband; related families never counted them.
  const spm = { ...defaultSpecForPreset("spm", REF), ...changes };
  assert.match(
    generateStataSnippetFromSpec(spm, null, 2025, REF),
    /^\*   - transfer_source="reported_dollars_only"/m,
  );
  const opm = { ...defaultSpecForPreset("opm", REF), ...changes };
  assert.doesNotMatch(
    generateStataSnippetFromSpec(opm, null, 2025, REF),
    NATIVE_WARNING,
  );
});

test("an anchored variant in its own base year exports like the unanchored one", () => {
  for (const [name, variant] of Object.entries(VARIANT_PRESETS)) {
    const spec = variant.apply(REF);
    const year = spec.anchor_year;
    if (!BUNDLE_YEARS.includes(year)) continue;
    const unanchored = {
      ...spec,
      anchor_year: null,
      inflation_index: defaultSpecForPreset("spm", REF).inflation_index,
    };
    const footerless = (s) => s.split("\n").slice(0, -2).join("\n");
    assert.equal(
      footerless(generateStataSnippetFromSpec(spec, null, year, REF)),
      footerless(generateStataSnippetFromSpec(unanchored, null, year, REF)),
      name,
    );
  }
});

test("the native Stata closing command runs povcalc on the spec literal", () => {
  for (const [name, spec] of [
    ["spm", defaultSpecForPreset("spm", REF)],
    ["opm", defaultSpecForPreset("opm", REF)],
    ...Object.entries(VARIANT_PRESETS).map(([k, v]) => [k, v.apply(REF)]),
  ]) {
    const native = generateStataSnippetFromSpec(spec, null, 2025, REF);
    const [lead, command] = native.split("\n").slice(-2);
    const needsBridge = [
      "spm_consistent_2026", "spm_ce_no_internet", "spm_ce_cash_only",
      "spm_no_geoadj", "spm_nas",
    ].includes(name);
    const mode = needsBridge ? "python_bridge" : "native";
    assert.equal(
      lead,
      `* For the full ${needsBridge ? "Python bridge" : "native"} .do file from povcalc:`,
      name,
    );
    const literal = generatePythonSnippetFromSpec(spec, null, 2025, REF)
      .match(/^spec = ([\s\S]+)\nprint\(/m)[1]
      .replace(/\n\s*/g, " ");
    assert.equal(
      command,
      "*   python -c 'from povcalc import PovertyMeasure, generate_stata_do; " +
        `print(generate_stata_do(${literal.replaceAll("'", "'\\''")}, 2025, mode="${mode}"))'`,
      name,
    );
  }
});

test("native Stata sends HHS guideline measures to the bridge", () => {
  const base = defaultSpecForPreset("fpl", REF);
  for (const pool of [false, true]) {
    const spec = {
      ...base,
      anchor_year: 2021,
      geographic_adjustment: "acs_rent_index",
      pool_cohabiting_partners: pool,
      pool_foster_children: pool,
      pool_unrelated_children_under_15: pool,
      exclude_unrelated_children_under_15: !pool,
    };
    const native = generateStataSnippetFromSpec(spec, "fpl", 2025, REF);
    assert.match(native, /WARNING: Native Stata cannot replicate these options/);
    assert.match(native, /^\*   - HHS poverty guideline thresholds$/m);
    assert.match(native, /Switch to "Stata 16\+ bridge"/);
    assert.doesNotMatch(native, /^gen byte poor\b/m);
    assert.doesNotMatch(native, /^summarize poor\b/m);
  }
});

test("the Stata bridge keeps the selected HHS anchor and geography", () => {
  const spec = {
    ...defaultSpecForPreset("fpl", REF),
    anchor_year: 2021,
    geographic_adjustment: "acs_rent_index",
  };
  const bridge = generateStataSnippetFromSpec(
    spec, "fpl", 2025, REF, "cps", "bridge",
  );
  assert.match(bridge, /^\* Reproducible Stata 16\+ Python bridge/);
  assert.match(bridge, /"fpl_100pct"/);
  assert.match(bridge, /anchor_year=2021/);
  assert.match(bridge, /geographic_adjustment="acs_rent_index"/);
});

test("coverage notices name every missing PolicyEngine US overlay", () => {
  const spec = {
    ...defaultSpecForPreset("spm", REF),
    tax_model: "policyengine",
    transfer_source: "policyengine",
  };
  const taxWindow = /tax overlays cover 2021–2025/;
  const transferWindow = /transfer overlays cover 2024–2025/;
  for (const year of REF.reference_years) {
    const notice = overlayCoverageNotice(spec, year);
    assert.equal(exportRefusalNotice(spec, year, REF), notice);
    if (year < 2024) {
      assert.match(notice, transferWindow);
      if (year < 2021) {
        assert.match(notice, taxWindow);
      } else {
        assert.doesNotMatch(notice, taxWindow);
      }
    } else {
      assert.equal(notice, null);
    }
  }
});

test("a lower cap reduces both CPS and PolicyEngine benefits but leaves price anchors alone", () => {
  const bundle = unitBundle(2025, {
    fips: [11], nper: [4], kids: [2], adults: [2], cash: [20000],
  });
  const u = bundle.cohabiting;
  u.ce_thresh = [REF.spm_base_thresholds[2025][3]];
  u.house = [15000];
  const published = defaultSpecForPreset("spm", REF);
  const custom = { ...withCeShare(published, "0.78", REF), other_needs_multiplier: 1 };
  const resources = (spec) =>
    evaluateBundle(bundle, REF, spec, { includeUnitResults: true }).unit_results[0].resources;
  assert.ok(resources(custom) < resources(published));
  assert.equal(resources(VARIANT_PRESETS.spm_anchored_2019_cpi_u.apply(REF)), resources(published));
  assert.equal(resources({ ...custom, include_housing_subsidies: false }), 20000);
  for (const key of ["snap", "ssi", "tanf", "house", "lunch", "liheap", "wic", "bb"]) {
    u[`pe_${key}`] = u[key];
  }
  assert.equal(resources({ ...custom, transfer_source: "policyengine" }), resources(custom));
});

test("2025 SPM multiples and health need alone leave the housing cap unchanged", () => {
  const bundle = unitBundle(2025, {
    fips: [11], nper: [4], kids: [2], adults: [2], cash: [0],
  });
  Object.assign(bundle.cohabiting, {
    ce_thresh: [REF.spm_base_thresholds[2025][3]],
    hin: [20], house: [1], hh: [0], hh_ref: [1],
  });
  for (const spec of [
    defaultSpecForPreset("spm", REF),
    VARIANT_PRESETS.spm_deep_50pct.apply(REF),
    VARIANT_PRESETS.spm_200pct.apply(REF),
    defaultSpecForPreset("hipm", REF),
  ]) {
    for (const pool_household of [false, true]) {
      const result = evaluateBundle(bundle, REF, { ...spec, pool_household }, { includeUnitResults: true });
      assert.equal(result.n_units, 1);
      assert.equal(result.unit_results[0].resources, 1);
    }
  }
});

test("legal families follow spm_index when identical subsidies appear in reverse order", () => {
  const bundle = unitBundle(2024, {
    fips: Array(5).fill(11), nper: Array(5).fill(4), kids: Array(5).fill(2),
    adults: Array(5).fill(2), cash: [0, 60000, 0, 0, 0],
  });
  const source = bundle.cohabiting;
  for (const key of ["ssi", "tanf", "snap"]) source[`pe_${key}`] = source[key];
  source.pe_house = [6000, 6000, 0, 0, 0];
  // Same subsidy, tenure, state and rent factor, but only the first source
  // has a low enough payment to retain its subsidy under the family cap.
  bundle.related = {
    ...source, spm_index: [1, 0, 2, 3, 4], nper: Array(5).fill(1),
    kids: Array(5).fill(0), adults: Array(5).fill(1), cash: [0, 15000, 0, 0, 60000],
  };
  bundle.split_related = { ...bundle.related, cash: [0, 15000, 0, 60000, 60000] };
  for (const [section, expected] of [["related", 60], ["split_related", 40]]) {
    const spec = {
      ...defaultSpecForPreset("opm", REF),
      transfer_source: "policyengine", include_housing_subsidies: true,
      threshold_structure: "component_basket", housing_tenure_split: true,
      geographic_adjustment: "acs_rent_index", equivalence_scale: "three_parameter",
      pool_related_subfamilies: section === "related",
    };
    assert.equal(evaluateBundle(bundle, REF, spec).all_pct, expected);
    bundle[section].spm_index = [0, 1, 2, 3, 4];
    assert.equal(evaluateBundle(bundle, REF, spec).all_pct, expected + 20);
    delete bundle[section].spm_index;
    assert.throws(() => evaluateBundle(bundle, REF, spec), /missing spm_index/i);
    // Without re-capping (OPM thresholds), older bundles need no spm_index.
    const opm = {
      ...defaultSpecForPreset("opm", REF),
      transfer_source: "policyengine", include_housing_subsidies: true,
      pool_related_subfamilies: section === "related",
    };
    assert.doesNotThrow(() => evaluateBundle(bundle, REF, opm));
  }
});

test("PolicyEngine housing on legal families retains OPM rates and uses the source SPM allowance for CE thresholds", () => {
  // Both legal-family arrays omit ce_thresh.
  for (const [year, related, split] of [
    [2024, 10.079774771980729, 11.085513015822816],
    [2025, 9.722259894458494, 10.61533026077849],
  ]) {
    const bundle = JSON.parse(gunzipSync(readFileSync(
      new URL(`../../public/data/units_${year}.json.gz`, import.meta.url),
    )));
    for (const [pool_related_subfamilies, expected] of [[true, related], [false, split]]) {
      const result = evaluateBundle(bundle, REF, {
        ...defaultSpecForPreset("opm", REF),
        transfer_source: "policyengine",
        include_housing_subsidies: true,
        pool_related_subfamilies,
      });
      assert.equal(result.all_pct, expected);
      const spec = {
        ...defaultSpecForPreset("opm", REF),
        transfer_source: "policyengine", include_housing_subsidies: true,
        threshold_structure: "component_basket", ce_reference_share: 0.78,
        housing_tenure_split: true, geographic_adjustment: "acs_rent_index",
        equivalence_scale: "three_parameter", pool_related_subfamilies,
      };
      const options = { includeUnitResults: true };
      const adjusted = evaluateBundle(bundle, REF, spec, options);
      const without = evaluateBundle(
        bundle, REF, { ...spec, include_housing_subsidies: false }, options,
      );
      const { pe_house: subsidies } =
        pool_related_subfamilies ? bundle.related : bundle.split_related;
      const cuts = adjusted.unit_results.map(
        (unit, i) => subsidies[i] - (unit.resources - without.unit_results[i].resources),
      );
      assert.ok(cuts.every((amount) => amount > -1e-6));
      assert.ok(cuts.some((amount) => amount > 1));
    }
  }
});

test("full insurance adds equal need and benefit at every Explorer cutoff", () => {
  for (const year of REF.reference_years) {
    const bundle = unitBundle(year, {
      fips: [6, 6], nper: [4, 4], kids: [2, 2], adults: [2, 2], cash: [24000, 70000],
    });
    Object.assign(bundle.cohabiting, {
      ce_thresh: [28000, 28000], orsh_thresh: [28000, 28000], hin: [24000, 24000], hib: [24000, 24000],
    });
    const { snap, wic } = fplIncomeLimitOptions(REF, year);
    const medicaid = PUBLISHED[year].fpl_138pct_medicaid.threshold_multiplier;
    const cutoffs = [0.5, 1, Number(snap.value), medicaid, Number(wic.value), 2];
    for (const threshold_multiplier of cutoffs) {
      for (const preset of ["opm", "spm", "fpl", "hipm"]) {
        const run = (insured) => evaluateBundle(bundle, REF, {
          ...defaultSpecForPreset(preset, REF),
          threshold_multiplier,
          include_health_insurance_need: insured,
          include_health_insurance_benefit: insured,
        }, { includeUnitResults: true });
        const plain = run(false);
        const health = run(true);
        const label = `${year} ${preset} ${threshold_multiplier}`;
        plain.unit_results.forEach((before, i) => {
          const after = health.unit_results[i];
          assert.equal(after.resources - before.resources, 24000, label);
          assert.ok(Math.abs(after.threshold - before.threshold - 24000) < 1e-8, label);
          assert.equal(after.poor, before.poor, label);
        });
        for (const key of ["all_pct", "deep_50_pct", "near_200_pct", "fgt1_pct"]) {
          assert.ok(Math.abs(health[key] - plain[key]) < 1e-8, `${label} ${key}`);
        }
      }
    }
  }
});
