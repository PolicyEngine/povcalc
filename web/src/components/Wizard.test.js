// Drives the real Wizard.jsx under node:test. esbuild compiles it with a small
// hook runtime in place of React and stubs the UI-kit wrappers, so a test can
// call the same handlers a mounted Wizard would. The parent handlers below
// mirror App.jsx's selectTopPreset, selectVariantPreset, setSpecBulk and
// resetWizard; the Wizard stays mounted across Back, the step pills and Reset.
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { build } from "esbuild";

import {
  HEALTH_BASE_YEAR_REASON,
  SPM_POOLING,
  aggregateHouseholdUnits,
  defaultSpecForPreset,
  evaluateBundle,
  exportRefusalNotice,
  fplIncomeLimitOptions,
  healthBaseYearNotice,
  requiresCohabitingUnit,
  withoutHealthBaseYear,
} from "../engine/povEngine.js";
import {
  CPS_ONLY_VARIANTS,
  VARIANT_PRESETS,
  ceShareLabel,
  ceShareOptions,
  withCeShare,
  YEARS,
} from "../lib/variantPresets.js";
import { transferHelp } from "../lib/modelVersions.js";

const refData = JSON.parse(
  readFileSync(
    new URL("../../public/data/reference.json", import.meta.url),
    "utf8",
  ),
);
const fixture = JSON.parse(
  readFileSync(
    new URL("../../../tests/fixtures/household_bundle.json", import.meta.url),
    "utf8",
  ),
);

// Hook slots live on a mounted instance, so each session is a fresh Wizard.
const HOOKS = `
let instance = null;
export function renderWith(target, render) {
  instance = target;
  instance.index = 0;
  try {
    return render();
  } finally {
    instance = null;
  }
}
function slot(init) {
  const i = instance.index++;
  if (!(i in instance.slots)) instance.slots[i] = init();
  return instance.slots[i];
}
export function useState(initial) {
  const s = slot(() => ({
    value: typeof initial === "function" ? initial() : initial,
  }));
  return [s.value, (next) => {
    s.value = typeof next === "function" ? next(s.value) : next;
  }];
}
export function useRef(initial) {
  return slot(() => ({ current: initial }));
}
export function useMemo(compute) {
  instance.index++;
  return compute();
}
export const Fragment = "Fragment";
export function createElement(type, props, ...children) {
  return { type, props: { ...props, children } };
}
export default { createElement, Fragment, useMemo, useRef, useState };
`;

const {
  Wizard,
  WizardSummary,
  buildScenarioQuery,
  parseScenarioQuery,
  renderWith,
  MICROCOSM_LINK_NOTICE,
} = await (async () => {
  const result = await build({
    stdin: {
      contents:
        'export { Wizard, WizardSummary, buildScenarioQuery, parseScenarioQuery, MICROCOSM_LINK_NOTICE } from "./Wizard.jsx";\n' +
        'export { renderWith } from "react";',
      resolveDir: fileURLToPath(new URL(".", import.meta.url)),
    },
    bundle: true,
    format: "esm",
    platform: "node",
    jsx: "transform",
    write: false,
    logLevel: "silent",
    plugins: [{
      name: "stubs",
      setup(b) {
        b.onResolve({ filter: /^react$/ }, () => ({
          path: "react", namespace: "stub",
        }));
        b.onResolve({ filter: /(InfoTip|PeSelect)\.jsx$/ }, (a) => ({
          path: a.path, namespace: "stub",
        }));
        b.onLoad({ filter: /.*/, namespace: "stub" }, (a) => ({
          loader: "js",
          contents: a.path === "react"
            ? HOOKS
            : "export const InfoTip = () => null;\n" +
              "export const PeSelect = () => null;",
        }));
      },
    }],
  });
  const code = Buffer.from(result.outputFiles[0].text).toString("base64");
  return import(`data:text/javascript;base64,${code}`);
})();

function text(node) {
  if (node == null || typeof node === "boolean") return "";
  if (typeof node !== "object") return String(node);
  if (Array.isArray(node)) return node.map(text).join("");
  return text(node.props?.children);
}

function find(node, match, out = []) {
  if (node == null || typeof node !== "object") return out;
  if (Array.isArray(node)) {
    for (const child of node) find(child, match, out);
    return out;
  }
  if (match(node)) out.push(node);
  return find(node.props?.children, match, out);
}

const variantPresets = {
  opm_copy: {
    label: "OPM copy",
    apply: (ref) => defaultSpecForPreset("opm", ref),
  },
};

const VERSIONS = {
  policyengine_us: "9.8.7-wizard",
  policyengine_us_build: { version: "9.8.7-wizard", take_up: "reported" },
};

function guidedSession(versions = VERSIONS) {
  const app = {
    spec: defaultSpecForPreset("spm", refData),
    activePreset: "spm",
    variantSelect: "",
    step: 0,
  };
  const mounted = { slots: [] };
  const setSpec = (next) => {
    app.spec = typeof next === "function" ? next(app.spec) : next;
  };
  const props = () => ({
    step: app.step,
    setStep: (s) => {
      app.step = s;
    },
    dataset: "cps",
    householdOptionLive: true,
    spec: app.spec,
    activePreset: app.activePreset,
    variantSelect: app.variantSelect,
    variantPresets,
    years: refData.reference_years,
    year: 2025,
    refData,
    versions,
    selectTopPreset: (preset) => {
      app.variantSelect = "";
      app.activePreset = preset;
      setSpec(defaultSpecForPreset(preset, refData));
    },
    selectVariantPreset: (key) => {
      app.variantSelect = key;
      app.activePreset = null;
      setSpec(variantPresets[key].apply(refData));
    },
    updateToggle: () => {},
    setSpecBulk: (updater) => {
      app.variantSelect = "";
      app.activePreset = null;
      setSpec((prev) => {
        const next = withoutHealthBaseYear(
          typeof updater === "function" ? updater(prev) : updater,
        );
        if (requiresCohabitingUnit(next)) Object.assign(next, SPM_POOLING);
        return next;
      });
    },
    onReset: () => {
      app.variantSelect = "";
      app.activePreset = "spm";
      setSpec(defaultSpecForPreset("spm", refData));
      app.step = 0;
    },
    canReset: true,
    onDone: () => {},
  });
  const render = () => renderWith(mounted, () => Wizard(props()));
  return {
    app,
    render,
    // A string clicks the one card or button with that title or text; an
    // object picks a research variant from the select.
    act(step) {
      const tree = render();
      if (typeof step === "object") {
        const [select] = find(tree, (n) => n.props?.id === "wiz-variant-select");
        select.props.onValueChange(step.variant);
        return;
      }
      const hits = find(tree, (n) =>
        (n.props?.title === step && typeof n.props.onClick === "function") ||
        (n.type === "button" && text(n.props.children).trim() === step),
      );
      assert.equal(hits.length, 1, `one control labelled ${step}`);
      hits[0].props.onClick();
    },
  };
}

function specAfter(steps) {
  const session = guidedSession();
  for (const step of steps) session.act(step);
  return session.app.spec;
}

const OPM = "Official Poverty Measure (OPM)";
const HIPM = "Health-Inclusive Poverty (HIPM)";
const NEXT = "Next →";
const BACK = "← Back";
const RESET = "Reset";
const LEGAL = "Legal family only (OPM)";
const HOUSEHOLD = "Whole household";
const EXTENDED = "Extended sharing unit (SPM)";
const HEALTH = "Health-inclusive accounting (HIPM)";

for (const unit of [HOUSEHOLD, EXTENDED]) {
  test(`a new preset starts from its own defaults (${unit})`, () => {
    const fresh = specAfter([OPM, NEXT, unit]);
    for (const leave of [BACK, RESET]) {
      const spec = specAfter([NEXT, LEGAL, leave, OPM, NEXT, unit]);
      assert.deepEqual(spec, fresh, `${leave} then OPM`);
    }
  });
}

test("a research variant starts from its own defaults", () => {
  const variant = { variant: "opm_copy" };
  const fresh = specAfter([variant, NEXT, HOUSEHOLD]);
  const spec = specAfter([NEXT, LEGAL, BACK, variant, NEXT, HOUSEHOLD]);
  assert.deepEqual(spec, fresh);
});

test("a new preset forgets the MOOP setting saved under the last one", () => {
  const fresh = specAfter([HIPM, "4. Expenses", HEALTH]);
  assert.equal(fresh.deduct_medical_oop, true);
  const spec = specAfter([
    OPM, "4. Expenses", HEALTH, "1. Start", HIPM, "4. Expenses", HEALTH,
  ]);
  assert.deepEqual(spec, fresh);
});

test("widening the unit within one preset restores its flags", () => {
  const spm = defaultSpecForPreset("spm", refData);
  const spec = specAfter([NEXT, LEGAL, HOUSEHOLD]);
  for (const key of [
    "transfer_source",
    "include_housing_subsidies",
    "include_school_lunch",
    "include_wic",
    "include_broadband_subsidies",
    "deduct_work_and_childcare",
    "deduct_child_support_paid",
  ]) {
    assert.equal(spec[key], spm[key], key);
  }
});

// App.jsx parses links with these same presets.
const parseLink = (query, ref = refData) =>
  parseScenarioQuery(query, ref, VARIANT_PRESETS, CPS_ONLY_VARIANTS);
const ANCHOR_NOTICE = /threshold tables for base years 2018–2025 only/;
const anchoredRate = (spec) => {
  const result = evaluateBundle(fixture.bundle, refData, spec);
  assert.notEqual(result.anchor_year_available, false);
  return result.all_pct;
};

test("the Wizard explains both CE baskets, local rents and Census's subsidy cap", () => {
  const session = guidedSession();
  const tip = (title) => find(session.render(), (n) => n.props?.title === title)[0].props;
  session.app.step = 2;
  const subsidy = tip("Housing subsidies").method;
  assert.match(subsidy, /estimates the tenant's payment/);
  assert.match(subsidy, /A base year changes only the threshold/);
  session.app.step = 4;
  const basket = tip("BLS Consumer Expenditure (CE) basket").concept;
  assert.match(basket, /five years of Consumer Expenditure/);
  assert.match(basket, /revised 2019 thresholds.*FCSUti/);
  assert.match(basket, /first published for 2018 and 2019.*\(FCSU\).*telephone in utilities and no internet/);
  const geography = tip("Geographic cost-of-living adjustment").method;
  assert.match(geography, /housing shares Census used/);
});

test("the Wizard's transfer help is the shared text, without survey field names", () => {
  const session = guidedSession();
  session.app.step = 2;
  const help = transferHelp(VERSIONS);
  const [tip] = find(session.render(), (n) => n.props?.title === help.title);
  assert.match(tip.props.method, /version 9\.8\.7-wizard,/);
  assert.equal(tip.props.concept, help.concept);
  assert.equal(tip.props.method, help.method);
  assert.doesNotMatch(help.concept + help.method, /SPM_|[A-Z]VAL\b|<code>/);
});

test("the Wizard's transfer choice, help, note and summary read one take-up setting", () => {
  for (const [take_up, own, other] of [
    ["reported", /reported take-up/, /full take-up|everyone eligible/],
    ["full", /full take-up/, /reported take-up|benefits families report/],
  ]) {
    const versions = {
      ...VERSIONS,
      policyengine_us_build: { ...VERSIONS.policyengine_us_build, take_up },
    };
    const session = guidedSession(versions);
    session.app.step = 2;
    session.app.spec = { ...session.app.spec, transfer_source: "policyengine" };
    const tree = session.render();
    const [tip] = find(tree, (n) => n.props?.title === "Where benefit amounts come from");
    const [note] = find(tree, (n) => n.props?.className === "wiz-note" && /SNAP, SSI/.test(text(n)));
    const summary = renderWith({ slots: [] }, () => WizardSummary({
      spec: session.app.spec, activePreset: "spm", variantPresets, refData, versions,
    }));
    assert.match(tip.props.method, own);
    for (const shown of [tip.props.method, text(tree), text(note), text(summary)]) {
      assert.doesNotMatch(shown, other);
    }
    assert.match(text(tree), own);
    assert.match(text(summary), own);
    const rule = take_up === "reported"
      ? "starts from the benefits families report and checks who is eligible"
      : "counts everyone eligible as taking part";
    assert.ok(tip.props.method.includes(rule));
    // Builds with full take-up calculated all SSI and left out Summer EBT.
    const kept = take_up === "reported"
      ? "Some SSI, cash aid and Summer EBT, and all other benefits,"
      : "Housing, energy and internet help";
    assert.ok(tip.props.method.includes(`${kept} start from their survey values.`));
    assert.ok(text(note).includes(
      `(2024–2025), which ${rule}. ${kept} start from their CPS ASEC values.`,
    ));
  }
});

test("the Wizard offers whole shares from 78% to 83% and defaults to Census", () => {
  const session = guidedSession();
  session.app.step = 4;
  const tree = session.render();
  const [select] = find(tree, (n) => n.props?.ariaLabel === "Share of median spending");
  const { value, options } = select.props;
  assert.equal(value, "census");
  assert.equal(options[0].label, "As published by Census");
  assert.deepEqual(
    options.slice(1).map((o) => Number(o.value)),
    [0.78, 0.79, 0.8, 0.81, 0.82, 0.83],
  );
  assert.deepEqual(
    options.filter((o) => o.label.includes("BLS")),
    [{ value: "0.82", label: "82% (BLS share)" }],
  );
  for (const { value } of [...options.slice(1), { value: "0.80" }]) {
    const parsed = parseLink(`?ce_reference_share=${value}`);
    assert.equal(parsed.spec.ce_reference_share, Number(value), value);
    assert.equal(parsed.notice, null, value);
  }
});

test("the Wizard has no individual CE basket switches", () => {
  const session = guidedSession();
  session.app.step = 4;
  const chips = find(session.render(), (n) => typeof n.props?.selected === "boolean");
  const labels = chips.map(text);
  assert.ok(labels.includes("Housing tenure split"));
  for (const label of ["Clothing", "Telephone", "Internet", "In-kind in CE"]) {
    assert.ok(!labels.includes(label), label);
  }
  for (const [name, variant] of Object.entries(VARIANT_PRESETS)) {
    const spec = variant.apply(refData);
    assert.ok(!("ce_include_clothing" in spec), name);
    assert.ok(!("ce_include_telephone" in spec), name);
  }
});

test("edits to published CE variants link by name and keep the edits", () => {
  for (const variant of [
    "spm_ce_cash_only",
    "spm_ce_no_internet",
  ]) {
    const base = parseLink(`?variant=${variant}`);
    assert.equal(base.variantSelect, variant);
    const summary = JSON.parse(readFileSync(
      new URL("../../public/data/summary.json", import.meta.url), "utf8",
    ));
    const session = guidedSession();
    session.app.spec = base.spec;
    session.app.step = 4;
    for (const share of ["0.83", "0.82"]) {
      const [control] = find(session.render(), (n) => n.props?.ariaLabel === "Share of median spending");
      control.props.onValueChange(share);
      assert.equal(session.app.spec.ce_reference_share, Number(share));
      assert.equal(session.app.spec.harmonize_ce_methodology, true);
    }
    // The new percentage control explicitly selects the corrected method.
    const corrected = parseLink(buildScenarioQuery(session.app.spec, null, "", 2025, refData));
    assert.deepEqual(corrected.spec, session.app.spec);
    assert.equal(anchoredRate(corrected.spec), anchoredRate(base.spec));
    assert.deepEqual(withCeShare(corrected.spec, "census", refData), defaultSpecForPreset("spm", refData));
    // Older links could also reverse just the share with harmonization off.
    for (const year of [2024, 2025]) {
      const edited = { ...base.spec, ce_reference_share: 0.83 };
      const restored = { ...edited, ce_reference_share: base.spec.ce_reference_share };
      const link = buildScenarioQuery(restored, null, "", year, refData);
      for (const query of [link, link + "&custom=true"]) {
        const opened = parseLink(query);
        assert.deepEqual(opened.spec, base.spec);
        assert.equal(opened.variantSelect, variant);
        assert.equal(summary.presets[opened.year][opened.variantSelect].all_pct,
          summary.presets[year][variant].all_pct);
      }
    }
    const spec = { ...base.spec, ce_reference_share: 0.83, include_snap: false };
    const query = buildScenarioQuery(spec, null, "", 2025, refData);
    assert.equal(new URLSearchParams(query).get("variant"), variant);
    assert.doesNotMatch(query, /ce_include_/);
    const parsed = parseLink(query);
    assert.equal(parsed.notice, null);
    assert.equal(parsed.variantSelect, "");
    assert.deepEqual(parsed.spec, spec);
  }
});

test("a link's unsupported base year opens with a notice, not a crash", () => {
  const parse = parseLink;
  const evaluate = anchoredRate;
  const notice = ANCHOR_NOTICE;

  const household = parse("?pool_household=true&anchor_year=2026");
  assert.equal(household.spec.pool_household, true);
  assert.equal(household.spec.anchor_year, null);
  assert.match(household.notice, notice);
  assert.ok(Number.isFinite(evaluate(household.spec)));

  for (const raw of ["2026", "2017", "1", "2019.5", "abc", ""]) {
    const parsed = parse(`?anchor_year=${raw}`);
    assert.equal(parsed.spec.anchor_year, null, raw);
    assert.equal(parsed.activePreset, "spm", raw);
    assert.match(parsed.notice, notice, raw);
    assert.ok(Number.isFinite(evaluate(parsed.spec)), raw);
  }

  for (const year of refData.reference_years) {
    const parsed = parse(`?pool_household=true&anchor_year=${year}`);
    assert.equal(parsed.spec.anchor_year, year);
    assert.equal(parsed.notice, null);
    assert.ok(Number.isFinite(evaluate(parsed.spec)), String(year));
  }
  const cleared = parse("?pool_household=true&anchor_year=null");
  assert.equal(cleared.spec.anchor_year, null);
  assert.equal(cleared.notice, null);
});

test("a link drops an invalid threshold multiplier with a notice", () => {
  for (const named of [
    "",
    "preset=fpl&",
    "variant=spm_deep_50pct&",
    "variant=spm_deep_50pct&pool_household=true&",
  ]) {
    const base = parseLink(`?${named}year=2025`);
    const kept = `kept ${Math.round(base.spec.threshold_multiplier * 100)}%`;
    for (const raw of [
      "-1",
      "Infinity",
      "-Infinity",
      "NaN",
      "1e999",
      "abc",
      "",
      "%20",
    ]) {
      const link = `?${named}year=2025&threshold_multiplier=${raw}`;
      const { notice, ...parsed } = parseLink(link);
      assert.deepEqual({ notice: null, ...parsed }, base, link);
      assert.match(notice, /ignored this link's threshold multiplier/, link);
      assert.ok(notice.includes(kept), `${link}: ${notice}`);
      if (!decodeURIComponent(raw).trim()) {
        assert.ok(notice.includes("(blank)"), `${link}: ${notice}`);
      }
    }
  }

  const both = parseLink("?anchor_year=2026&threshold_multiplier=-1");
  assert.match(both.notice, ANCHOR_NOTICE);
  assert.match(both.notice, /ignored this link's threshold multiplier/);

  // Other numeric fields keep their default when a link leaves them blank.
  assert.equal(parseLink("?other_needs_multiplier=&nas_child_weight="), null);
  const blanks = parseLink(
    "?year=2025&other_needs_multiplier=&nas_child_weight=%20&nas_economy_scale=",
  );
  const spm = defaultSpecForPreset("spm", refData);
  for (const field of [
    "other_needs_multiplier",
    "nas_child_weight",
    "nas_economy_scale",
  ]) {
    assert.equal(blanks.spec[field], spm[field], field);
    assert.notEqual(spm[field], 0, field);
  }

  for (const threshold_multiplier of [0, 2]) {
    const parsed = parseLink(`?threshold_multiplier=${threshold_multiplier}`);
    assert.equal(parsed.spec.threshold_multiplier, threshold_multiplier);
    assert.equal(parsed.notice, null);
  }
});

test("an anchored variant's link checks the base year too", () => {
  const anchored = Object.keys(VARIANT_PRESETS).filter(
    (key) => VARIANT_PRESETS[key].apply(refData).anchor_year !== null,
  );
  assert.deepEqual(anchored, [
    "opm_plus",
    "spm_anchored_2019_cpi_u",
    "spm_anchored_2019_pce",
    "spm_anchored_cpi_u",
    "spm_anchored_pce",
  ]);
  for (const variant of anchored) {
    // The variant's own base year is a number, not null.
    const own = VARIANT_PRESETS[variant].apply(refData).anchor_year;
    const link = `?variant=${variant}&pool_household=true&anchor_year=`;
    for (const raw of ["2026", "2017", "1"]) {
      const parsed = parseLink(link + raw);
      assert.equal(parsed.spec.pool_household, true, link + raw);
      assert.equal(parsed.spec.anchor_year, own, link + raw);
      assert.match(parsed.notice, ANCHOR_NOTICE, link + raw);
      assert.ok(Number.isFinite(anchoredRate(parsed.spec)), link + raw);
    }
    const moved = parseLink(`${link}2024`);
    assert.equal(moved.spec.anchor_year, 2024, variant);
    assert.equal(moved.notice, null, variant);
    assert.ok(Number.isFinite(anchoredRate(moved.spec)), variant);
    // The variant names its base year, so a cleared one keeps it.
    const cleared = parseLink(`${link}null`);
    assert.equal(cleared.spec.anchor_year, own, variant);
    assert.equal(cleared.notice, null, variant);
  }
});

// Every link that names a top-level preset or research variant.
const NAMED_LINKS = [
  ...["opm", "spm", "fpl", "hipm"].map((p) => [`preset=${p}`, p]),
  ...Object.keys(VARIANT_PRESETS).map((v) => [`variant=${v}`, v]),
];

const POOLING_FIELD_LABELS = {
  pool_cohabiting_partners: /cohabiting partners/i,
  pool_foster_children: /foster children/i,
  pool_unrelated_children_under_15: /unrelated children under 15/i,
};

const poolingFlags = (pool) => ({
  pool_cohabiting_partners: pool,
  pool_foster_children: pool,
  pool_unrelated_children_under_15: pool,
  exclude_unrelated_children_under_15: !pool,
});

// The legal family as the page wrote it on Microcosm US, which leaves out
// tax_model and transfer_source.
const MICROCOSM_LEGAL_FAMILY =
  "?pool_cohabiting_partners=false&pool_foster_children=false" +
  "&pool_unrelated_children_under_15=false&exclude_unrelated_children_under_15=true" +
  "&include_housing_subsidies=false&include_school_lunch=false&include_wic=false" +
  "&include_broadband_subsidies=false&deduct_work_and_childcare=false" +
  "&deduct_child_support_paid=false";

test("a bare Microcosm link opens the CPS ASEC SPM and says so", () => {
  const parsed = parseLink("?dataset=microcosm");
  assert.equal(parsed.dataset, "cps");
  assert.equal(parsed.year, 2025);
  assert.equal(parsed.activePreset, "spm");
  assert.equal(parsed.variantSelect, "");
  assert.deepEqual(parsed.spec, defaultSpecForPreset("spm", refData));
  assert.equal(parsed.notice, MICROCOSM_LINK_NOTICE);
});

test("a Microcosm link opens on CPS ASEC as the same link would, and says so", () => {
  const queries = [
    "?year=2024",
    "?year=2024&breakdown=age&tab=decompose&decomp=waterfall",
    // The old page's Inflation and Decompose selects wrote any CPS year.
    "?year=2020&tab=inflation",
    "?preset=opm&year=2019",
    ...NAMED_LINKS.flatMap(([q]) => [`?${q}`, `?${q}&year=2024`]),
    "?include_snap=false&year=2024",
    "?pool_household=true",
    "?pool_related_subfamilies=false",
    "?preset=opm&anchor_year=2026",
    "?variant=spm_taxsim&ce_years=3",
    MICROCOSM_LEGAL_FAMILY,
  ];
  for (const query of queries) {
    const cps = parseLink(query);
    const { notice, ...microcosm } = parseLink(
      `?dataset=microcosm&${query.slice(1)}`,
    );
    const { notice: cpsNotice, ...rest } = cps;
    assert.deepEqual(microcosm, rest, query);
    assert.equal(
      notice,
      [MICROCOSM_LINK_NOTICE, cpsNotice].filter(Boolean).join(" "),
      query,
    );
  }
  // Only the value the page wrote for Microcosm gets the notice.
  for (const value of ["cps", ""]) {
    assert.equal(parseLink(`?dataset=${value}&preset=opm`).notice, null, value);
  }
  assert.doesNotMatch(
    parseLink("?dataset=junk&preset=opm").notice,
    /Microcosm/,
  );
});

const customLink = (spec) =>
  `?${buildScenarioQuery(spec, null, "", 2025, refData)}`;

// The household fixture's cohabiting, related and split units give the same
// rates, so a rate check here could not see a wrong unit. These tests pin
// the opened spec; test_shared_link_sharing_units_match_cps_evaluation in
// tests/test_engine_invariants.py checks, on a frame whose units differ,
// that each opened spec keeps the rate its link showed.

const spmPoolingSpec = defaultSpecForPreset("spm", refData);
const opmPoolingSpec = defaultSpecForPreset("opm", refData);
const spmDeductions = {
  ...spmPoolingSpec,
  transfer_source: "reported_dollars_only",
  ...poolingFlags(false),
};
const partialOpm = {
  ...opmPoolingSpec,
  pool_cohabiting_partners: true,
  pool_related_subfamilies: false,
};
const singleFlagOpm = (field) => ({
  ...opmPoolingSpec,
  [field]: true,
  exclude_unrelated_children_under_15: false,
});
// The reasons run up to "so povcalc", so a test reads the whole cause:
// what needs the unit, and what the unit pools and counts.
const SPM_UNIT =
  "the full SPM sharing unit, which pools cohabiting partners, foster " +
  "children, unrelated children under 15 and related subfamilies and counts " +
  "everyone in it, so povcalc ";
const needsReason = (needs, verb) =>
  new RegExp(`^${needs} ${verb} ${SPM_UNIT}`);
const FLAG_REASON = new RegExp(
  "^The Explorer pools cohabiting partners, foster children and unrelated " +
    "children under 15 together, in the full SPM sharing unit, which pools " +
    "related subfamilies too and counts everyone in it, so povcalc ",
);
const SPM_REASON = needsReason(
  "Counting Census-reported in-kind benefits, deducting work and childcare " +
    "expenses and deducting child support paid",
  "need",
);
const UNPOOLED_REASON = new RegExp(
  "^Without pooling cohabiting partners, foster children or unrelated " +
    "children under 15, the Explorer counts only people in the official " +
    "poverty universe, so povcalc ",
);

// Each case: the link, the spec it opens with, the notice's reason, and
// what the notice must say povcalc did.
for (const [link, expected, reason, did] of [
  // On SPM, its deductions and Census in-kind benefits keep the full unit.
  ...Object.values(POOLING_FIELD_LABELS).map((label, i) => [
    `?${Object.keys(POOLING_FIELD_LABELS)[i]}=false`,
    spmPoolingSpec,
    SPM_REASON,
    [new RegExp(`so povcalc pooled ${label.source}\\.$`, "i")],
  ]),
  [
    "?exclude_unrelated_children_under_15=true",
    spmPoolingSpec,
    SPM_REASON,
    [/so povcalc counted unrelated children under 15\.$/],
  ],
  // On OPM, one pooled group pools them all, with related subfamilies.
  [
    customLink(partialOpm),
    { ...opmPoolingSpec, ...SPM_POOLING },
    FLAG_REASON,
    [/so povcalc pooled foster children, unrelated children under 15 and related subfamilies, and counted unrelated children under 15\.$/],
  ],
  ...[
    ["pool_foster_children", /so povcalc pooled cohabiting partners and unrelated children under 15\.$/],
    ["pool_unrelated_children_under_15", /so povcalc pooled cohabiting partners and foster children\.$/],
  ].map(([field, did]) => [
    customLink(singleFlagOpm(field)),
    { ...opmPoolingSpec, ...SPM_POOLING },
    FLAG_REASON,
    [did],
  ]),
  // Unpooled SPM resources with deductions still need the full unit.
  [
    customLink(spmDeductions) +
      "&deduct_work_and_childcare=true&deduct_child_support_paid=true",
    { ...spmDeductions, ...SPM_POOLING },
    needsReason(
      "Deducting work and childcare expenses and deducting child support paid",
      "need",
    ),
    [/so povcalc pooled cohabiting partners, foster children and unrelated children under 15, and counted unrelated children under 15\.$/],
  ],
  // One cause names itself alone.
  [
    customLink({ ...spmDeductions, deduct_work_and_childcare: false }),
    { ...spmDeductions, ...SPM_POOLING, deduct_work_and_childcare: false },
    needsReason("Deducting child support paid", "needs"),
    [/so povcalc pooled cohabiting partners, foster children and unrelated children under 15, and counted unrelated children under 15\.$/],
  ],
  // A link without a transfer_source, as the page once wrote on Microcosm,
  // opens with SPM's Census in-kind benefits, which need the full unit.
  [
    MICROCOSM_LEGAL_FAMILY,
    {
      ...spmPoolingSpec,
      include_housing_subsidies: false,
      include_school_lunch: false,
      include_wic: false,
      include_broadband_subsidies: false,
      deduct_work_and_childcare: false,
      deduct_child_support_paid: false,
    },
    needsReason("Counting Census-reported in-kind benefits", "needs"),
    [/so povcalc pooled cohabiting partners, foster children and unrelated children under 15, and counted unrelated children under 15\.$/],
  ],
  // Without pooling, the official universe leaves them out.
  ...[true, false].map((pool_related_subfamilies) => [
    customLink({
      ...opmPoolingSpec,
      pool_related_subfamilies,
      exclude_unrelated_children_under_15: false,
    }),
    { ...opmPoolingSpec, pool_related_subfamilies },
    UNPOOLED_REASON,
    [/so povcalc left unrelated children under 15 out of the poverty count\.$/],
  ]),
]) {
  test(`a CPS link opens with the sharing unit it computes (${link})`, () => {
    const parsed = parseLink(link);
    assert.deepEqual(parsed.spec, expected, link);
    assert.match(parsed.notice, /^[^.]+, so povcalc /, link);
    assert.match(parsed.notice, reason, link);
    for (const pattern of did) assert.match(parsed.notice, pattern, link);
    assert.equal(exportRefusalNotice(parsed.spec, parsed.year, refData), null);
  });
}

test("the sharing notice reads in full", () => {
  assert.equal(
    parseLink("?pool_foster_children=false").notice,
    "Counting Census-reported in-kind benefits, deducting work and childcare " +
      "expenses and deducting child support paid need the full SPM sharing " +
      "unit, which pools cohabiting partners, foster children, unrelated " +
      "children under 15 and related subfamilies and counts everyone in it, " +
      "so povcalc pooled foster children.",
  );
  assert.equal(
    parseLink(customLink(partialOpm)).notice,
    "The Explorer pools cohabiting partners, foster children and unrelated " +
      "children under 15 together, in the full SPM sharing unit, which pools " +
      "related subfamilies too and counts everyone in it, so povcalc pooled " +
      "foster children, unrelated children under 15 and related subfamilies, " +
      "and counted unrelated children under 15.",
  );
  assert.equal(
    parseLink(
      customLink({ ...opmPoolingSpec, exclude_unrelated_children_under_15: false }),
    ).notice,
    "Without pooling cohabiting partners, foster children or unrelated " +
      "children under 15, the Explorer counts only people in the official " +
      "poverty universe, so povcalc left unrelated children under 15 out of " +
      "the poverty count.",
  );
});

test("named links ignore conflicting fields without a notice", () => {
  for (const named of [
    "preset=opm&pool_cohabiting_partners=true",
    "preset=opm&pool_related_subfamilies=false",
    "preset=spm&pool_related_subfamilies=false",
    "variant=spm_no_moop&pool_foster_children=false",
    "preset=hipm&exclude_unrelated_children_under_15=true",
    "variant=spm_no_moop&preset=opm",
  ]) {
    const base = parseLink(`?${named.split("&")[0]}`);
    assert.deepEqual(parseLink(`?${named}`), base, named);
    assert.equal(base.notice, null, named);
  }
});

test("a consistent exclusion flag and household pooling keep their link behavior", () => {
  const exclusion = "?exclude_unrelated_children_under_15=false";
  const parsed = parseLink(exclusion);
  assert.deepEqual(parsed.spec, spmPoolingSpec);
  assert.equal(parsed.notice, null);

  const household = parseLink("?pool_household=true");
  assert.deepEqual(
    parseLink("?pool_household=true&pool_foster_children=false"),
    household,
  );
  assert.equal(household.notice, null);
});

test("a sharing-unit notice joins an anchor-year notice", () => {
  const parsed = parseLink("?pool_foster_children=false&anchor_year=2026");
  assert.match(parsed.notice, ANCHOR_NOTICE);
  assert.match(parsed.notice, /foster children/i);
});

test("the page's preset, variant and sharing-control links round trip silently", () => {
  for (const [, key] of NAMED_LINKS) {
    const variant = VARIANT_PRESETS[key];
    const base = variant?.apply(refData) ?? defaultSpecForPreset(key, refData);
    const pool = !base.pool_cohabiting_partners;
    // The controls clear deductions and switch off SPM-only transfers when
    // turning sharing off. Turning it on also pools related subfamilies.
    const toggled = {
      ...base,
      ...poolingFlags(pool),
      ...(pool
        ? { pool_related_subfamilies: true }
        : {
            transfer_source: base.transfer_source === "reported_receipt"
              ? "reported_dollars_only"
              : base.transfer_source,
            include_housing_subsidies: false,
            include_school_lunch: false,
            include_wic: false,
            include_broadband_subsidies: false,
            deduct_work_and_childcare: false,
            deduct_child_support_paid: false,
          }),
    };
    for (const [spec, preset, namedVariant] of [
      [base, variant ? null : key, variant ? key : ""],
      [toggled, null, ""],
    ]) {
      // The default SPM needs a non-default year to write a query at all.
      const query = buildScenarioQuery(spec, preset, namedVariant, 2024, refData);
      const parsed = parseLink(query);
      assert.equal(parsed.year, 2024, query);
      assert.equal(parsed.notice, null, query);
      assert.deepEqual(parsed.spec, spec, query);
      assert.equal(exportRefusalNotice(parsed.spec, parsed.year, refData), null);
    }
  }
});

test("a preset or variant link with an unsupported base year says so", () => {
  for (const [named, key] of NAMED_LINKS) {
    const own = (VARIANT_PRESETS[key]?.apply ?? ((ref) =>
      defaultSpecForPreset(key, ref)))(refData).anchor_year;
    for (const pool of ["", "&pool_household=true"]) {
      const without = parseLink(`?${named}${pool}`);
      for (const raw of ["2026", "2017", "1"]) {
        const link = `?${named}${pool}&anchor_year=${raw}`;
        const parsed = parseLink(link);
        assert.match(parsed.notice ?? "", ANCHOR_NOTICE, link);
        // The link opens as if it had no base year: the preset or variant,
        // with its own base year.
        const { notice: _notice, ...opened } = parsed;
        const { notice: _none, ...plain } = without;
        assert.deepEqual(opened, plain, link);
        assert.equal(parsed.spec.anchor_year, own, link);
        assert.equal(parsed.spec.pool_household, Boolean(pool), link);
        if (!pool) {
          assert.equal(parsed.variantSelect, key in VARIANT_PRESETS ? key : "");
          assert.equal(parsed.activePreset, key in VARIANT_PRESETS ? null : key);
        }
        if (own !== null || !(key in VARIANT_PRESETS)) {
          assert.ok(Number.isFinite(anchoredRate(parsed.spec)), link);
        }
      }
    }
  }
});

test("a named anchored variant keeps its base year when a link clears it", () => {
  const variant = "spm_anchored_2019_cpi_u";
  const own = VARIANT_PRESETS[variant].apply(refData);
  assert.equal(own.anchor_year, 2019);
  const pooled = parseLink(`?variant=${variant}&pool_household=true`);
  for (const raw of ["null", "", "0"]) {
    const link = `?variant=${variant}&pool_household=true&anchor_year=${raw}`;
    const parsed = parseLink(link);
    assert.equal(parsed.spec.anchor_year, 2019, link);
    assert.deepEqual(parsed.spec, pooled.spec, link);
    // "null" is how links clear a base year; "" and "0" name no base year.
    if (raw === "null") assert.equal(parsed.notice, null, link);
    else assert.match(parsed.notice, ANCHOR_NOTICE, link);
  }
  // The anchored rate, not the unanchored one.
  const parsed = parseLink(
    `?variant=${variant}&pool_household=true&anchor_year=null`,
  );
  const unanchored = { ...parsed.spec, anchor_year: null };
  assert.notEqual(anchoredRate(parsed.spec), anchoredRate(unanchored));

  // Without a named anchored variant, "null" still leaves the thresholds
  // unanchored.
  for (const named of ["", "preset=opm&", "variant=spm_no_moop&"]) {
    const link = `?${named}pool_household=true&anchor_year=null`;
    const cleared = parseLink(link);
    assert.equal(cleared.spec.anchor_year, null, link);
    assert.equal(cleared.notice, null, link);
  }
});

// CE threshold choices in links, with the synthetic ratio file
// tests/test_ce_choices.py writes.
const ceRef = {
  ...refData,
  ce_choice_ratios: JSON.parse(
    readFileSync(
      new URL("../../../tests/fixtures/ce_choices_bundle.json", import.meta.url),
      "utf8",
    ),
  ).refData.ce_choice_ratios,
};
const parseCe = (query, live = true, ref = ceRef) =>
  parseScenarioQuery(query, ref, VARIANT_PRESETS, CPS_ONLY_VARIANTS, {
    ceLive: live,
  });
const CE_SPM = defaultSpecForPreset("spm", ceRef);

test("a link's CE choices survive a round trip through the page's link", () => {
  for (const query of [
    "ce_years=3&ce_band=40_60",
    "ce_lag=2&ce_price_index=cpi_u&ce_sample=all_units",
    "ce_tenure=own_band&include_snap=false",
  ]) {
    const parsed = parseCe(`?${query}`);
    assert.equal(parsed.notice, null, query);
    assert.equal(parsed.activePreset, null, query);
    for (const [key, value] of new URLSearchParams(query)) {
      assert.equal(String(parsed.spec[key]), value, key);
    }
    assert.equal(typeof parsed.spec.ce_years, "number");
    assert.equal(typeof parsed.spec.ce_lag, "number");
    const link = buildScenarioQuery(
      parsed.spec, parsed.activePreset, parsed.variantSelect, 2025, ceRef,
    );
    assert.deepEqual(parseCe(`?${link}`).spec, parsed.spec, query);
  }
});

test("a named link with CE choices opens as a custom measure", () => {
  const parsed = parseCe("?variant=spm_no_geoadj&ce_years=3");
  const variant = VARIANT_PRESETS.spm_no_geoadj.apply(ceRef);
  assert.deepEqual(parsed.spec, { ...variant, ce_years: 3 });
  assert.equal(parsed.variantSelect, "");
  assert.equal(parsed.activePreset, null);
  assert.equal(parsed.notice, null);
  const link = buildScenarioQuery(parsed.spec, null, "", 2025, ceRef);
  assert.match(link, /ce_years=3/);
  assert.deepEqual(parseCe(`?${link}`).spec, parsed.spec);
  // BLS's own choice leaves the preset as it was.
  const same = parseCe("?preset=spm&ce_years=5");
  assert.equal(same.activePreset, "spm");
  assert.equal(same.notice, null);
});

test("a named link's CE choices keep the link's base year and fields", () => {
  // CE choices turn the SPM preset into a custom measure, so the link reads
  // as it would without preset=spm: the 2019 base year stays, and the
  // engine refuses choices measured from BLS's current method there.
  const named = parseCe("?preset=spm&anchor_year=2019&ce_years=3");
  assert.deepEqual(named, parseCe("?anchor_year=2019&ce_years=3"));
  assert.equal(named.spec.anchor_year, 2019);
  assert.equal(named.spec.ce_years, 3);
  assert.equal(named.activePreset, null);
  assert.equal(named.notice, null);
  const link = new URLSearchParams(
    buildScenarioQuery(named.spec, named.activePreset, named.variantSelect, 2025, ceRef),
  );
  assert.equal(link.get("anchor_year"), "2019");
  assert.equal(link.get("ce_years"), "3");
  const refused = evaluateBundle(fixture.bundle, ceRef, named.spec);
  assert.equal(refused.ce_choices_available, false);
  assert.match(refused.ce_choices_notice, /\b2019\b/);
  assert.match(refused.ce_choices_notice, /\b2020\b/);

  // A 2021 base year stays too, and the choices apply to it.
  for (const name of [
    "preset=spm",
    "variant=spm_no_geoadj",
    "variant=spm_anchored_2019_cpi_u",
  ]) {
    const query = `?${name}&anchor_year=2021&ce_years=3`;
    const parsed = parseCe(query);
    assert.equal(parsed.spec.anchor_year, 2021, query);
    assert.equal(parsed.spec.ce_years, 3, query);
    assert.equal(parsed.activePreset, null, query);
    assert.equal(parsed.variantSelect, "", query);
    assert.equal(parsed.notice, null, query);
    const result = evaluateBundle(fixture.bundle, ceRef, parsed.spec);
    assert.notEqual(result.ce_choices_available, false, query);
    assert.ok(Number.isFinite(result.all_pct), query);
  }
  assert.deepEqual(
    parseCe("?preset=spm&anchor_year=2021&ce_years=3"),
    parseCe("?anchor_year=2021&ce_years=3"),
  );

  // An anchored variant keeps its own 2019 base year, which "null" does not
  // clear, so the engine refuses the choices there.
  for (const extra of ["", "&anchor_year=null"]) {
    const query = `?variant=spm_anchored_2019_cpi_u${extra}&ce_years=3`;
    const parsed = parseCe(query);
    assert.equal(parsed.spec.anchor_year, 2019, query);
    assert.equal(
      evaluateBundle(fixture.bundle, ceRef, parsed.spec).ce_choices_available,
      false,
      query,
    );
  }

  // The link's other fields apply as they would without the preset, and an
  // unsupported base year leaves the preset's and says so.
  const fields = parseCe("?preset=spm&ce_years=3&include_snap=false");
  assert.deepEqual(fields, parseCe("?ce_years=3&include_snap=false"));
  assert.equal(fields.spec.include_snap, false);
  const unsupported = parseCe("?preset=spm&anchor_year=2026&ce_years=3");
  assert.equal(unsupported.spec.anchor_year, null);
  assert.equal(unsupported.spec.ce_years, 3);
  assert.match(unsupported.notice, ANCHOR_NOTICE);
});

test("a named link ignores its base year unless CE choices change the measure", () => {
  // As before CE choices, a preset or variant link opens as that preset or
  // variant whatever base year it names, with the CE option off or live.
  for (const [name] of NAMED_LINKS) {
    for (const parse of [parseLink, (query) => parseCe(query)]) {
      const plain = parse(`?${name}`);
      for (const raw of ["2019", "2021", "null"]) {
        const query = `?${name}&anchor_year=${raw}`;
        assert.deepEqual(parse(query), plain, query);
      }
    }
  }
  const spm = parseCe("?preset=spm&anchor_year=2019");
  assert.equal(spm.activePreset, "spm");
  assert.deepEqual(spm.spec, CE_SPM);
  assert.equal(spm.notice, null);
  // So does a link whose CE choices leave the measure at BLS's.
  for (const [query, live, preset] of [
    ["?preset=spm&anchor_year=2019&ce_years=5", true, "spm"],
    ["?preset=spm&anchor_year=2019&ce_years=3", false, "spm"],
    ["?preset=opm&anchor_year=2019&ce_band=40_60", true, "opm"],
  ]) {
    const parsed = parseCe(query, live);
    assert.deepEqual(parsed, parseCe(query.replace("&anchor_year=2019", ""), live), query);
    assert.equal(parsed.activePreset, preset, query);
    assert.notEqual(parsed.spec.anchor_year, 2019, query);
  }
});

test("a link's CE choices a measure cannot honor open with BLS's and say so", () => {
  const cases = [
    // [query, live, ratio file, dropped, notice]
    ["?ce_years=3", false, ceRef, "ce_years=3", /does not offer CE threshold choices yet/],
    ["?ce_years=3", true, refData, "ce_years=3", /ratios did not load/],
    ["?preset=opm&ce_band=40_60", true, ceRef, "ce_band=40_60", /for this measure, so it used BLS's choice there/],
    ["?variant=fpl_130&ce_years=1&ce_lag=2", true, ceRef, "ce_years=1, ce_lag=2", /BLS's choices there/],
    ["?ce_years=3.0", true, ceRef, "ce_years=3.0", /for this measure/],
    ["?ce_years=03", true, ceRef, "ce_years=03", /for this measure/],
    ["?ce_years=%203", true, ceRef, "ce_years= 3", /for this measure/],
    ["?ce_lag=", true, ceRef, "ce_lag=", /for this measure/],
    ["?ce_band=99", true, ceRef, "ce_band=99", /for this measure/],
    ["?ce_years=abc", false, ceRef, "ce_years=abc", /not offer CE threshold choices yet/],
  ];
  for (const [query, live, ref, dropped, notice] of cases) {
    const parsed = parseCe(query, live, ref);
    assert.ok(parsed, query);
    assert.ok(parsed.notice.includes(`(${dropped})`), `${query}: ${parsed.notice}`);
    assert.match(parsed.notice, notice, query);
    for (const field of ["ce_years", "ce_lag", "ce_band"]) {
      assert.equal(parsed.spec[field], CE_SPM[field], `${query} ${field}`);
    }
  }
  // Each dropped value leaves the others: ce_band=40_60 stays.
  const mixed = parseCe("?ce_band=40_60&ce_lag=");
  assert.equal(mixed.spec.ce_band, "40_60");
  assert.equal(mixed.spec.ce_lag, 1);
  assert.match(mixed.notice, /\(ce_lag=\)/);
  assert.doesNotMatch(mixed.notice, /ce_band/);
  // BLS's choices alone name nothing to drop.
  assert.equal(parseCe("?ce_years=5", false), null);
  // A long value is cut short in the notice.
  const long = parseCe(`?ce_band=${"x".repeat(60)}`);
  assert.ok(long.notice.includes(`ce_band=${"x".repeat(24)}…`));
});

test("a link with health insurance and a base year drops the base year and says so", () => {
  const notice = healthBaseYearNotice("povcalc ignored this link's base year");
  const both = "include_health_insurance_benefit=true&include_health_insurance_need=true";
  for (const health of [
    `${both}&deduct_medical_oop=false`,
    "include_health_insurance_need=true",
    "include_health_insurance_benefit=true",
    `variant=opm_plus&pool_household=true&${both}`,
    "preset=hipm&pool_household=true",
  ]) {
    const plain = parseLink(`?${health}&anchor_year=null`);
    for (const year of YEARS) {
      const link = `?${health}&anchor_year=${year}`;
      const parsed = parseLink(link);
      assert.equal(parsed.spec.anchor_year, null, link);
      assert.equal(parsed.notice, notice, link);
      const { notice: _notice, ...opened } = parsed;
      const { notice: _none, ...expected } = plain;
      assert.deepEqual(opened, expected, link);
      // The page then writes a link that opens the same way in silence.
      const again = parseLink(
        `?${buildScenarioQuery(parsed.spec, null, "", parsed.year, refData)}`,
      );
      assert.deepEqual(again.spec, parsed.spec, link);
      assert.equal(again.notice, null, link);
    }
  }
  // Either one alone needs no notice, and an unsupported year keeps its own.
  assert.equal(parseLink(`?${both}`).notice, null);
  assert.equal(parseLink("?anchor_year=2019").spec.anchor_year, 2019);
  assert.match(parseLink(`?${both}&anchor_year=2026`).notice, ANCHOR_NOTICE);
  assert.ok(!parseLink(`?${both}&anchor_year=2026`).notice.includes(notice));
  // A variant's own base year goes with an unsupported one, in one notice.
  const pooled = `variant=spm_anchored_2019_cpi_u&pool_household=true&${both}`;
  for (const year of [2026, 1999, "soon"]) {
    const parsed = parseLink(`?${pooled}&anchor_year=${year}`);
    assert.deepEqual([parsed.spec.anchor_year, parsed.notice], [null, notice]);
  }
  // The same link by name ignores the health fields, so the year's own notice stays.
  const named = parseLink(`?variant=spm_anchored_2019_cpi_u&${both}&anchor_year=2026`);
  assert.equal(named.spec.anchor_year, 2019);
  assert.match(named.notice, ANCHOR_NOTICE);
  // CE choices make a named link custom, so its base year counts.
  const ce = parseCe("?preset=hipm&anchor_year=2021&ce_years=3");
  assert.deepEqual([ce.spec.anchor_year, ce.spec.ce_years, ce.notice], [null, 3, notice]);
});

test("the threshold step disables the base year for a health-inclusive measure", () => {
  const step = (start) => {
    const session = guidedSession();
    for (const action of [start, "5. Threshold"]) session.act(action);
    const tree = session.render();
    const [chip] = find(tree, (n) =>
      typeof n.type === "function" && text(n) === "Anchored to base year");
    const rendered = chip.type(chip.props);
    assert.equal(rendered.type, "button");
    assert.equal(rendered.props.disabled, Boolean(chip.props.disabled));
    return [rendered.props.disabled, text(tree).includes(HEALTH_BASE_YEAR_REASON)];
  };
  assert.deepEqual(step(HIPM), [true, true]);
  assert.deepEqual(step(OPM), [false, false]);
});

// The summary's value beside ``label``.
const summaryRow = (spec, label) => {
  const tree = renderWith({ slots: [] }, () => WizardSummary({
    spec, activePreset: null, variantPresets, refData, versions: VERSIONS, year: 2025, baseYear: 2025,
  }));
  const [row] = find(tree, (n) =>
    n.props?.className === "wiz-summary-row" && text(find(n, (m) => m.type === "span")[0]) === label);
  return text(find(row, (n) => n.type === "strong")[0]);
};

test("the summary calls a measure health-inclusive only with the need and the benefit", () => {
  const spm = defaultSpecForPreset("spm", refData);
  for (const [need, benefit, said, badge] of [
    [true, true, "Health-inclusive (HIPM)", "On"],
    [true, false, "Health insurance need only", "Half on"],
    [false, true, "Health insurance benefit only", "Half on"],
    [false, false, "None", "Off"],
  ]) {
    const spec = {
      ...spm, include_health_insurance_need: need, include_health_insurance_benefit: benefit,
    };
    assert.equal(summaryRow(spec, "Non-cash flows"), said);
    const session = guidedSession();
    session.app.spec = spec;
    session.app.step = 3;
    const tree = session.render();
    assert.equal(find(tree, (n) => n.props?.title === HEALTH)[0].props.badge, badge);
    assert.equal(/Only the health insurance/.test(text(tree)), badge === "Half on");
  }
});

test("the threshold step and the summary show the scale that sets the thresholds", () => {
  const scale = (threshold_structure, equivalence_scale) => {
    const spec = { ...defaultSpecForPreset("opm", refData), threshold_structure, equivalence_scale };
    const session = guidedSession();
    session.app.spec = spec;
    session.app.step = 4;
    const tree = session.render();
    const [{ props }] = find(tree, (n) => n.props?.ariaLabel === "Equivalence scale");
    const shown = props.options.find((o) => o.value === props.value).label;
    assert.equal(summaryRow(spec, "Equivalence scale"), shown);
    assert.equal(/can't change the scale/.test(text(tree)), props.disabled);
    return [shown, props.disabled];
  };
  assert.deepEqual(scale("component_basket", "orshansky_48cell"), ["Betson 3-parameter", false]);
  assert.deepEqual(scale("component_basket", "nas_two_parameter"), ["1995 NAS (A + 0.7K)^0.7", false]);
  assert.deepEqual(scale("orshansky_food_multiplier", "nas_two_parameter"), ["48-cell family matrix", true]);
  assert.deepEqual(scale("administrative_guideline", "three_parameter"), ["HHS guideline", true]);
});

test("the household card offers Retry when its bundle failed", () => {
  const unitStep = (extra) => {
    const tree = renderWith({ slots: [] }, () =>
      Wizard({
        step: 1,
        setStep: () => {},
        dataset: "cps",
        householdOptionLive: true,
        spec: defaultSpecForPreset("spm", refData),
        activePreset: "spm",
        variantSelect: "",
        variantPresets,
        years: refData.reference_years,
        year: 2025,
        refData,
        versions: {},
        selectTopPreset: () => {},
        selectVariantPreset: () => {},
        updateToggle: () => {},
        setSpecBulk: () => {},
        onReset: () => {},
        onDone: () => {},
        ...extra,
      }),
    );
    const [card] = find(tree, (n) => n.props?.title === HOUSEHOLD);
    const retries = find(
      tree,
      (n) => n.type === "button" && /^Retry/.test(text(n.props.children)),
    );
    return { card, retries };
  };
  const failed =
    "The CPS ASEC bundle for 2025 did not download, so household pooling " +
    "is unavailable.";
  let retried = 0;
  const { card, retries } = unitStep({
    householdNote: failed,
    onRetryHousehold: () => {
      retried += 1;
    },
  });
  assert.equal(card.props.disabledNote, failed);
  assert.equal(retries.length, 1);
  retries[0].props.onClick();
  assert.equal(retried, 1);

  // No failed download: the card is open, and there is nothing to retry.
  const open = unitStep({ onRetryHousehold: () => {} });
  assert.equal(open.card.props.disabledNote, undefined);
  assert.equal(open.retries.length, 0);
  // A bundle without households closes the card, and a retry can't help.
  const without = "Household pooling is unavailable in this year's bundle.";
  const closed = unitStep({ householdNote: without });
  assert.equal(closed.card.props.disabledNote, without);
  assert.equal(closed.retries.length, 0);
});

test("the base-year notice names the years the tables cover", () => {
  // The fixture's reference tables cover 2021 and 2025 and list no
  // reference years, so the notice must read the tables themselves.
  const parsed = parseLink("?anchor_year=2024", fixture.refData);
  assert.equal(parsed.spec.anchor_year, null);
  assert.equal(
    parsed.notice,
    "povcalc has threshold tables for base years 2021 and 2025 only, so " +
      "it ignored this link's base year.",
  );
  assert.equal(parseLink("?anchor_year=2021", fixture.refData).notice, null);

  const gap = structuredClone(refData);
  delete gap.fpl_guidelines["2020"];
  const gapped = parseLink("?anchor_year=2020", gap);
  assert.equal(gapped.spec.anchor_year, null);
  assert.match(
    gapped.notice,
    /base years 2018–2019 and 2021–2025 only, so it ignored/,
  );
});

test("the household card describes the thresholds the engine applies", () => {
  const method = (preset) => {
    const session = guidedSession();
    session.act(preset);
    session.act(NEXT);
    const [card] = find(session.render(), (n) => n.props?.title === HOUSEHOLD);
    return card.props.info.method;
  };
  for (const preset of [OPM, HIPM, "Supplemental Poverty Measure (SPM)"]) {
    const copy = method(preset);
    assert.doesNotMatch(copy, /SPM formula|SPM resources/, preset);
    assert.match(copy, /selected resources of every SPM unit/, preset);
    assert.match(copy, /applies the selected threshold rules/, preset);
    assert.match(
      copy,
      /Under the default SPM settings, a household with one SPM unit keeps its published threshold,/,
      preset,
    );
    assert.match(copy, /Group-quarters households are not pooled\.$/, preset);
  }

  // Fixture households 2–5 hold one SPM unit each (units 4–7). The default
  // SPM keeps their published thresholds; other SPM settings recompute them,
  // so the copy names the default settings.
  const { bundle, refData: ref } = fixture;
  const spmDefault = defaultSpecForPreset("spm", ref);
  const singleThresholds = (spec) =>
    evaluateBundle(bundle, ref, { ...spec, pool_household: true }, {
      includeUnitResults: true,
    }).unit_results.slice(2).map((unit) => unit.threshold);
  const published = bundle.cohabiting.ce_thresh.slice(4);
  assert.deepEqual(singleThresholds(spmDefault), published);
  for (const spec of [
    { ...spmDefault, anchor_year: 2021 },
    { ...spmDefault, geographic_adjustment: "none" },
    defaultSpecForPreset("hipm", ref),
  ]) {
    assert.notDeepEqual(singleThresholds(spec), published);
  }

  // Fixture household 1 pools two SPM units. Under the OPM it gets the OPM
  // matrix threshold for its combined size, not the pooled SPM threshold.
  const year = bundle.reference_year;
  const units = aggregateHouseholdUnits(
    bundle.cohabiting,
    ref.spm_base_thresholds[year],
  );
  const opm = {
    ...defaultSpecForPreset("opm", ref),
    pool_cohabiting_partners: true,
    pool_foster_children: true,
    pool_unrelated_children_under_15: true,
    exclude_unrelated_children_under_15: false,
    pool_household: true,
  };
  const result = evaluateBundle(bundle, ref, opm, { includeUnitResults: true });
  // Three people, one a child: the matrix has no elderly cell at that size.
  assert.deepEqual([units.nper[1], units.kids[1]], [3, 1]);
  assert.equal(
    result.unit_results[1].threshold,
    ref.opm_thresholds[year]["3|1|0"],
  );
  assert.notEqual(result.unit_results[1].threshold, units.ce_thresh[1]);
});

test("a named link's own fields decide whether its CE choices apply", () => {
  // The link's component basket lets its CE choice apply to the OPM preset,
  // so the link opens as that custom measure.
  const built = parseCe("?preset=opm&threshold_structure=component_basket&ce_years=3");
  assert.equal(built.activePreset, null);
  assert.equal(built.spec.threshold_structure, "component_basket");
  assert.equal(built.spec.ce_years, 3);
  assert.deepEqual(
    built,
    parseCe("?preset=opm&ce_years=3&threshold_structure=component_basket"),
  );
  // The link's Orshansky structure rules its CE choice out, so the link
  // opens as the named SPM preset, ignoring its other fields as before,
  // and says the choice was dropped.
  const ruled = parseCe(
    "?preset=spm&threshold_structure=orshansky_food_multiplier&ce_years=3",
  );
  assert.equal(ruled.activePreset, "spm");
  assert.equal(ruled.spec.ce_years, 5);
  assert.equal(ruled.spec.threshold_structure, "component_basket");
  assert.match(ruled.notice, /for this measure/);
  // A plain named link with no CE choices opens exactly as before.
  const plain = parseCe("?preset=opm&threshold_structure=component_basket");
  assert.equal(plain.activePreset, "opm");
  assert.equal(plain.notice, null);
});

const STRUCTURES = [
  "component_basket", "orshansky_food_multiplier", "administrative_guideline",
];
const SCALES = [
  "three_parameter", "orshansky_48cell", "nas_two_parameter",
  "linear_per_person", "hhs_guideline",
];
const FLAGS = Object.keys(spmPoolingSpec).filter(
  (field) => typeof spmPoolingSpec[field] === "boolean",
);

test("a link value the page does not know is ignored, and the page says so", () => {
  const spm = parseLink("year=2025");
  const ignored = (...values) =>
    "The Explorer does not offer this link's " +
    `${values.length > 1 ? "settings" : "setting"} (${values.join(", ")}), ` +
    `so povcalc ignored ${values.length > 1 ? "them" : "it"}.`;
  assert.ok(FLAGS.includes("include_snap") && FLAGS.includes("pool_household"));
  for (const field of [
    "dataset", "year", "variant", "preset", "threshold_structure",
    "geographic_adjustment", "equivalence_scale", "inflation_index",
    "tax_model", "transfer_source", "ce_reference_share", ...FLAGS, "decomp_age",
    "inflation_measure", "inflation_base", "inflation_series",
  ]) {
    for (const raw of ["junk", "2026", "1", "TRUE", "constructor", "__proto__"]) {
      const link = `${field}=${raw}`;
      assert.deepEqual(parseLink(link), { ...spm, notice: ignored(link) }, link);
    }
    // A blank value asks for nothing.
    for (const blank of ["", "%20"]) {
      assert.equal(parseLink(`${field}=${blank}`), null, field);
    }
  }

  // Retired controls and shares outside the offered whole percents.
  for (const old of [
    "ce_include_clothing=false",
    "ce_include_telephone=false",
    "ce_include_internet=false",
    "ce_include_inkind=false",
    "ce_reference_share=0.86",
    "ce_reference_share=0.77",
    "ce_reference_share=0.84",
    "ce_reference_share=0.815",
    "preset=ppm",
    "variant=spm_usda_tfp_food",
    "variant=spm_hud_fmr_housing",
    "food_standard=usda_tfp",
    "housing_standard=hud_fmr",
    "include_homeowner_net_flow=true",
    "homeowner_mortgage_flow_share=0.2",
    "homeowner_free_and_clear_flow_share=0.6",
  ]) {
    assert.deepEqual(
      parseLink(`${old}&year=2024`),
      { ...parseLink("year=2024"), notice: ignored(old) },
      old,
    );
  }

  // The rest of the link still applies, and a long value is cut short.
  assert.deepEqual(
    parseLink(`preset=opm&variant=${"x".repeat(60)}`),
    { ...parseLink("preset=opm"), notice: ignored(`variant=${"x".repeat(24)}…`) },
  );

  // One notice names them all, and leaves the fields that have their own
  // notices to those.
  const own = [
    "anchor_year=2026",
    "threshold_multiplier=-1",
    "ce_years=3",
    "pool_foster_children=false",
  ];
  assert.equal(
    parseLink(`dataset=microcosm&year=2026&preset=ppm&${own.join("&")}`).notice,
    [
      MICROCOSM_LINK_NOTICE,
      ignored("year=2026", "preset=ppm"),
      ...own.map((query) => parseLink(query).notice),
    ].join(" "),
  );
});

const DEFAULT_VIEW = {
  tab: "explore",
  breakdown: "overall",
  decompMode: "shapley",
  decompAge: "all",
  infBase: "opm",
  infAnchor: 2019,
  infFilter: "aggregate",
};

// What App shows for a parsed link; null opens the page's defaults. The
// notice and how the visitor arrived are not part of it.
function scenario(parsed) {
  if (!parsed) {
    return {
      ...DEFAULT_VIEW,
      dataset: "cps",
      year: 2025,
      activePreset: "spm",
      variantSelect: "",
      spec: spmPoolingSpec,
    };
  }
  const { notice, fromUrl, ...state } = parsed;
  return state;
}

const share = (state) =>
  buildScenarioQuery(
    state.spec, state.activePreset, state.variantSelect, state.year, refData,
    state.dataset, state,
  );

const isDefaultSpm = (spec) =>
  Object.keys(spmPoolingSpec).every((k) => spec[k] === spmPoolingSpec[k]);

// Half, one and two times the threshold, and the SNAP and WIC limits, which
// move by year: changing the year keeps one already chosen.
const MULTIPLIERS = [...new Set([
  0.5, 1, 2,
  ...YEARS.flatMap((year) =>
    Object.values(fplIncomeLimitOptions(refData, year)).map(({ value }) =>
      Number(value),
    ),
  ),
])];

test("each named link keeps its scenario in every year and tab", () => {
  const views = [
    DEFAULT_VIEW,
    { ...DEFAULT_VIEW, tab: "audit", breakdown: "age" },
    { ...DEFAULT_VIEW, tab: "inflation", breakdown: "race" },
    { ...DEFAULT_VIEW, tab: "paper", breakdown: "housing" },
    { ...DEFAULT_VIEW, breakdown: "health" },
    ...["shapley", "waterfall", "trend_19", "trend_21", "trend_22", "marginal"]
      .map((decompMode) => ({
        ...DEFAULT_VIEW, tab: "decompose", breakdown: "metro", decompMode,
      })),
    { ...DEFAULT_VIEW, tab: "decompose", decompAge: "child" },
    { ...DEFAULT_VIEW, tab: "inflation", infBase: "spm", infAnchor: 2021, infFilter: "all" },
  ];
  for (const year of YEARS) {
    for (const view of views) {
      for (const [, key] of NAMED_LINKS) {
        const variant = VARIANT_PRESETS[key];
        const state = {
          ...view,
          dataset: "cps",
          year,
          activePreset: variant ? null : key,
          variantSelect: variant ? key : "",
          spec: variant?.apply(refData) ?? defaultSpecForPreset(key, refData),
        };
        const query = share(state);
        const parsed = parseLink(query);
        assert.deepEqual(scenario(parsed), state, query);
        assert.equal(parsed?.notice ?? null, null, query);
      }
    }
  }
});

test("a custom measure's link keeps its sharing unit and threshold controls", () => {
  const units = [EXTENDED, HOUSEHOLD, LEGAL, "Split related subfamilies"].map(
    (unit) => specAfter([NEXT, unit]),
  );
  const scales = STRUCTURES.flatMap((structure) =>
    SCALES.filter(
      (scale) =>
        scale !== "hhs_guideline" || structure === "administrative_guideline",
    ).map((scale) => [structure, scale]),
  );
  let n = 0;
  for (const year of YEARS) {
    for (const unit of units) {
      for (const anchor_year of [null, ...YEARS]) {
        for (const inflation_index of Object.keys(refData.inflation_indices)) {
          for (const [threshold_structure, equivalence_scale] of scales) {
            for (const threshold_multiplier of MULTIPLIERS) {
              // All 468,000 cases take several seconds. Every 98th still
              // covers each three controls' values together.
              if (n++ % 98 !== 0) continue;
              const spec = {
                ...unit, anchor_year, inflation_index, threshold_structure,
                equivalence_scale, threshold_multiplier,
              };
              const state = {
                ...DEFAULT_VIEW, dataset: "cps", year, variantSelect: "", spec,
                // A link names the SPM's own settings as the SPM.
                activePreset: isDefaultSpm(spec) ? "spm" : null,
              };
              const query = share(state);
              const parsed = parseLink(query);
              assert.deepEqual(scenario(parsed), state, query);
              assert.equal(parsed?.notice ?? null, null, query);
            }
          }
        }
      }
    }
  }
});

test("a link carries a tab's own controls only while that tab shows", () => {
  const state = {
    ...scenario(null),
    decompMode: "waterfall",
    decompAge: "child",
    infBase: "spm",
    infAnchor: 2021,
    infFilter: "all",
  };
  for (const [tab, query] of [
    ["explore", ""],
    ["decompose", "tab=decompose&decomp=waterfall&decomp_age=child"],
    [
      "inflation",
      "tab=inflation&inflation_measure=spm&inflation_base=2021&inflation_series=all",
    ],
    ["audit", "tab=audit"],
  ]) {
    assert.equal(share({ ...state, tab }), query);
  }
});

// Queries from main at 6da3c92, before one control replaced the CE band
// share list and the harmonize switch. In 2025 the harmonized preset now
// uses the survey threshold, just like the SPM.
const OLD_CE_LINKS = [
  ["?", 44.27584571779591],
  ["?housing_tenure_split=false", 33.0021230507269],
  ["?other_needs_multiplier=1", 33.0021230507269],
  ["?other_needs_multiplier=1&housing_tenure_split=false", 33.0021230507269],
  ["?other_needs_multiplier=1.15", 33.0021230507269],
  ["?other_needs_multiplier=1.15&housing_tenure_split=false", 55.08939444558201],
  ["?other_needs_multiplier=1.25", 44.27584571779591],
  ["?other_needs_multiplier=1.25&housing_tenure_split=false", 55.08939444558201],
  ["?harmonize_ce_methodology=true", 44.27584571779591],
  ["?harmonize_ce_methodology=true&housing_tenure_split=false", 55.08939444558201],
  ["?harmonize_ce_methodology=true&other_needs_multiplier=1", 33.0021230507269],
  ["?harmonize_ce_methodology=true&other_needs_multiplier=1&housing_tenure_split=false", 33.0021230507269],
  ["?harmonize_ce_methodology=true&other_needs_multiplier=1.15", 33.0021230507269],
  ["?harmonize_ce_methodology=true&other_needs_multiplier=1.15&housing_tenure_split=false", 55.08939444558201],
  ["?harmonize_ce_methodology=true&other_needs_multiplier=1.25", 44.27584571779591],
  ["?harmonize_ce_methodology=true&other_needs_multiplier=1.25&housing_tenure_split=false", 55.08939444558201],
  ["?ce_reference_share=0.83", 33.0021230507269],
  ["?ce_reference_share=0.83&housing_tenure_split=false", 55.08939444558201],
  ["?ce_reference_share=0.83&other_needs_multiplier=1", 33.0021230507269],
  ["?ce_reference_share=0.83&other_needs_multiplier=1&housing_tenure_split=false", 33.0021230507269],
  ["?ce_reference_share=0.83&other_needs_multiplier=1.15", 33.0021230507269],
  ["?ce_reference_share=0.83&other_needs_multiplier=1.15&housing_tenure_split=false", 55.08939444558201],
  ["?ce_reference_share=0.83&other_needs_multiplier=1.25", 44.27584571779591],
  ["?ce_reference_share=0.83&other_needs_multiplier=1.25&housing_tenure_split=false", 66.36311711265101],
  ["?ce_reference_share=0.83&harmonize_ce_methodology=true", 33.0021230507269],
  ["?ce_reference_share=0.83&harmonize_ce_methodology=true&housing_tenure_split=false", 55.08939444558201],
  ["?ce_reference_share=0.83&harmonize_ce_methodology=true&other_needs_multiplier=1", 33.0021230507269],
  ["?ce_reference_share=0.83&harmonize_ce_methodology=true&other_needs_multiplier=1&housing_tenure_split=false", 33.0021230507269],
  ["?ce_reference_share=0.83&harmonize_ce_methodology=true&other_needs_multiplier=1.15", 33.0021230507269],
  ["?ce_reference_share=0.83&harmonize_ce_methodology=true&other_needs_multiplier=1.15&housing_tenure_split=false", 55.08939444558201],
  ["?ce_reference_share=0.83&harmonize_ce_methodology=true&other_needs_multiplier=1.25", 44.27584571779591],
  ["?ce_reference_share=0.83&harmonize_ce_methodology=true&other_needs_multiplier=1.25&housing_tenure_split=false", 66.36311711265101],
  ["?variant=spm_consistent_2026", 44.27584571779591],
  ["?variant=spm_ce_no_internet", 33.0021230507269],
  ["?variant=spm_ce_cash_only", 33.0021230507269],
];

test("links the old CE controls wrote select the intended baskets", () => {
  for (const [query, rate] of OLD_CE_LINKS) {
    const parsed = parseLink(query);
    assert.equal(parsed?.notice ?? null, null, query);
    const spec = parsed?.spec ?? defaultSpecForPreset("spm", refData);
    const result = evaluateBundle(fixture.bundle, refData, spec);
    assert.equal(result.all_pct, rate, query);
  }
});

// Main wrote these after an edit to the no-internet or cash-only preset. The
// page no longer offers those switches, so it drops them and says so.
const OLD_EDITED_PRESET_LINKS = [
  "?include_snap=false&ce_include_internet=false",
  "?ce_include_internet=false&ce_reference_share=0.83",
  "?ce_include_internet=false&other_needs_multiplier=1",
  "?include_snap=false&ce_include_inkind=false",
  "?ce_include_inkind=false&ce_reference_share=0.83",
  "?ce_include_inkind=false&other_needs_multiplier=1",
];

test("old links to edited basket presets say what they drop", () => {
  for (const query of OLD_EDITED_PRESET_LINKS) {
    const { spec, notice } = parseLink(query);
    assert.match(notice, /does not offer.*ce_include_(internet|inkind)=false/, query);
    assert.equal(spec.ce_include_internet, true, query);
    assert.equal(spec.ce_include_inkind, true, query);
  }
});

test("the 2018 label keeps the shared basket choice and its value", () => {
  const { spec, year, notice } = parseLink("?year=2018&variant=spm_consistent_2026");
  assert.equal(notice, null);
  assert.deepEqual(spec, VARIANT_PRESETS.spm_consistent_2026.apply(refData));
  const option = ceShareOptions(refData, spec, year).find((o) => o.value === "0.82");
  assert.equal(option.label, "As published by Census, earlier method");
  assert.deepEqual(withCeShare(defaultSpecForPreset("spm", refData), option.value, refData), spec);
  const reopened = parseLink(buildScenarioQuery(spec, null, "", year, refData));
  assert.equal(reopened.year, 2018);
  assert.deepEqual(reopened.spec, spec);
});

test("each share of median spending names its method", () => {
  const base = defaultSpecForPreset("spm", refData);
  for (let p = 78; p <= 83; p++) {
    for (const flag of [true, false]) {
      const { spec, notice } = parseLink(
        `?ce_reference_share=${p / 100}&harmonize_ce_methodology=${flag}`,
      );
      assert.equal(notice, null);
      assert.deepEqual(spec, {
        ...base, ce_reference_share: p / 100, harmonize_ce_methodology: flag,
      });
      assert.equal(ceShareLabel(spec, refData, 2025),
        p !== 82 ? `${p}%, BLS corrected tables` : flag ? "82%, as published by Census" : "As published by Census");
    }
  }
  const custom = { ...base, other_needs_multiplier: 1 };
  assert.equal(ceShareLabel(custom, refData, 2025), "82%, BLS corrected tables");
  assert.equal(ceShareLabel(custom, refData, 2018), "82%, reconstructed components");
  // The harmonized series keeps Census's earlier method in 2018.
  const corrected = { ...base, harmonize_ce_methodology: true };
  assert.deepEqual([2018, 2019, 2024, 2025].map((year) => ceShareLabel(corrected, refData, year)), [
    "As published by Census, earlier method", "82%, Census's corrected thresholds",
    "82%, Census's corrected thresholds", "82%, as published by Census",
  ]);
  for (const change of [{ pool_household: true }, { housing_tenure_split: false }, { anchor_year: 2019 }]) {
    assert.equal(ceShareLabel({ ...corrected, ...change }, refData, 2022), "82%, BLS corrected tables");
  }
  // The basket gives a measure opened from the official one the same scale.
  assert.equal(ceShareLabel({ ...corrected, equivalence_scale: "orshansky_48cell" }, refData, 2022),
    "82%, Census's corrected thresholds");
  // A base year rebuilds the threshold, so the summary names BLS's tables.
  assert.equal(summaryRow({ ...corrected, anchor_year: 2019 }, "CE basket"), "82%, BLS corrected tables");
  assert.deepEqual(withCeShare(custom, "census", refData), base);
  assert.equal(withCeShare(base, "0.82", refData).harmonize_ce_methodology, true);
});
