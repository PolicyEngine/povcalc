import React, { useMemo, useRef, useState } from "react";
import {
  CE_CHOICE_FIELDS,
  HEALTH_BASE_YEAR_REASON,
  SPM_POOLING,
  appliedEquivalenceScale,
  ceChoiceRatios,
  cohabitingUnitNeeds,
  cpsSharingUnitFields,
  defaultSpecForPreset,
  fixedScaleReason,
  fplIncomeLimitOptions,
  healthBaseYearNotice,
  isHealthInclusive,
  normalizeEquivalenceScale,
  rentIndexMethod,
  supportedAnchorYear,
  unsupportedAnchorNotice,
  withoutHealthBaseYear,
} from "../engine/povEngine.js";
import {
  applyCeLinkChoices,
  ceChoiceLabels,
  shownValue,
} from "../lib/ceChoices.js";
import { ANCHOR_INFO, ANCHORED_SUBSIDIES, CE_SHARE_INFO, HIPM_PREMIUMS, HOUSING_SUBSIDY_INFO, YEARS, ceShareLabel, ceShareOptions, ceShareValue, withCeShare } from "../lib/variantPresets.js";
import { modelOptions, takeUp, taxsimCoverage, taxsimMethod, transferHelp } from "../lib/modelVersions.js";
import { InfoTip } from "./InfoTip.jsx";
import { PeSelect } from "./PeSelect.jsx";

const WIZARD_STEPS = [
  { id: "start", short: "Start", title: "Choose a starting point" },
  { id: "unit", short: "Unit", title: "Who shares resources?" },
  { id: "resources", short: "Income", title: "Income, taxes & transfers" },
  { id: "expenses", short: "Expenses", title: "Expenses & health inclusion" },
  { id: "threshold", short: "Threshold", title: "How is the poverty line set?" },
];

const POOLED_GROUPS = {
  pool_cohabiting_partners: "cohabiting partners",
  pool_foster_children: "foster children",
  pool_unrelated_children_under_15: "unrelated children under 15",
  pool_related_subfamilies: "related subfamilies",
};

const COHABITING_UNIT_NEEDS = {
  census_inkind: "counting Census-reported in-kind benefits",
  work_and_childcare: "deducting work and childcare expenses",
  child_support_paid: "deducting child support paid",
};

const joinList = (items) =>
  items.length < 2
    ? items.join("")
    : `${items.slice(0, -1).join(", ")} and ${items[items.length - 1]}`;

// Say why a custom CPS link opened with the sharing unit the engine
// computes (``unit``, from cpsSharingUnitFields) rather than its own fields
// (``spec``), and what povcalc changed. Null when nothing changed.
// cpsSharingUnitFields only ever pools a group or sets the exclusion, so
// the notice never says povcalc stopped pooling one.
function sharingUnitLinkNotice(spec, unit) {
  const changed = (field) => spec[field] !== unit[field];
  const pooled = Object.entries(POOLED_GROUPS)
    .filter(([field]) => changed(field) && unit[field])
    .map(([, group]) => group);
  const actions = [
    pooled.length > 0 && `pooled ${joinList(pooled)}`,
    changed("exclude_unrelated_children_under_15") &&
      (unit.exclude_unrelated_children_under_15
        ? "left unrelated children under 15 out of the poverty count"
        : "counted unrelated children under 15"),
  ].filter(Boolean);
  if (actions.length === 0) return null;
  let reason;
  if (unit.pool_cohabiting_partners) {
    const needs = cohabitingUnitNeeds(spec).map(
      (need) => COHABITING_UNIT_NEEDS[need] ?? need.replaceAll("_", " "),
    );
    reason =
      needs.length > 0
        ? `${joinList(needs)} ${needs.length > 1 ? "need" : "needs"} the ` +
          "full SPM sharing unit, which pools cohabiting partners, foster " +
          "children, unrelated children under 15 and related subfamilies and " +
          "counts everyone in it"
        : "the Explorer pools cohabiting partners, foster children and " +
          "unrelated children under 15 together, in the full SPM sharing " +
          "unit, which pools related subfamilies too and counts everyone in it";
  } else {
    reason =
      "without pooling cohabiting partners, foster children or unrelated " +
      "children under 15, the Explorer counts only people in the official " +
      "poverty universe";
  }
  reason = reason[0].toUpperCase() + reason.slice(1);
  return `${reason}, so povcalc ${actions.join(", and ")}.`;
}

/**
 * Say that a click on a benefit or an expense also widened the sharing unit
 * from ``before``'s to ``next``'s. Null when it pooled no one new.
 */
export function sharingUnitClickNotice(before, next) {
  const pooled = Object.entries(POOLED_GROUPS)
    .filter(([field]) => next[field] && !before[field])
    .map(([, group]) => group);
  if (!pooled.length) return null;
  return `This choice also widened the sharing unit. It now includes ${joinList(pooled)}, as in the ` +
    "SPM, so the change in the rate includes the effect of the wider unit.";
}

// What the health insurance settings make of a measure. The health-inclusive
// measure needs both, so one alone doesn't take its name.
export function healthAccounting(spec) {
  const { include_health_insurance_need: need, include_health_insurance_benefit: benefit } = spec;
  if (need && benefit) return "Health-inclusive (HIPM)";
  if (need) return "Health insurance need only";
  if (benefit) return "Health insurance benefit only";
  return null;
}

/** Say that a measure with one of the two isn't the HIPM, or null. */
export function halfHealthNote(spec) {
  const { include_health_insurance_need: need, include_health_insurance_benefit: benefit } = spec;
  if (Boolean(need) === Boolean(benefit)) return null;
  return `Only the health insurance ${need ? "need" : "benefit"} is on. ` +
    "The health-inclusive measure (HIPM) counts the need and the benefit together.";
}

const STARTING_CARDS = [
  {
    id: "spm",
    kind: "top",
    title: "Supplemental Poverty Measure (SPM)",
    description:
      "Modern Census benchmark: after-tax cash + in-kind benefits, minus medical and work expenses, against a geographically adjusted CE spending threshold.",
    info: {
      concept: "Census Bureau's modern after-tax, post-transfer poverty measure using BLS Consumer Expenditure thresholds.",
      method: "Recomputes SPM_RESOURCES from Census's published SPM unit components and SPM poverty status against Census's published SPM_POVTHRESHOLD, with 0 mismatches across 1,221,587 rows (2018–2025).",
    },
  },
  {
    id: "opm",
    kind: "top",
    title: "Official Poverty Measure (OPM)",
    description:
      "Pre-tax cash income for legal families compared against 1963 Orshansky food-cost thresholds uprated by CPI-U.",
    info: {
      concept: "Census Bureau's official headline poverty measure (pre-tax money income for related families vs. CPI-U uprated 48-cell thresholds).",
      method: "Bottom-up sum of all 21 CPS ASEC money-income columns with FTYPE 3→1 related-subfamily pooling and official 48-cell Census threshold matrices (0 arithmetic mismatches).",
    },
  },
  {
    id: "spm_anchored_2019_cpi_u",
    kind: "variant",
    title: "Anchored SPM (2019 base, CPI-U prices only)",
    description:
      "Updates the 2019 SPM threshold for prices alone. The SPM's own thresholds also reflect changes in spending. " + ANCHORED_SUBSIDIES,
    info: {
      concept: "BLS updates the SPM's thresholds each year with spending on food, clothing, shelter, utilities, telephone and internet as well as prices, as the NAS Panel and the ITWG intended. BLS uses prices to express each year's spending in threshold-year dollars. Anchored thresholds track prices alone, so the rates differ by design.",
      method: "Scales the exact 2019 BLS/Census SPM tenure base thresholds by official FRED/BLS annual CPI-U ratios (CPIAUCNS) while preserving each year's geographic adjustment and equivalence scale.",
    },
  },
  {
    id: "hipm",
    kind: "top",
    title: "Health-Inclusive Poverty (HIPM)",
    description:
      "povcalc's public-use HIPM approximation: adds an ACA SLCSP / CMS Medicare health insurance need to the threshold and net health insurance value to resources in place of the SPM's MOOP deduction.",
    info: {
      concept: "Korenman–Remler / Census SEHSD framework treating health insurance as both a basic need in the threshold and a resource for the insured.",
      method: "State-level ACA SLCSP for 51 jurisdictions (age-40 benchmarks adjusted to other ages by CMS's default curve or the MA or DC curve; per-person NY and VT rates in place of family tiers; federal 3-child <21 cap, applied to the NY and VT approximation too), statutory CMS Medicare Part B+D base premiums for 65+/Medicare, a full-year benefit for anyone insured during the year, reported premiums (PHIP_VAL) plus the Medicare Part B premiums simulated in the CPS ASEC (PEMCPREM), and non-premium MOOP in full for the uninsured and, for insured people, capped at the statutory ACA OOP max, the CMS MA OOP cap, or $0 for Medicaid, CHIP, or other means-tested coverage. Census uses rating-area benchmark plans, the average government contribution to Medicare plus a drug plan, zero value for unsubsidized coverage, part-year benefits for part-year Medicaid, and capped premium spending. The all-person poverty rate is within 0.20 pp of the rates in Census's HIPM working papers (2022–2024). The deep-poverty and below-200% lines and the threshold multiplier scale only the non-health part of the threshold and add the full need, as Census does for its poverty ratios. Census publishes no HIPM poverty gap; povcalc measures it as a share of the non-health part. " + HIPM_PREMIUMS,
    },
  },
  {
    id: "fpl",
    kind: "top",
    title: "HHS Poverty Guidelines (FPL)",
    description:
      "Administrative linear per-person guidelines with Alaska and Hawaii schedules, used for federal benefit eligibility.",
    info: {
      concept: "Annual HHS ASPE administrative guidelines used for SNAP, Medicaid, WIC, and ACA premium tax credit eligibility.",
      method: "Exact published Federal Register schedules for 48 states + DC, Alaska, and Hawaii (2018–2025) applied to related-family pre-tax cash income.",
    },
  },
];

const IN_KIND_ITEMS = [
  ["include_snap", "SNAP"],
  ["include_housing_subsidies", "Housing subsidies"],
  ["include_school_lunch", "School lunch"],
  ["include_liheap", "LIHEAP energy"],
  ["include_wic", "WIC"],
  ["include_broadband_subsidies", "Broadband (2021–24)"],
];

export const TAX_ITEMS = [
  ["include_eitc", "+ EITC"],
  ["include_refundable_ctc", "+ Refundable CTC"],
  ["include_other_refundable_credits", "+ 2020–21 EIP / 2021 CDCC"],
  ["include_federal_income_tax", "− Federal income tax"],
  ["include_state_income_tax", "− State income tax"],
  ["include_payroll_tax", "− FICA payroll"],
];

const CASH_ITEMS = [
  ["include_social_security", "Social Security"],
  ["include_ssi", "SSI"],
  ["include_tanf", "TANF / Public Assistance"],
  ["include_unemployment_insurance", "Unemployment Insurance"],
  ["include_workers_comp", "Workers' Comp"],
  ["include_child_support_received", "Child support received"],
];

const STRUCTURE_LABELS = {
  component_basket: "Component basket",
  orshansky_food_multiplier: "Orshansky 1963 food (×3)",
  administrative_guideline: "HHS linear guideline",
};

const GEO_LABELS = {
  none: "None (uniform national)",
  acs_rent_index: "ACS metro/non-metro rent index",
  alaska_hawaii: "Alaska & Hawaii schedule",
};

const SCALE_LABELS = {
  three_parameter: "Betson 3-parameter",
  orshansky_48cell: "48-cell family matrix",
  nas_two_parameter: "1995 NAS (A + 0.7K)^0.7",
  linear_per_person: "Linear per-person",
  hhs_guideline: "HHS guideline",
};

/**
 * The scales a reader can choose for ``spec``: the component basket's three,
 * or, under a threshold that carries its own size adjustment, that one alone.
 */
export function scaleOptions(spec) {
  const scales = fixedScaleReason(spec)
    ? [appliedEquivalenceScale(spec)]
    : ["three_parameter", "nas_two_parameter", "linear_per_person"];
  return scales.map((value) => ({ value, label: SCALE_LABELS[value] }));
}

function OptionCard({
  selected,
  onClick,
  title,
  description,
  badge,
  info,
  disabledNote,
}) {
  function handleKeyDown(e) {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      onClick();
    }
  }
  return (
    <div
      role="button"
      tabIndex={disabledNote ? -1 : 0}
      aria-disabled={disabledNote ? true : undefined}
      aria-pressed={selected}
      onClick={disabledNote ? undefined : onClick}
      onKeyDown={disabledNote ? undefined : handleKeyDown}
      className={`wiz-option-card${selected ? " selected" : ""}`}
    >
      <div className="wiz-option-head">
        <span className="wiz-option-title pov-label-tip">
          {title}
          {info && (
            <InfoTip
              title={title}
              concept={info.concept}
              method={info.method}
            />
          )}
        </span>
        {badge && <span className="wiz-option-badge">{badge}</span>}
      </div>
      {description && <p className="wiz-option-desc">{description}</p>}
      {disabledNote && <p className="wiz-note">{disabledNote}</p>}
    </div>
  );
}

function ToggleChip({ selected, disabled = false, onClick, children }) {
  return (
    <button
      type="button"
      aria-pressed={selected}
      disabled={disabled}
      onClick={onClick}
      className={`wiz-chip${selected ? " selected" : ""}`}
    >
      {children}
    </button>
  );
}

// The Decompose tab's age groups.
export const DECOMP_AGES = [
  { value: "all", label: "All persons" },
  { value: "child", label: "Children (<18)" },
  { value: "working_age", label: "Working-age (18–64)" },
  { value: "older_adult", label: "Older adults (65+)" },
  { value: "white", label: "White (non-Hispanic)" },
  { value: "black", label: "Black (non-Hispanic)" },
  { value: "hispanic", label: "Hispanic" },
  { value: "asian", label: "Asian (non-Hispanic)" },
  { value: "other_race", label: "AIAN/NHPI/Multi (NH)" },
];

// The Decompose and Inflation tabs' own controls, by the state App keeps
// each in: its tab, its link field and its options, the default first. Each
// changes the tab's numbers, so a link carries it while that tab shows.
const TAB_CONTROLS = {
  decompAge: ["decompose", "decomp_age", DECOMP_AGES.map((o) => o.value)],
  infBase: ["inflation", "inflation_measure", ["opm", "spm"]],
  infAnchor: ["inflation", "inflation_base", [2019, 2021]],
  infFilter: ["inflation", "inflation_series", ["aggregate", "all"]],
};

// These published variants still have results. Link edits to a variant
// by its name so a custom link never writes a retired basket switch.
const BASKET_VARIANTS = {
  ce_include_inkind: "spm_ce_cash_only",
  ce_include_internet: "spm_ce_no_internet",
};

export function buildScenarioQuery(
  spec,
  activePreset,
  variantSelect,
  year,
  refData,
  dataset = "cps",
  view = {},
) {
  const params = new URLSearchParams();
  if (view.tab && view.tab !== "explore") params.set("tab", view.tab);
  if (view.breakdown && view.breakdown !== "overall")
    params.set("breakdown", view.breakdown);
  if (view.decompMode && view.decompMode !== "shapley" && view.tab === "decompose")
    params.set("decomp", view.decompMode);
  for (const [key, [tab, field, options]] of Object.entries(TAB_CONTROLS)) {
    if (view.tab === tab && view[key] && view[key] !== options[0])
      params.set(field, String(view[key]));
  }
  if (dataset !== "cps") params.set("dataset", dataset);
  if (year !== 2025) params.set("year", String(year));
  if (variantSelect && !spec.pool_household) {
    params.set("variant", variantSelect);
    return params.toString();
  }
  if (activePreset && activePreset !== "spm" && !spec.pool_household) {
    params.set("preset", activePreset);
    return params.toString();
  }
  const base = defaultSpecForPreset("spm", refData);
  let diffs = 0;
  for (const [k, v] of Object.entries(spec)) {
    if (dataset === "microcosm" && (k === "tax_model" || k === "transfer_source")) {
      continue;
    }
    if (REMOVED_FIELDS.includes(k)) {
      if (v === false && BASKET_VARIANTS[k]) {
        params.set("variant", BASKET_VARIANTS[k]);
      }
      continue;
    }
    if (v !== base[k]) {
      params.set(k, v === null ? "null" : String(v));
      diffs += 1;
    }
  }
  if (diffs && params.has("variant")) params.set("custom", "true");
  if (
    diffs === 0 &&
    year === 2025 &&
    dataset === "cps" &&
    [...params.keys()].length === 0
  )
    return "";
  return params.toString();
}

export const MICROCOSM_LINK_NOTICE =
  "This page uses CPS ASEC only, so povcalc opened this Microcosm US link on CPS ASEC.";

const CE_LINK_FIELDS = new Set(CE_CHOICE_FIELDS.map(([field]) => field));

// Links carried these former controls only when they changed the measure.
// Even a field the engine still uses for a published preset gets a notice.
const REMOVED_FIELDS = [
  "ce_include_clothing",
  "ce_include_telephone",
  "ce_include_internet",
  "ce_include_inkind",
  "food_standard",
  "housing_standard",
  "include_homeowner_net_flow",
  "homeowner_mortgage_flow_share",
  "homeowner_free_and_clear_flow_share",
];

// The values the page knows for each link field that takes one from a list.
// Base years, the threshold multiplier and CE threshold choices have their
// own checks and notices. An unknown tab, breakdown or decomp changes no
// measure, so it falls back to the default without one.
function linkFieldValues(refData, variantPresets) {
  const flags = Object.entries(defaultSpecForPreset("spm", refData))
    .filter(([, value]) => typeof value === "boolean")
    .map(([field]) => [field, ["true", "false"]]);
  const tabControls = Object.values(TAB_CONTROLS).map(
    ([, field, options]) => [field, options.map(String)],
  );
  const removed = REMOVED_FIELDS.map((field) => [field, []]);
  const { taxModels, transferSources } = modelOptions();
  return {
    dataset: ["cps", "microcosm"],
    year: YEARS.map(String),
    variant: Object.keys(variantPresets),
    preset: ["opm", "spm", "fpl", "hipm"],
    ce_reference_share: ceShareOptions(refData).slice(1).map(({ value }) => value),
    threshold_structure: Object.keys(STRUCTURE_LABELS),
    geographic_adjustment: Object.keys(GEO_LABELS),
    equivalence_scale: Object.keys(SCALE_LABELS),
    inflation_index: Object.keys(refData.inflation_indices),
    tax_model: taxModels.map((o) => o.value),
    transfer_source: transferSources.map((o) => o.value),
    ...Object.fromEntries([...flags, ...tabControls, ...removed]),
  };
}

// Delete each listed field whose value the page does not know from
// ``params``, so the link opens as it would without it, and say which. Left
// in, such a value changes the measure without a word: an unknown structure
// sets every poverty line to zero, and include_snap=1 reads as false. A
// blank value asks for nothing, so it goes without a notice.
function dropUnknownValues(params, known) {
  const dropped = [];
  for (const [field, values] of Object.entries(known)) {
    const raw = params.get(field);
    if (raw === null) continue;
    // A share of 0.80 is the same choice the page writes as 0.8.
    const value = field === "ce_reference_share" ? String(Number(raw)) : raw;
    if (values.includes(value)) continue;
    params.delete(field);
    if (raw.trim()) dropped.push(`${field}=${shownValue(raw)}`);
  }
  if (dropped.length === 0) return null;
  const one = dropped.length === 1;
  return (
    `The Explorer does not offer this link's ${one ? "setting" : "settings"} ` +
    `(${dropped.join(", ")}), so povcalc ignored ${one ? "it" : "them"}.`
  );
}

/**
 * Read a shared link. ``ceLive`` is the CE threshold choices' release flag;
 * ``refData.ce_choice_ratios`` holds their ratios once they load.
 */
export function parseScenarioQuery(
  search,
  refData,
  variantPresets,
  cpsOnlyVariants = new Set(),
  { ceLive = false } = {},
) {
  const params = new URLSearchParams(search || "");
  if ([...params.keys()].length === 0) return null;
  const valueNotice = dropUnknownValues(
    params,
    linkFieldValues(refData, variantPresets),
  );

  const tabRaw = params.get("tab");
  const tab = ["explore", "decompose", "inflation", "audit", "paper"].includes(
    tabRaw,
  )
    ? tabRaw
    : "explore";
  const brRaw = params.get("breakdown");
  const breakdown = ["overall", "age", "race", "housing", "health", "metro"].includes(
    brRaw,
  )
    ? brRaw
    : "overall";
  const dmRaw = params.get("decomp");
  const decompMode = [
    "shapley",
    "waterfall",
    "trend_19",
    "trend_21",
    "trend_22",
    "marginal",
  ].includes(dmRaw)
    ? dmRaw
    : "shapley";
  const tabControls = Object.fromEntries(
    Object.entries(TAB_CONTROLS).map(([key, [, field, options]]) => [
      key,
      options.find((option) => String(option) === params.get(field)) ??
        options[0],
    ]),
  );

  // The page computes on CPS ASEC only, so a link written on Microcosm US
  // opens on CPS ASEC and says so.
  const dataset = "cps";
  const datasetNotice =
    params.get("dataset") === "microcosm" ? MICROCOSM_LINK_NOTICE : null;
  const year = Number(params.get("year") ?? 2025);
  const variant = params.get("variant");
  const validVariant =
    variant && !(dataset === "microcosm" && cpsOnlyVariants.has(variant));
  const preset = params.get("preset");
  const base = validVariant
    ? variantPresets[variant].apply(refData)
    : defaultSpecForPreset(preset ?? "spm", refData);
  const household = params.get("pool_household") === "true";
  // A base year without threshold tables would crash the engine, so read it
  // before the preset or variant return: every such link keeps the preset's
  // or variant's own base year and says why. "null" clears the base year
  // only when the preset or variant has none: a named anchored variant keeps
  // its own, as its links did before povcalc checked base years.
  let anchor = null;
  if (params.has("anchor_year")) {
    const raw = params.get("anchor_year");
    if (raw !== "null") {
      const supported = supportedAnchorYear(refData, raw);
      anchor = supported === null ? { unsupported: true } : { year: supported };
    } else if (base.anchor_year === null) {
      anchor = { year: null };
    }
  }
  let anchorNotice = anchor?.unsupported
    ? unsupportedAnchorNotice(refData, "it ignored this link's base year")
    : null;
  let multiplierNotice = null;
  const linkNotice = (...notices) =>
    [datasetNotice, valueNotice, anchorNotice, multiplierNotice, ...notices]
      .filter(Boolean)
      .join(" ") ||
    null;
  // CE threshold choices, like the base year, are read before the preset or
  // variant return, so a named link keeps the ones its measure can honor
  // and says which it dropped.
  const withCe = (spec) => {
    const ce = applyCeLinkChoices(
      params,
      spec,
      refData?.ce_choice_ratios,
      ceLive,
    );
    return {
      spec: ce.spec,
      moved: CE_CHOICE_FIELDS.some(([field]) => ce.spec[field] !== spec[field]),
      notice: ce.notice,
    };
  };
  // The loop below applies the link's base year and other fields to the
  // preset's or variant's spec.
  const next = { ...base };
  let changed = household;
  for (const [k, defVal] of Object.entries(base)) {
    if (!params.has(k) || CE_LINK_FIELDS.has(k)) continue;
    const raw = params.get(k);
    // The base year is null or a number depending on the preset, so it was
    // read above, before the type-based branches.
    if (k === "anchor_year") {
      if (anchor && "year" in anchor) {
        next[k] = anchor.year;
        changed = true;
      }
    } else if (typeof defVal === "boolean") {
      next[k] = raw === "true";
      changed = true;
    } else if (typeof defVal === "number") {
      const n = Number(raw);
      const finite = Number.isFinite(n);
      // Number() reads a blank value as 0, so a blank counts as invalid.
      const blank = !raw.trim();
      if (k === "threshold_multiplier" && (blank || !finite || n < 0)) {
        const shown = blank
          ? "blank"
          : raw.length > 24
            ? `${raw.slice(0, 24)}…`
            : raw;
        multiplierNotice =
          `A threshold multiplier must be a number of zero or more, so povcalc ` +
          `ignored this link's threshold multiplier (${shown}) ` +
          `and kept ${Math.round(defVal * 100)}%.`;
        continue;
      }
      // Other numeric fields keep their default when the link leaves them blank.
      if (blank) continue;
      if (finite) {
        next[k] = n;
        changed = true;
      }
    } else if (raw) {
      next[k] = raw;
      changed = true;
    }
  }
  if (household) Object.assign(next, SPM_POOLING, { pool_household: true });
  // The page wrote links that pair a base year with health insurance before it
  // stopped offering the two together.
  const annual = withoutHealthBaseYear(next);
  const healthNotice = annual === next
    ? null
    : healthBaseYearNotice("povcalc ignored this link's base year");
  const ce = withCe(annual);
  // Most named links ignore other fields. A custom measure keeps any CE
  // choices it can use and may name a published basket variant as its base.
  const editedBasket =
    changed &&
    params.get("custom") === "true" &&
    Object.values(BASKET_VARIANTS).includes(variant);
  if (!household && (validVariant || preset) && !ce.moved && !editedBasket) {
    const named = withCe(base);
    return {
      tab,
      breakdown,
      decompMode,
      ...tabControls,
      dataset,
      year,
      activePreset: validVariant ? null : preset,
      variantSelect: validVariant ? variant : "",
      // Choices the link's own fields rule out stay off the named measure.
      spec: normalizeEquivalenceScale(named.moved ? base : named.spec),
      fromUrl: true,
      // Named links ignore their sharing fields, as they ignore their
      // other fields, so the measure's own unit applies without a notice.
      notice: linkNotice(named.moved ? ce.notice : named.notice),
    };
  }
  if (ce.moved) changed = true;
  // The health notice covers a base year without threshold tables too.
  if (healthNotice) anchorNotice = null;
  const unit = household ? null : cpsSharingUnitFields(ce.spec);
  const notice = linkNotice(
    healthNotice,
    ce.notice,
    unit && sharingUnitLinkNotice(ce.spec, unit),
  );
  if (
    !changed &&
    !notice &&
    !params.has("year") &&
    !params.has("dataset") &&
    !params.has("tab") &&
    !params.has("breakdown")
  )
    return null;
  return {
    tab,
    breakdown,
    decompMode,
    ...tabControls,
    dataset,
    year,
    activePreset: changed ? null : "spm",
    variantSelect: "",
    // A link may pair the HHS guideline scale with another structure; store
    // and show the linear per-person scale instead. The component basket
    // applies it; the Orshansky structure uses its family matrix regardless.
    spec: normalizeEquivalenceScale({ ...ce.spec, ...unit }),
    fromUrl: true,
    notice,
  };
}

export function Wizard({
  step,
  setStep,
  dataset = "cps",
  householdNote,
  householdOptionLive = false,
  onRetryHousehold,
  onSwitchDataset,
  spec,
  activePreset,
  variantSelect,
  variantPresets,
  years,
  year,
  refData,
  versions = {},
  selectTopPreset,
  selectVariantPreset,
  updateToggle,
  setSpecBulk,
  onReset,
  canReset = false,
  onDone,
}) {
  const { taxModels, transferSources } = modelOptions(versions);
  const peVer = versions.policyengine_us || "not recorded";
  const mcRelease = versions.microcosm_release || "not recorded";
  const mcBuild = versions.microcosm_build || "not recorded";
  const [showCashDetails, setShowCashDetails] = useState(false);
  const savedCohabFlagsRef = useRef(null);
  const savedMoopBeforeHipmRef = useRef(true);
  // A new preset or a reset starts from that preset's defaults, so settings
  // saved under the last one must not come back later.
  function forgetSavedFlags() {
    savedCohabFlagsRef.current = null;
    savedMoopBeforeHipmRef.current = true;
  }
  const clampedStep = Math.max(0, Math.min(step, WIZARD_STEPS.length - 1));
  const current = WIZARD_STEPS[clampedStep];
  const isLast = clampedStep === WIZARD_STEPS.length - 1;
  const allIndices = useMemo(
    () => Object.entries(refData?.inflation_indices || {}),
    [refData],
  );
  const ceOtherNeedsMultiplier = refData.methods.ce_other_needs_multiplier.value;
  const linearIncrement = refData.methods.linear_per_person_increment.value;
  const akHiTable = refData.pe_parameters.derived.ak_hi_ratio_4p;
  // The engine reads the AK/HI ratio from the threshold's base year.
  const akHiYear =
    spec.anchor_year != null && akHiTable[spec.anchor_year]
      ? spec.anchor_year
      : year;
  const akHiRatios = akHiTable[akHiYear];
  const fplOptions = fplIncomeLimitOptions(refData, year);

  const unitMode = spec.pool_household
    ? "household"
    : spec.pool_cohabiting_partners
      ? "extended"
      : spec.pool_related_subfamilies
        ? "legal_family"
        : "split_subfamilies";

  function applyUnitMode(mode) {
    // The OPM presets already use this unit with a transfer source of their
    // own, so choosing it again must not rewrite their settings.
    if (mode === unitMode) return;
    if (mode === "extended" || mode === "household") {
      const restored = savedCohabFlagsRef.current || {};
      savedCohabFlagsRef.current = null;
      setSpecBulk((prev) => ({
        ...prev,
        ...restored,
        ...SPM_POOLING,
        pool_household: mode === "household",
      }), { choseUnit: true });
    } else if (mode === "legal_family") {
      if (spec.pool_cohabiting_partners) {
        savedCohabFlagsRef.current = {
          transfer_source: spec.transfer_source,
          include_housing_subsidies: spec.include_housing_subsidies,
          include_school_lunch: spec.include_school_lunch,
          include_wic: spec.include_wic,
          include_broadband_subsidies: spec.include_broadband_subsidies,
          deduct_work_and_childcare: spec.deduct_work_and_childcare,
          deduct_child_support_paid: spec.deduct_child_support_paid,
        };
      }
      setSpecBulk((prev) => ({
        ...prev,
        pool_related_subfamilies: true,
        pool_cohabiting_partners: false,
        pool_foster_children: false,
        pool_unrelated_children_under_15: false,
        pool_household: false,
        exclude_unrelated_children_under_15: true,
        transfer_source:
          prev.transfer_source === "reported_receipt"
            ? "reported_dollars_only"
            : prev.transfer_source,
        include_housing_subsidies: false,
        include_school_lunch: false,
        include_wic: false,
        include_broadband_subsidies: false,
        deduct_work_and_childcare: false,
        deduct_child_support_paid: false,
      }));
    } else {
      if (spec.pool_cohabiting_partners) {
        savedCohabFlagsRef.current = {
          transfer_source: spec.transfer_source,
          include_housing_subsidies: spec.include_housing_subsidies,
          include_school_lunch: spec.include_school_lunch,
          include_wic: spec.include_wic,
          include_broadband_subsidies: spec.include_broadband_subsidies,
          deduct_work_and_childcare: spec.deduct_work_and_childcare,
          deduct_child_support_paid: spec.deduct_child_support_paid,
        };
      }
      setSpecBulk((prev) => ({
        ...prev,
        pool_related_subfamilies: false,
        pool_cohabiting_partners: false,
        pool_foster_children: false,
        pool_unrelated_children_under_15: false,
        pool_household: false,
        exclude_unrelated_children_under_15: true,
        transfer_source:
          prev.transfer_source === "reported_receipt"
            ? "reported_dollars_only"
            : prev.transfer_source,
        include_housing_subsidies: false,
        include_school_lunch: false,
        include_wic: false,
        include_broadband_subsidies: false,
        deduct_work_and_childcare: false,
        deduct_child_support_paid: false,
      }));
    }
  }

  const IN_KIND_KEY_SET = new Set(IN_KIND_ITEMS.map(([k]) => k));
  function setGroupAll(keys, value) {
    setSpecBulk((prev) => {
      const next = { ...prev };
      for (const k of keys) next[k] = value;
      // Only enabling in-kind programs requires switching to the full cohabiting unit
      if (value && keys.some((k) => IN_KIND_KEY_SET.has(k))) {
        next.pool_related_subfamilies = true;
        next.pool_cohabiting_partners = true;
        next.pool_foster_children = true;
        next.pool_unrelated_children_under_15 = true;
        next.exclude_unrelated_children_under_15 = false;
      }
      return next;
    });
  }

  const inkindOnCount = IN_KIND_ITEMS.filter(([k]) => spec[k]).length;
  const taxOnCount = TAX_ITEMS.filter(([k]) => spec[k]).length;
  const cashOnCount = CASH_ITEMS.filter(([k]) => spec[k]).length;

  function renderStep() {
    switch (current.id) {
      case "start":
        return (
          <div className="wiz-step-body">
            <p className="wiz-subtitle">
              Pick a standard measure as your baseline. Every choice updates the
              chart live.
            </p>
            <div className="wiz-card-stack">
              {STARTING_CARDS.map((card) => {
                const isSelected =
                  card.kind === "top"
                    ? activePreset === card.id && !variantSelect
                    : variantSelect === card.id;
                return (
                  <OptionCard
                    key={card.id}
                    selected={isSelected}
                    title={card.title}
                    description={card.description}
                    info={card.info}
                    onClick={() => {
                      forgetSavedFlags();
                      if (card.kind === "top") {
                        selectTopPreset(card.id);
                      } else {
                        selectVariantPreset(card.id);
                      }
                    }}
                  />
                );
              })}
            </div>
            <div className="wiz-subsection">
              <label className="wiz-label" htmlFor="wiz-variant-select">
                Or start from another research variant
              </label>
              <PeSelect
                id="wiz-variant-select"
                ariaLabel="Choose a research variant"
                className="w-full"
                value={variantSelect}
                placeholder="Choose a research variant…"
                onValueChange={(k) => {
                  if (!k) return;
                  forgetSavedFlags();
                  selectVariantPreset(k);
                }}
                options={Object.entries(variantPresets).map(([k, v]) => ({
                  value: k,
                  label: v.label,
                }))}
              />
            </div>
          </div>
        );

      case "data":
        return (
          <div className="wiz-step-body">
            <p className="wiz-subtitle">
              Choose the underlying US microdata file. The chart and poverty
              rate update live.
            </p>
            <div className="wiz-card-stack">
              <OptionCard
                selected={dataset === "cps"}
                title="CPS ASEC public-use microdata (2018–2025)"
                badge="Default"
                description="Census Bureau Annual Social and Economic Supplement (135k–180k persons a year, 0 arithmetic mismatches). Supports survey-reported benefits, Census Tax Model, NBER TAXSIM 35, and PolicyEngine US overlays."
                info={{
                  concept: "Official Census Bureau annual income and poverty survey (March CPS ASEC, survey years 2019–2026).",
                  method: "SHA-256 verified public-use CSV files (1,221,587 rows); OPM and SPM poverty status recomputed from the public-use person, family, household, and SPM unit columns with 0 arithmetic mismatches.",
                }}
                onClick={() => onSwitchDataset?.("cps")}
              />
              <OptionCard
                selected={dataset === "microcosm"}
                title="Microcosm US (2024–2025)"
                badge="Calibrated"
                description={`PolicyEngine's fused multi-survey population (${mcRelease}, build ${mcBuild}) calibrated to administrative totals. Uses PolicyEngine US to calculate taxes & transfers with calibrated take-up.`}
                info={{
                  concept: "Fused CPS + IRS PUF + ACS + SIPP + SCF population reweighted and calibrated to administrative tax and benefit totals.",
                  method: `All taxes, transfers, and SPM thresholds computed directly by PolicyEngine US (0/59,900 unit mismatches vs in_poverty).`,
                }}
                onClick={() => onSwitchDataset?.("microcosm")}
              />
            </div>
          </div>
        );

      case "unit":
        return (
          <div className="wiz-step-body">
            <p className="wiz-subtitle">
              Choose which household members pool income and share a poverty
              threshold.
            </p>
            <div className="wiz-card-stack">
              <OptionCard
                selected={unitMode === "extended"}
                title="Extended sharing unit (SPM)"
                badge="Default"
                description="Pools related family members together with cohabiting partners, foster children, and unrelated children under 15."
                info={{
                  concept: "SPM resource-sharing unit recognizing unmarried cohabiting partners, foster children, and unrelated children under 15.",
                  method:
                    dataset === "microcosm"
                      ? "Groups persons by spm_unit_id and includes unrelated children <15 in the poverty universe."
                      : "Groups persons by CPS ASEC SPM_ID and includes unrelated children <15 in the poverty universe.",
                }}
                onClick={() => applyUnitMode("extended")}
              />
              {householdOptionLive && dataset !== "microcosm" && (
                <OptionCard
                  selected={unitMode === "household"}
                  title="Whole household"
                  description={
                    "Pools everyone who lives in the household, including " +
                    "roommates, boarders, and other unrelated adults and " +
                    "their families."
                  }
                  info={{
                    concept:
                      "The 2023 National Academies panel recommends moving " +
                      "the poverty measure toward the household as the " +
                      "sharing unit.",
                    method:
                      "Adds up the selected resources of every SPM unit in " +
                      "a CPS ASEC household (PH_SEQ) and applies the " +
                      "selected threshold rules to the whole household's " +
                      "size and composition, with the age, tenure and " +
                      "location of the householder's SPM unit. Under the " +
                      "default SPM settings, a household with one SPM unit " +
                      "keeps its published threshold, and a household with " +
                      "several SPM units gets one threshold from its " +
                      "combined size and composition, with the " +
                      "householder's tenure and geographic adjustment. " +
                      "Group-quarters households are not pooled.",
                  }}
                  disabledNote={householdNote}
                  onClick={() => applyUnitMode("household")}
                />
              )}
              {/* The card itself is a button, so the retry sits beside it. */}
              {householdOptionLive &&
                dataset !== "microcosm" &&
                householdNote &&
                onRetryHousehold && (
                  <p className="wiz-note">
                    <button
                      type="button"
                      className="text-btn"
                      style={{ padding: 0, textDecoration: "underline" }}
                      onClick={onRetryHousehold}
                    >
                      Retry the download
                    </button>
                  </p>
                )}
              <OptionCard
                selected={unitMode === "legal_family"}
                title="Legal family only (OPM)"
                description="Pools people related by birth, marriage, or adoption; evaluates cohabiting partners separately and excludes unrelated children under 15. Keeps SNAP & LIHEAP: from reported household dollars, or from PolicyEngine US if you use its transfers."
                info={{
                  concept: "Official Poverty Measure legal family (related by birth, marriage, or adoption; unrelated individuals evaluated alone).",
                  method: "Merges CPS ASEC related subfamilies (FTYPE == 3) into primary families (FTYPE == 1) and applies POV_UNIV == 1 (excludes unrelated children <15). Taxes, MOOP, SNAP, and LIHEAP are available for these families; Census SPM-unit-only imputed benefits & work/childcare are suspended until extended pooling is restored.",
                }}
                onClick={() => applyUnitMode("legal_family")}
              />
              {dataset !== "microcosm" ? (
                <OptionCard
                  selected={unitMode === "split_subfamilies"}
                  title="Split related subfamilies"
                  description="Evaluates related subfamilies (e.g., an adult child and their children living with parents) as separate units instead of pooling into the primary family."
                  info={{
                    concept: "Tests sensitivity to intrahousehold resource sharing by not pooling related subfamilies with the primary householder's family.",
                    method: "Splits CPS ASEC related subfamilies (A_FAMTYP == 3) using A_FAMNUM instead of pooling them into the primary family.",
                  }}
                  onClick={() => applyUnitMode("split_subfamilies")}
                />
              ) : (
                <p className="wiz-note">
                  Microcosm US models extended SPM units and legal families (related
                  subfamilies are pooled into legal families).
                </p>
              )}
            </div>
            {!spec.pool_cohabiting_partners && (
              <p className="wiz-note" style={{ marginTop: 8 }}>
                In CPS ASEC, Census publishes imputed housing, school lunch, WIC, broadband,
                work/childcare, and child support paid only at the cohabiting-unit (<code>SPM_ID</code>)
                level, so those fields are suspended until you select Extended or Whole household.
                {spec.transfer_source === "reported_dollars_only" && (
                  <>{" "}SNAP and LIHEAP use reported household dollars (<code>HFDVAL</code>/<code>HENGVAL</code>).</>
                )}
              </p>
            )}
          </div>
        );

      case "resources":
        return (
          <div className="wiz-step-body">
            <p className="wiz-subtitle">
              Choose which non-cash benefits, taxes, and microsimulation models
              count in family resources.
            </p>

            <div className="wiz-subsection">
              <div className="wiz-subhead">
                <span className="wiz-label">
                  In-kind benefits ({inkindOnCount}/{IN_KIND_ITEMS.length})
                </span>
                <div className="wiz-mini-actions">
                  <button
                    type="button"
                    className="text-btn"
                    onClick={() =>
                      setGroupAll(
                        IN_KIND_ITEMS.map(([k]) => k),
                        true,
                      )
                    }
                  >
                    All
                  </button>
                  <button
                    type="button"
                    className="text-btn"
                    onClick={() =>
                      setGroupAll(
                        IN_KIND_ITEMS.map(([k]) => k),
                        false,
                      )
                    }
                  >
                    None
                  </button>
                </div>
              </div>
              <div className="wiz-chip-group">
                {IN_KIND_ITEMS.map(([k, lbl]) => (
                  <span className="pov-label-tip" key={k}>
                    <ToggleChip
                      selected={spec[k]}
                      onClick={() => updateToggle(k, !spec[k])}
                    >
                      {lbl}
                    </ToggleChip>
                    {k === "include_housing_subsidies" && <InfoTip {...HOUSING_SUBSIDY_INFO} />}
                  </span>
                ))}
              </div>
            </div>

            <div className="wiz-subsection">
              <div className="wiz-subhead">
                <span className="wiz-label">
                  Taxes &amp; credits ({taxOnCount}/{TAX_ITEMS.length})
                </span>
                <div className="wiz-mini-actions">
                  <button
                    type="button"
                    className="text-btn"
                    onClick={() =>
                      setGroupAll(
                        TAX_ITEMS.map(([k]) => k),
                        true,
                      )
                    }
                  >
                    All
                  </button>
                  <button
                    type="button"
                    className="text-btn"
                    onClick={() =>
                      setGroupAll(
                        TAX_ITEMS.map(([k]) => k),
                        false,
                      )
                    }
                  >
                    None
                  </button>
                </div>
              </div>
              <div className="wiz-chip-group">
                {TAX_ITEMS.map(([k, lbl]) => (
                  <ToggleChip
                    key={k}
                    selected={spec[k]}
                    onClick={() => updateToggle(k, !spec[k])}
                  >
                    {lbl}
                  </ToggleChip>
                ))}
              </div>
            </div>

            {dataset === "microcosm" ? (
              <div className="wiz-subsection">
                <span className="wiz-label">Tax &amp; transfer model</span>
                <div className="wiz-chip-group">
                  <span className="wiz-info-badge">PolicyEngine US</span>
                  <span className="wiz-info-badge">Calibrated take-up</span>
                </div>
                <p className="wiz-note">
                  Microcosm ({mcRelease} · {mcBuild}) fuses CPS, IRS PUF, ACS,
                  SIPP &amp; SCF with calibrated administrative take-up.
                  Survey-reported Census values do not apply to PUF replicates,
                  so all taxes and transfers are calculated via PolicyEngine US.
                </p>
              </div>
            ) : (
              <>
                <div className="wiz-subsection">
                  <span className="wiz-label pov-label-tip">
                    Tax model
                    <InfoTip
                      title="Tax microsimulation model"
                      concept="Because CPS ASEC does not ask respondents for their tax returns, taxes and refundable credits (EITC, ACTC) are simulated by a tax model."
                      method={`Census Tax Model uses exact CPS ASEC columns (SPM_FEDTAXBC, SPM_EITC, SPM_ACTC, SPM_STTAX, SPM_FICA). ${taxsimMethod(versions)} ${taxsimCoverage(versions)}. PolicyEngine US (${peVer}) covers 2021–2025 on TAX_ID units (it covers income tax in DC and every state that has one; splits interest, dividends, and capital gains using annual IRS SOI totals and disaggregates pensions, withdrawals, survivor, and disability pay by CPS source codes).`}
                    />
                  </span>
                  <div className="wiz-chip-group">
                    {taxModels.map(({ value, label }) => (
                      <ToggleChip
                        key={value}
                        selected={spec.tax_model === value}
                        onClick={() => updateToggle("tax_model", value)}
                      >
                        {label}
                      </ToggleChip>
                    ))}
                  </div>
                  {spec.tax_model === "policyengine" && (
                    <p className="wiz-note">
                      Federal, state, and payroll taxes calculated on CPS ASEC
                      units with <code>policyengine-us {peVer}</code> (2021–2025).
                    </p>
                  )}
                </div>

                <div className="wiz-subsection">
                  <span className="wiz-label pov-label-tip">
                    Transfer source
                    <InfoTip {...transferHelp(versions)} />
                  </span>
                  <div className="wiz-chip-group">
                    {transferSources.map(({ value, label }) => (
                      <ToggleChip
                        key={value}
                        selected={spec.transfer_source === value}
                        onClick={() => updateToggle("transfer_source", value)}
                      >
                        {label}
                      </ToggleChip>
                    ))}
                  </div>
                  {spec.transfer_source === "reported_dollars_only" && (
                    <p className="wiz-note">
                      Counts the dollars people report for cash benefits, SNAP
                      and energy help. Housing help, school lunch, WIC and
                      broadband count as $0.
                    </p>
                  )}
                  {spec.transfer_source === "policyengine" && (
                    <p className="wiz-note">
                      SNAP, SSI, TANF, WIC &amp; school lunch calculated with{" "}
                      <code>policyengine-us {peVer}</code> (2024–2025), which{" "}
                      {takeUp(versions).rule}. {takeUp(versions).kept}{" "}
                      start from their CPS ASEC values.
                    </p>
                  )}
                </div>
              </>
            )}

            <div className="wiz-subsection">
              <button
                type="button"
                className="text-btn"
                style={{ paddingLeft: 0 }}
                onClick={() => setShowCashDetails((v) => !v)}
              >
                {showCashDetails
                  ? `Hide cash transfer counterfactuals (${cashOnCount}/${CASH_ITEMS.length}) −`
                  : `Cash transfer counterfactuals (${cashOnCount}/${CASH_ITEMS.length}) +`}
              </button>
              {showCashDetails && (
                <div className="wiz-chip-group" style={{ marginTop: 8 }}>
                  {CASH_ITEMS.map(([k, lbl]) => (
                    <ToggleChip
                      key={k}
                      selected={spec[k]}
                      onClick={() => updateToggle(k, !spec[k])}
                    >
                      {lbl}
                    </ToggleChip>
                  ))}
                </div>
              )}
            </div>
          </div>
        );

      case "expenses":
        return (
          <div className="wiz-step-body">
            <p className="wiz-subtitle">
              Subtract non-discretionary expenses or switch from MOOP deduction
              to health-inclusive accounting (HIPM).
            </p>

            <div className="wiz-subsection">
              <span className="wiz-label">Necessary expense deductions</span>
              <div className="wiz-card-stack">
                <OptionCard
                  selected={spec.deduct_medical_oop}
                  title="Medical out-of-pocket (MOOP)"
                  badge={spec.deduct_medical_oop ? "Deducted" : "Off"}
                  description="Subtracts insurance premiums (including Medicare Part B) and out-of-pocket medical care spending from resources."
                  info={{
                    concept: "SPM subtracts out-of-pocket medical spending and insurance premiums as non-discretionary expenses.",
                    method: "For full SPM units, uses the CPS ASEC's SPM_MEDXPNS, the unit's total of PHIP_VAL, PEMCPREM, PMED_VAL, and POTC_VAL. For family units, adds up the same four amounts for the family's members. PEMCPREM is a Medicare Part B premium simulated in the CPS ASEC.",
                  }}
                  onClick={() =>
                    updateToggle("deduct_medical_oop", !spec.deduct_medical_oop)
                  }
                />
                <OptionCard
                  selected={spec.deduct_work_and_childcare}
                  title="Work & childcare expenses"
                  badge={spec.deduct_work_and_childcare ? "Deducted" : "Off"}
                  description="Subtracts commuting and capped childcare costs for working adults."
                  info={{
                    concept: "SPM subtracts commuting costs and paid childcare needed to work, capped at the lower-earning spouse's/parent's earnings.",
                    method:
                      dataset === "microcosm"
                        ? "Uses PolicyEngine US spm_unit_capped_work_childcare_expenses (or uncapped spm_unit_work_expenses + spm_unit_pre_subsidy_childcare_expenses)."
                        : "Uses exact CPS ASEC SPM_CAPWKCCXPNS (or uncapped SPM_WKXPNS + SPM_CHILDCAREXPNS).",
                  }}
                  onClick={() =>
                    updateToggle(
                      "deduct_work_and_childcare",
                      !spec.deduct_work_and_childcare,
                    )
                  }
                />
                <OptionCard
                  selected={spec.deduct_child_support_paid}
                  title="Child support paid"
                  badge={spec.deduct_child_support_paid ? "Deducted" : "Off"}
                  description="Subtracts court-ordered child support paid to another household."
                  info={{
                    concept: "Avoids double-counting child support transfers across paying and receiving households.",
                    method:
                      dataset === "microcosm"
                        ? "Uses PolicyEngine US child_support_expense."
                        : "Uses exact CPS ASEC SPM_CHILDSUPPD.",
                  }}
                  onClick={() =>
                    updateToggle(
                      "deduct_child_support_paid",
                      !spec.deduct_child_support_paid,
                    )
                  }
                />
              </div>
            </div>

            <div className="wiz-subsection">
              <span className="wiz-label">Health-inclusive accounting</span>
              <div className="wiz-card-stack">
                <OptionCard
                  selected={
                    spec.include_health_insurance_benefit &&
                    spec.include_health_insurance_need
                  }
                  title="Health-inclusive accounting (HIPM)"
                  badge={
                    !healthAccounting(spec)
                      ? "Off"
                      : halfHealthNote(spec)
                        ? "Half on"
                        : "On"
                  }
                  description="povcalc's public-use HIPM approximation: adds an ACA SLCSP / CMS Medicare health need to the threshold and net insurance benefit to resources (toggling on turns off MOOP deduction and any base year)."
                  info={{
                    concept: "Korenman–Remler / Census SEHSD Health-Inclusive Poverty Measure: values health insurance coverage in resources and adds basic coverage need to the threshold.",
                    method: "51-state ACA SLCSP age-40 premiums, adjusted to other ages by CMS's default curve or the MA or DC curve, with per-person NY and VT rates in place of family tiers (federal 3-child <21 cap, applied to the NY and VT approximation too); statutory CMS Medicare Part B+D base premiums for 65+/Medicare; a full-year benefit for anyone insured during the year; subtracts reported premiums (PHIP_VAL) plus the Medicare Part B premiums simulated in the CPS ASEC (PEMCPREM) and non-premium MOOP, in full for the uninsured and, for insured people, capped at the statutory ACA OOP max, the CMS MA MOOP cap, or $0 for Medicaid, CHIP, or other means-tested coverage. Census uses rating-area benchmark plans, the average government contribution to Medicare plus a drug plan, zero value for unsubsidized coverage, part-year benefits for part-year Medicaid, and capped premium spending. The all-person poverty rate is within 0.20 pp of the rates in Census's HIPM working papers (2022–2024); uses state-average SLCSP because county is suppressed for over half of CPS ASEC public-use households. The deep-poverty and below-200% lines and the threshold multiplier scale only the non-health part of the threshold and add the full need, as Census does for its poverty ratios. Census publishes no HIPM poverty gap; povcalc measures it as a share of the non-health part. " + HIPM_PREMIUMS,
                  }}
                  onClick={() => {
                    const nextOn = !(
                      spec.include_health_insurance_benefit &&
                      spec.include_health_insurance_need
                    );
                    if (nextOn) {
                      savedMoopBeforeHipmRef.current = spec.deduct_medical_oop;
                    }
                    setSpecBulk((prev) => ({
                      ...prev,
                      include_health_insurance_benefit: nextOn,
                      include_health_insurance_need: nextOn,
                      deduct_medical_oop: nextOn
                        ? false
                        : savedMoopBeforeHipmRef.current,
                    }));
                  }}
                />
                {halfHealthNote(spec) && <p className="wiz-note">{halfHealthNote(spec)}</p>}
              </div>
            </div>
          </div>
        );

      case "threshold":
        return (
          <div className="wiz-step-body">
            <p className="wiz-subtitle">
              Configure the needs basket, geographic adjustment, equivalence
              scale, and base-year anchoring.
            </p>

            <div className="wiz-subsection">
              <span className="wiz-label pov-label-tip">
                Threshold structure
                <InfoTip
                  title="Threshold structure"
                  concept="How the baseline poverty line is constructed before equivalence scaling and geographic adjustment."
                  method="The component basket follows the share of median spending you pick. “As published by Census” starts from each year's published SPM thresholds. At 82% with the standard basket, unit, tenure, scale and rent adjustment and no base year, the corrected series uses the corrected thresholds Census published for 2019–2024 and Census's original ones for 2018 and 2025. For other choices, povcalc uses BLS's corrected tables for 2019 Revised–2025 and reconstructs spending components for 2018. Orshansky 1963 food (×3) uses official Census 48-cell OPM matrices. HHS linear guideline uses official Federal Register FPL schedules."
                />
              </span>
              <div className="wiz-chip-group">
                {Object.entries(STRUCTURE_LABELS).map(([k, lbl]) => (
                  <ToggleChip
                    key={k}
                    selected={spec.threshold_structure === k}
                    onClick={() => updateToggle("threshold_structure", k)}
                  >
                    {lbl}
                  </ToggleChip>
                ))}
              </div>
            </div>

            {spec.threshold_structure === "component_basket" && (
              <>
                <div className="wiz-subsection">
                  <span className="wiz-label pov-label-tip">
                    CE threshold method
                    <InfoTip
                      title="BLS Consumer Expenditure (CE) basket"
                      concept="BLS builds SPM thresholds from five years of Consumer Expenditure Interview Survey data. Since the revised 2019 thresholds, the basket includes food, clothing, shelter, utilities, telephone and home internet (FCSUti). The thresholds first published for 2018 and 2019 used food, clothing, shelter and utilities (FCSU), with telephone in utilities and no internet."
                      method="With the housing tenure split on, renters, owners with a mortgage and owners without one each get their own threshold, because their shelter and utility costs differ. With it off, everyone starts from one national amount for all tenures. Under “As published by Census”, the local rent adjustment still differs by tenure, so similar families in one area can have different thresholds."
                    />
                  </span>
                  <div className="wiz-chip-group">
                    <ToggleChip
                      selected={spec.housing_tenure_split}
                      onClick={() =>
                        updateToggle(
                          "housing_tenure_split",
                          !spec.housing_tenure_split,
                        )
                      }
                    >
                      Housing tenure split
                    </ToggleChip>
                  </div>
                </div>

                <div className="wiz-two-col">
                  <div className="field" style={{ marginBottom: 0 }}>
                    <label className="pov-label-tip">
                      Share of median spending
                      <InfoTip {...CE_SHARE_INFO} />
                    </label>
                    <PeSelect
                      ariaLabel="Share of median spending"
                      className="w-full"
                      size="sm"
                      value={ceShareValue(spec, refData)}
                      onValueChange={(v) =>
                        setSpecBulk((prev) => withCeShare(prev, v, refData))
                      }
                      options={ceShareOptions(refData)}
                    />
                  </div>
                  <div className="field" style={{ marginBottom: 0 }}>
                    <label>Other-needs multiplier</label>
                    <PeSelect
                      ariaLabel="Other-needs multiplier"
                      className="w-full"
                      size="sm"
                      value={String(spec.other_needs_multiplier)}
                      onValueChange={(v) =>
                        updateToggle("other_needs_multiplier", Number(v))
                      }
                      options={[
                        { value: "1", label: "1.00× (None)" },
                        { value: "1.15", label: "1.15× (NAS low)" },
                        {
                          value: String(ceOtherNeedsMultiplier),
                          label: `${ceOtherNeedsMultiplier.toFixed(2)}× (BLS standard)`,
                        },
                        { value: "1.25", label: "1.25× (NAS high)" },
                      ]}
                    />
                  </div>
                </div>
              </>
            )}

            <div className="wiz-subsection">
              <span className="wiz-label pov-label-tip">
                Geographic adjustment
                <InfoTip
                  title="Geographic cost-of-living adjustment"
                  concept="Adjusts the housing share of the threshold for local rent differences across metropolitan areas and states."
                  method={`${rentIndexMethod()} The Alaska and Hawaii option uses the exact HHS schedules for FPL. For other thresholds it uses the ratios of each state's four-person HHS guideline to the contiguous guideline in the threshold's base year, ${akHiYear} here (${akHiRatios.AK.toFixed(4)}× for Alaska and ${akHiRatios.HI.toFixed(4)}× for Hawaii).`}
                />
              </span>
              <div className="wiz-chip-group">
                {Object.entries(GEO_LABELS).map(([k, lbl]) => (
                  <ToggleChip
                    key={k}
                    selected={spec.geographic_adjustment === k}
                    onClick={() => updateToggle("geographic_adjustment", k)}
                  >
                    {lbl}
                  </ToggleChip>
                ))}
              </div>
            </div>

            <div className="wiz-two-col">
              <div className="field" style={{ marginBottom: 0 }}>
                <label className="pov-label-tip">
                  Equivalence scale
                  <InfoTip
                    title="Equivalence scale"
                    concept="Adjusts the 2-adult, 2-child reference threshold for sharing-unit size and adult/child composition."
                    method={`You can choose a scale for the component basket. Betson 3-parameter matches exact Census SPM_EQUIVSCALE. 1995 NAS uses (A + 0.7K)^0.7 / 3.4^0.7. Linear per-person adds ${linearIncrement} per extra person before normalization. The other two structures have their own: Orshansky 1963 food (×3) uses the official Census 48-cell family matrix, and the HHS guideline uses the published increment for the area and year, with increment-to-base ratios of 0.347 to 0.358 in 2018–2025.`}
                  />
                </label>
                <PeSelect
                  ariaLabel="Equivalence scale"
                  className="w-full"
                  size="sm"
                  value={appliedEquivalenceScale(spec)}
                  disabled={Boolean(fixedScaleReason(spec))}
                  onValueChange={(v) => updateToggle("equivalence_scale", v)}
                  options={scaleOptions(spec)}
                />
                {fixedScaleReason(spec) && (
                  <p className="wiz-note">{fixedScaleReason(spec)}</p>
                )}
              </div>
              <div className="field" style={{ marginBottom: 0 }}>
                <label>Threshold multiplier</label>
                <PeSelect
                  ariaLabel="Threshold multiplier"
                  className="w-full"
                  size="sm"
                  value={String(spec.threshold_multiplier)}
                  onValueChange={(v) =>
                    updateToggle("threshold_multiplier", Number(v))
                  }
                  options={[
                    { value: "0.5", label: "50% (Deep poverty)" },
                    { value: "1", label: "100% (Standard)" },
                    fplOptions.snap,
                    { value: "1.38", label: "138% (Medicaid)" },
                    fplOptions.wic,
                    { value: "2", label: "200%" },
                  ]}
                />
              </div>
            </div>

            <div className="wiz-subsection">
              <span className="wiz-label pov-label-tip">
                Base-year anchoring
                <InfoTip {...ANCHOR_INFO} />
              </span>
              <div className="wiz-chip-group">
                <ToggleChip
                  selected={spec.anchor_year === null}
                  onClick={() => updateToggle("anchor_year", null)}
                >
                  Unanchored (annual)
                </ToggleChip>
                <ToggleChip
                  selected={spec.anchor_year !== null}
                  disabled={isHealthInclusive(spec)}
                  onClick={() =>
                    updateToggle("anchor_year", spec.anchor_year ?? 2019)
                  }
                >
                  Anchored to base year
                </ToggleChip>
              </div>
              {isHealthInclusive(spec) && (
                <p className="wiz-note">{HEALTH_BASE_YEAR_REASON}</p>
              )}
              {spec.anchor_year !== null && (
                <div className="wiz-two-col" style={{ marginTop: 10 }}>
                  <div className="field" style={{ marginBottom: 0 }}>
                    <label>Base year</label>
                    <PeSelect
                      ariaLabel="Base year"
                      className="w-full"
                      size="sm"
                      value={String(spec.anchor_year)}
                      onValueChange={(v) =>
                        updateToggle("anchor_year", Number(v))
                      }
                      options={years.map((yr) => ({
                        value: String(yr),
                        label: String(yr),
                      }))}
                    />
                  </div>
                  <div className="field" style={{ marginBottom: 0 }}>
                    <label className="pov-label-tip">
                      Inflation index
                      <InfoTip
                        title="FCSUti approximation"
                        method={refData.inflation_indices.fcsuti_cpi.note}
                      />
                    </label>
                    <PeSelect
                      ariaLabel="Inflation index"
                      className="w-full"
                      size="sm"
                      value={spec.inflation_index}
                      onValueChange={(v) => updateToggle("inflation_index", v)}
                      options={allIndices.map(([k, info]) => ({
                        value: k,
                        label: info.display_label ?? info.label,
                      }))}
                    />
                  </div>
                </div>
              )}
            </div>
          </div>
        );

      default:
        return null;
    }
  }

  return (
    <div className="wiz-container">
      <div className="wiz-progress-row">
        <span className="wiz-step-counter">
          {clampedStep + 1} / {WIZARD_STEPS.length}
        </span>
        <div className="wiz-progress-track">
          <div
            className="wiz-progress-fill"
            style={{
              width: `${((clampedStep + 1) / WIZARD_STEPS.length) * 100}%`,
            }}
          />
        </div>
        {onReset && canReset && (
          <button
            type="button"
            className="text-btn"
            style={{ fontSize: "0.78rem", flexShrink: 0 }}
            onClick={() => {
              forgetSavedFlags();
              onReset();
            }}
            title="Reset wizard to default CPS ASEC SPM baseline"
          >
            Reset
          </button>
        )}
      </div>

      <div className="wiz-step-pills" role="tablist" aria-label="Wizard steps">
        {WIZARD_STEPS.map((s, idx) => (
          <button
            key={s.id}
            type="button"
            role="tab"
            aria-selected={idx === clampedStep}
            className={`wiz-step-pill${idx === clampedStep ? " active" : idx < clampedStep ? " visited" : ""}`}
            onClick={() => setStep(idx)}
          >
            {idx + 1}. {s.short}
          </button>
        ))}
      </div>

      <h3 className="wiz-title">{current.title}</h3>
      {renderStep()}

      <div className="wiz-footer">
        <button
          type="button"
          className="wiz-btn-secondary"
          disabled={clampedStep === 0}
          onClick={() => setStep(Math.max(0, clampedStep - 1))}
        >
          ← Back
        </button>
        <button
          type="button"
          className="wiz-btn-primary"
          onClick={() => {
            if (isLast) onDone();
            else setStep(clampedStep + 1);
          }}
        >
          {isLast ? "Review summary" : "Next →"}
        </button>
      </div>
    </div>
  );
}

/** The name of the measure on show: its preset's, its variant's or custom. */
export function measureLabel(activePreset, variantSelect, variantPresets) {
  if (variantSelect) return variantPresets[variantSelect]?.label || variantSelect;
  if (!activePreset) return "Custom measure";
  return STARTING_CARDS.find((c) => c.id === activePreset)?.title ||
    activePreset.toUpperCase();
}

export function WizardSummary({
  dataset = "cps",
  spec,
  year,
  baseYear,
  activePreset,
  variantSelect,
  variantPresets,
  refData,
  versions = {},
  copyLinkStatus,
  onCopyLink,
  onReset,
  onEditStep,
  onSwitchAllControls,
}) {
  const { taxModels, transferSources } = modelOptions(versions);
  const peVer = versions.policyengine_us || "not recorded";
  const mcRelease = versions.microcosm_release || "not recorded";
  const presetLabel = measureLabel(activePreset, variantSelect, variantPresets);

  const unitSummary = spec.pool_household
    ? "Whole household"
    : spec.pool_cohabiting_partners
      ? "Extended sharing unit (SPM)"
      : spec.pool_related_subfamilies
        ? "Legal family only (OPM)"
        : "Split related subfamilies";

  const activeInkind = IN_KIND_ITEMS.filter(([k]) => spec[k]).map(([, l]) => l);
  const activeTax = TAX_ITEMS.filter(([k]) => spec[k]).map(([, l]) => l);
  const activeExpenses = [
    spec.deduct_medical_oop && "Medical OOP",
    spec.deduct_work_and_childcare && "Work & childcare",
    spec.deduct_child_support_paid && "Child support paid",
  ].filter(Boolean);

  const inflationLabel =
    refData?.inflation_indices?.[spec.inflation_index]?.display_label ||
    refData?.inflation_indices?.[spec.inflation_index]?.label ||
    spec.inflation_index;
  const scale = appliedEquivalenceScale(spec);
  // CE choices stay selected when the thresholds' base year (the anchor
  // year, or the reference year unanchored) or their cell refuses them, so
  // the summary says why beside them, as the results do.
  const ceNotice =
    refData && baseYear != null
      ? ceChoiceRatios(refData, baseYear, spec)?.notice
      : null;

  return (
    <div className="wiz-summary">
      <div className="wiz-summary-head">
        <div>
          <div className="section-title" style={{ marginBottom: 4 }}>
            Your measure
          </div>
          <h3 className="wiz-title" style={{ margin: 0 }}>
            {presetLabel}
          </h3>
        </div>
        <div className="wiz-summary-actions">
          {onReset && (
            <button
              type="button"
              className="wiz-btn-secondary sm"
              onClick={onReset}
              title="Reset wizard to default CPS ASEC SPM baseline"
            >
              Reset
            </button>
          )}
          <button
            type="button"
            className="wiz-btn-secondary sm"
            onClick={onCopyLink}
          >
            {copyLinkStatus === "copied" ? "Copied link" : "Copy link"}
          </button>
          <button
            type="button"
            className="wiz-btn-primary sm"
            onClick={() => onEditStep(0)}
          >
            Edit selections
          </button>
        </div>
      </div>

      <div className="wiz-summary-card">
        <div className="wiz-summary-section">
          <div className="wiz-summary-sec-head">
            <span>Sharing unit</span>
            <button
              type="button"
              className="text-btn"
              onClick={() => onEditStep(1)}
            >
              Edit
            </button>
          </div>
          <div className="wiz-summary-row">
            <span>Pooling rule</span>
            <strong>{unitSummary}</strong>
          </div>
        </div>

        <div className="wiz-summary-section">
          <div className="wiz-summary-sec-head">
            <span>Income, taxes &amp; transfers</span>
            <button
              type="button"
              className="text-btn"
              onClick={() => onEditStep(2)}
            >
              Edit
            </button>
          </div>
          <div className="wiz-summary-row">
            <span>In-kind benefits</span>
            <strong>
              {activeInkind.length === 0
                ? "None"
                : activeInkind.length === IN_KIND_ITEMS.length
                  ? "All 6 programs"
                  : activeInkind.join(", ")}
            </strong>
          </div>
          <div className="wiz-summary-row">
            <span>Taxes &amp; credits</span>
            <strong>
              {activeTax.length === 0
                ? "Pre-tax (none)"
                : activeTax.length === TAX_ITEMS.length
                  ? "Full after-tax"
                  : `${activeTax.length}/${TAX_ITEMS.length} active`}
            </strong>
          </div>
          <div className="wiz-summary-row">
            <span>Tax model</span>
            <strong>
              {dataset === "microcosm"
                ? "PolicyEngine US"
                : spec.tax_model === "policyengine"
                  ? `policyengine-us ${peVer}`
                  : taxModels.find((o) => o.value === spec.tax_model)?.label || spec.tax_model}
            </strong>
          </div>
          <div className="wiz-summary-row">
            <span>Transfer source</span>
            <strong>
              {dataset === "microcosm"
                ? "PolicyEngine US (calibrated)"
                : spec.transfer_source === "policyengine"
                  ? `policyengine-us ${peVer} (modeled, ${takeUp(versions).label})`
                  : transferSources.find((o) => o.value === spec.transfer_source)?.label ||
                    spec.transfer_source}
            </strong>
          </div>
        </div>

        <div className="wiz-summary-section">
          <div className="wiz-summary-sec-head">
            <span>Expenses &amp; health</span>
            <button
              type="button"
              className="text-btn"
              onClick={() => onEditStep(3)}
            >
              Edit
            </button>
          </div>
          <div className="wiz-summary-row">
            <span>Deductions</span>
            <strong>
              {activeExpenses.length ? activeExpenses.join(", ") : "None"}
            </strong>
          </div>
          <div className="wiz-summary-row">
            <span>Non-cash flows</span>
            <strong>
              {healthAccounting(spec) ?? "None"}
            </strong>
          </div>
        </div>

        <div className="wiz-summary-section">
          <div className="wiz-summary-sec-head">
            <span>Threshold &amp; anchoring</span>
            <button
              type="button"
              className="text-btn"
              onClick={() => onEditStep(4)}
            >
              Edit
            </button>
          </div>
          <div className="wiz-summary-row">
            <span>Structure</span>
            <strong>
              {STRUCTURE_LABELS[spec.threshold_structure] ||
                spec.threshold_structure}
            </strong>
          </div>
          {spec.threshold_structure === "component_basket" && (
            <div className="wiz-summary-row">
              <span>CE basket</span>
              <strong>
                {ceShareLabel(spec, refData, year)}
              </strong>
            </div>
          )}
          {spec.threshold_structure === "component_basket" &&
            ceChoiceLabels(spec, refData?.ce_choice_ratios).length > 0 && (
              <div className="wiz-summary-row">
                <span>CE choices</span>
                <strong>
                  {ceChoiceLabels(spec, refData?.ce_choice_ratios).join("; ")}
                </strong>
              </div>
            )}
          {ceNotice && <p className="wiz-note">{ceNotice}</p>}
          <div className="wiz-summary-row">
            <span>Geography</span>
            <strong>
              {GEO_LABELS[spec.geographic_adjustment] ||
                spec.geographic_adjustment}
            </strong>
          </div>
          <div className="wiz-summary-row">
            <span>Equivalence scale</span>
            <strong>
              {SCALE_LABELS[scale] || scale}
            </strong>
          </div>
          <div className="wiz-summary-row">
            <span>Multiplier</span>
            <strong>{Math.round(spec.threshold_multiplier * 100)}%</strong>
          </div>
          <div className="wiz-summary-row">
            <span>Anchoring</span>
            <strong>
              {spec.anchor_year
                ? `${spec.anchor_year} base (${inflationLabel})`
                : "Unanchored"}
            </strong>
          </div>
        </div>
      </div>

      <button
        type="button"
        className="text-btn"
        style={{ paddingLeft: 0 }}
        onClick={onSwitchAllControls}
      >
        Switch to All controls sidebar →
      </button>
    </div>
  );
}
