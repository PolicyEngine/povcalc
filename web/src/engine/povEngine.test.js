// Run with: npm test (node --test). The engine reads the browser's shipped
// reference.json, and the cases mirror tests/test_povcalc.py so the browser
// and Python engines stay in step.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import {
  defaultSpecForPreset,
  effectiveEquivalenceScale,
  evaluateBundle,
  exportRefusalNotice,
  generatePythonSnippetFromSpec,
  generateStataSnippetFromSpec,
  normalizeEquivalenceScale,
  overlayCoverageNotice,
  supportedAnchorYear,
} from "./povEngine.js";
import { headlineResult, unavailableModelNotice } from "../lib/headline.js";
import { VARIANT_PRESETS } from "../lib/variantPresets.js";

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
    ...Object.fromEntries(ZERO_COLUMNS.map((column) => [column, fill(0)])),
  };
  return { reference_year: year, related: units, cohabiting: units };
};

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

test("the scale controls show the effective scale", () => {
  // The selectors and the summary show effectiveEquivalenceScale(spec), and
  // offer the HHS scale only under the HHS structure.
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
    const bundle = unitBundle(year, {
      fips: [6], nper: [4], kids: [2], adults: [2], cash: [31234],
    });
    const result = evaluateBundle(bundle, REF, spec);
    assert.equal(result.tax_model_available, false);
    assert.equal(headlineResult(result), null);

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

for (const [preset, field, value] of [
  ["spm", "threshold_structure", "orshansky_food_multiplier"],
  ["spm", "anchor_year", 2021],
  ["spm", "geographic_adjustment", "none"],
  ["spm", "housing_tenure_split", false],
  ["spm", "equivalence_scale", "nas_two_parameter"],
  ["opm", "threshold_structure", "component_basket"],
  ["opm", "anchor_year", 2021],
  ["opm", "geographic_adjustment", "alaska_hawaii"],
  ["opm", "threshold_multiplier", 0],
  ["opm", "pool_related_subfamilies", false],
  ["spm", "pool_cohabiting_partners", false],
  ["spm", "pool_foster_children", false],
  ["opm", "pool_foster_children", true],
  ["spm", "pool_unrelated_children_under_15", false],
  ["opm", "pool_unrelated_children_under_15", true],
  ["opm", "exclude_unrelated_children_under_15", false],
  ["opm", "include_social_security", false],
  ["spm", "deduct_medical_oop", false],
  ["spm", "transfer_source", "reported_dollars_only"],
]) {
  test(`native Stata warns when ${preset} has ${field}=${value}`, () => {
    const spec = { ...defaultSpecForPreset(preset, REF), [field]: value };
    const native = generateStataSnippetFromSpec(spec, preset, 2025, REF);
    assert.equal(NATIVE_WARNING.test(native), true, "missing native warning");
    assert.ok(native.includes(`*   - ${field}=${JSON.stringify(value)}`));
  });
}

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
    assert.match(native, /^\*   - .*HHS.*guideline/im);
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
