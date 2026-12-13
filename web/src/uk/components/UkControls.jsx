import React from "react";
import { InfoTip } from "../../components/InfoTip.jsx";
import { PeSelect } from "../../components/PeSelect.jsx";
import { codeLabel, isFiniteNumber } from "./ukData.jsx";

// Field labels follow section 2.1 of the UK design. The values offered are
// the grammar's enums; every number (shares, lines, weights) comes from
// the presets or the reference data, never from this file.

export const MARKET_FIELDS = [
  ["include_employment_income", "Employment income"],
  [
    "include_self_employment_income",
    "Self-employment income (net of trading losses)",
  ],
  [
    "include_investment_income",
    "Investment income (interest, dividends, property)",
  ],
  ["include_private_pension_income", "Private pensions"],
  ["include_private_transfers", "Maintenance and private transfers"],
];

export const STATE_FIELDS = [
  ["include_state_pension", "State Pension"],
  ["include_universal_credit", "Universal Credit"],
  [
    "include_legacy_means_tested",
    "Legacy means-tested benefits and tax credits",
  ],
  ["include_pension_credit", "Pension Credit"],
  ["include_child_benefit", "Child Benefit"],
  ["include_scottish_child_payment", "Scottish Child Payment"],
  [
    "include_disability_benefits",
    "Extra-costs disability benefits (PIP, DLA, Attendance Allowance)",
  ],
  ["include_carer_benefits", "Carer benefits"],
  [
    "include_contributory_benefits",
    "Contributory benefits and statutory pay",
  ],
  [
    "include_other_benefits",
    "Other benefits (Winter Fuel, cost of living and energy support)",
  ],
  ["include_council_tax_support", "Council Tax Support"],
  [
    "include_inkind_benefits",
    "In-kind benefits (free school meals, TV licence, Healthy Start)",
  ],
];

export const DEDUCTION_FIELDS = [
  ["deduct_income_tax", "Income tax"],
  ["deduct_national_insurance", "National Insurance"],
  ["deduct_council_tax", "Council tax and domestic rates"],
  ["deduct_pension_contributions", "Pension contributions"],
  ["deduct_student_loan_repayments", "Student loan repayments"],
  ["deduct_maintenance_paid", "Maintenance and child payments made"],
  ["reset_negative_bhc_to_zero", "Reset negative BHC income to zero (HBAI)"],
];

export const COST_FIELDS = [
  ["deduct_childcare", "Deduct childcare costs"],
  ["deduct_energy_costs", "Deduct domestic energy costs"],
  ["add_liquid_assets", "Add liquid assets spread over the year"],
];

export const HOUSING_OPTIONS = [
  { value: "none", label: "Before housing costs (BHC)" },
  { value: "hbai", label: "After housing costs (AHC)" },
  {
    value: "hbai_plus_mortgage_capital",
    label: "AHC plus mortgage capital (SMC-style, approximation)",
  },
];

export const UNIT_OPTIONS = [
  { value: "household", label: "Household (HBAI)" },
  { value: "benefit_unit", label: "Benefit unit (experimental)" },
];

export const UNIVERSE_OPTIONS = [
  { value: "all", label: "All people" },
  { value: "children", label: "Children" },
  { value: "working_age", label: "Working-age adults" },
  { value: "pensioners", label: "Pensioners" },
];

export const NATIONS = ["uk", "england", "scotland", "wales", "northern_ireland"];

export const STRUCTURE_OPTIONS = [
  { value: "median_share", label: "Share of median income" },
  { value: "budget_standard", label: "Budget standard (MIS, destitution)" },
  { value: "expenditure_share", label: "Energy cost burden" },
];

export const ANCHOR_OPTIONS = [
  { value: "contemporary", label: "Contemporary median (relative)" },
  { value: "fye2025", label: "FYE 2025 median, fixed in real terms" },
  { value: "fye2011", label: "FYE 2011 median, fixed in real terms (statutory)" },
  { value: "bundle_year", label: "Model median in another year" },
];

export const SCALE_OPTIONS = [
  { value: "modified_oecd", label: "Modified OECD (BHC/AHC companion)" },
  { value: "modified_oecd_bhc", label: "Modified OECD, BHC weights" },
  { value: "modified_oecd_ahc", label: "Modified OECD, AHC weights" },
  { value: "oecd_original", label: "Original OECD" },
  { value: "square_root", label: "Square root of household size" },
  { value: "per_capita", label: "Per capita" },
  { value: "none", label: "None (household total)" },
  { value: "smc", label: "SMC scale (approximation)" },
];

/** Geography options: UK, the four nations, then ITL1 regions. */
export function geographyOptions(regionCodes) {
  const nations = NATIONS.map((n) => ({ value: n, label: codeLabel(n) }));
  const nationCodes = new Set(NATIONS.map((n) => n.toUpperCase()));
  const regions = (regionCodes || [])
    .filter((c) => !nationCodes.has(c) && c !== "UNKNOWN")
    .map((c) => ({ value: c, label: `${codeLabel(c)} (region)` }));
  return [...nations, ...regions];
}

/** Inflation index options from reference.json. */
export function indexOptions(refData) {
  return Object.entries(refData?.inflation_indices || {}).map(([k, v]) => ({
    value: k,
    label: v?.label || codeLabel(k),
  }));
}

function Accordion({ id, title, meta, openGroups, onToggleGroup, children }) {
  const open = openGroups?.has(id);
  return (
    <div className="accordion">
      <button
        type="button"
        className="accordion-trigger"
        aria-expanded={Boolean(open)}
        aria-controls={`uk-acc-${id}`}
        onClick={() => onToggleGroup(id)}
      >
        <span>{title}</span>
        <span className="accordion-meta">
          {meta} {open ? "−" : "+"}
        </span>
      </button>
      {open && (
        <div className="accordion-body" id={`uk-acc-${id}`}>
          {children}
        </div>
      )}
    </div>
  );
}

export function CheckList({ fields, spec, onField, idPrefix = "uk" }) {
  return fields.map(([key, label]) => (
    <label className="check-row" key={key} htmlFor={`${idPrefix}-${key}`}>
      <input
        id={`${idPrefix}-${key}`}
        type="checkbox"
        checked={Boolean(spec[key])}
        onChange={(e) => onField(key, e.target.checked)}
      />
      {label}
    </label>
  ));
}

function NumberField({ id, label, value, step, min, max, onChange, hint }) {
  return (
    <div className="field">
      <label htmlFor={id}>{label}</label>
      <input
        id={id}
        type="number"
        className="uk-number"
        value={isFiniteNumber(value) ? value : ""}
        step={step}
        min={min}
        max={max}
        onChange={(e) => {
          const v = Number(e.target.value);
          if (e.target.value !== "" && Number.isFinite(v)) onChange(v);
        }}
      />
      {hint && <div className="uk-hint">{hint}</div>}
    </div>
  );
}

/** Chips for the share values the presets use. */
export function ShareChips({ values, current, onPick, label }) {
  if (!values?.length) return null;
  return (
    <div className="wiz-chip-group" role="group" aria-label={label}>
      {values.map((v) => (
        <button
          key={v}
          type="button"
          className={`wiz-chip${current === v ? " active" : ""}`}
          aria-pressed={current === v}
          onClick={() => onPick(v)}
        >
          {Math.round(v * 1000) / 10}%
        </button>
      ))}
    </div>
  );
}

const countOn = (spec, fields) => fields.filter(([k]) => spec[k]).length;

/**
 * Every field of the UK measure grammar, grouped as in the design: unit and
 * universe, income components, costs, threshold, data.
 */
export function UkControls({
  spec,
  refData,
  onField,
  openGroups,
  onToggleGroup,
  shareOptions,
  budgetShareOptions,
  regionCodes,
  bundleYears,
  baseYear,
  year,
  smoothingYears,
}) {
  const structure = spec.threshold_structure || "median_share";
  return (
    <div className="uk-controls">
      <div className="section-title">Who and where</div>
      <div className="field">
        <label htmlFor="uk-universe">Headline group</label>
        <PeSelect
          id="uk-universe"
          ariaLabel="Headline group"
          size="sm"
          className="w-full"
          value={spec.universe}
          onValueChange={(v) => onField("universe", v)}
          options={UNIVERSE_OPTIONS}
        />
      </div>
      <div className="field">
        <label htmlFor="uk-geography" className="pov-label-tip">
          Geography
          <InfoTip
            title="Geography"
            concept="Restricts the people counted to one nation or ITL1 region."
            method="The median stays UK-wide unless you choose a local median, as HBAI's regional tables do."
          />
        </label>
        <PeSelect
          id="uk-geography"
          ariaLabel="Geography"
          size="sm"
          className="w-full"
          value={spec.geography}
          onValueChange={(v) => onField("geography", v)}
          options={geographyOptions(regionCodes)}
        />
      </div>
      {spec.geography !== "uk" && (
        <label className="check-row" htmlFor="uk-median-geo">
          <input
            id="uk-median-geo"
            type="checkbox"
            checked={spec.median_geography === "same_as_geography"}
            onChange={(e) =>
              onField(
                "median_geography",
                e.target.checked ? "same_as_geography" : "uk",
              )
            }
          />
          Use the median of this area, not the UK median
        </label>
      )}
      <div className="field">
        <label htmlFor="uk-unit" className="pov-label-tip">
          Income-sharing unit
          <InfoTip
            title="Income-sharing unit"
            concept="HBAI assumes everyone in a household shares income."
            method="The benefit unit (a single adult or couple and their dependent children) is offered as an experimental alternative; household-level costs go to the head's benefit unit."
          />
        </label>
        <PeSelect
          id="uk-unit"
          ariaLabel="Income-sharing unit"
          size="sm"
          className="w-full"
          value={spec.unit}
          onValueChange={(v) => onField("unit", v)}
          options={UNIT_OPTIONS}
        />
      </div>

      <div className="section-title">Income</div>
      <Accordion
        id="market"
        title="Market and private income"
        meta={`${countOn(spec, MARKET_FIELDS)}/${MARKET_FIELDS.length}`}
        openGroups={openGroups}
        onToggleGroup={onToggleGroup}
      >
        <CheckList fields={MARKET_FIELDS} spec={spec} onField={onField} />
      </Accordion>
      <Accordion
        id="state"
        title="State support"
        meta={`${countOn(spec, STATE_FIELDS)}/${STATE_FIELDS.length}`}
        openGroups={openGroups}
        onToggleGroup={onToggleGroup}
      >
        <CheckList fields={STATE_FIELDS} spec={spec} onField={onField} />
        <p className="uk-hint">
          Removing a benefit is a static "without this income" counterfactual:
          nobody's behaviour or other entitlements change.
        </p>
      </Accordion>
      <Accordion
        id="deductions"
        title="Taxes and deductions"
        meta={`${countOn(spec, DEDUCTION_FIELDS)}/${DEDUCTION_FIELDS.length}`}
        openGroups={openGroups}
        onToggleGroup={onToggleGroup}
      >
        <CheckList fields={DEDUCTION_FIELDS} spec={spec} onField={onField} />
      </Accordion>

      <div className="section-title">Costs</div>
      <div className="field">
        <label htmlFor="uk-housing" className="pov-label-tip">
          Housing costs
          <InfoTip
            title="Before or after housing costs"
            concept="AHC deducts rent, water and sewerage, mortgage interest, structural insurance and service charges."
            method="Exactly the five subtracts of policyengine-uk's hbai_household_net_income_ahc, after the BHC zero reset, so AHC income can be negative."
          />
        </label>
        <PeSelect
          id="uk-housing"
          ariaLabel="Housing costs"
          size="sm"
          className="w-full"
          value={spec.housing_costs}
          onValueChange={(v) => onField("housing_costs", v)}
          options={HOUSING_OPTIONS}
        />
      </div>
      <CheckList fields={COST_FIELDS} spec={spec} onField={onField} />

      <div className="section-title">Threshold</div>
      <div className="field">
        <label htmlFor="uk-structure">Structure</label>
        <PeSelect
          id="uk-structure"
          ariaLabel="Threshold structure"
          size="sm"
          className="w-full"
          value={structure}
          onValueChange={(v) => onField("threshold_structure", v)}
          options={STRUCTURE_OPTIONS}
        />
      </div>
      {structure === "median_share" && (
        <>
          <NumberField
            id="uk-median-share"
            label="Share of median"
            value={spec.median_share}
            step={0.01}
            min={0.01}
            max={2}
            onChange={(v) => onField("median_share", v)}
            hint="As a fraction of the median; the chips are the published lines."
          />
          <ShareChips
            label="Published shares"
            values={shareOptions}
            current={spec.median_share}
            onPick={(v) => onField("median_share", v)}
          />
          <div className="field">
            <label htmlFor="uk-anchor" className="pov-label-tip">
              Median anchor
              <InfoTip
                title="Relative or absolute"
                concept="Relative low income uses this year's median; absolute low income holds an earlier year's line fixed in real terms."
                method="FYE 2025 is the current HBAI absolute anchor; FYE 2011 is the legacy HBAI and statutory anchor (Child Poverty Act 2010, Child Poverty (Scotland) Act 2017)."
              />
            </label>
            <PeSelect
              id="uk-anchor"
              ariaLabel="Median anchor"
              size="sm"
              className="w-full"
              value={spec.anchor}
              onValueChange={(v) => {
                onField("anchor", v);
                if (v === "bundle_year" && spec.anchor_year == null) {
                  onField("anchor_year", baseYear ?? year);
                }
              }}
              options={ANCHOR_OPTIONS}
            />
          </div>
          {spec.anchor === "bundle_year" && (
            <div className="field">
              <label htmlFor="uk-anchor-year">Anchor year</label>
              <PeSelect
                id="uk-anchor-year"
                ariaLabel="Anchor year"
                size="sm"
                className="w-full"
                value={spec.anchor_year == null ? "" : String(spec.anchor_year)}
                onValueChange={(v) => onField("anchor_year", Number(v))}
                options={(bundleYears || []).map((y) => ({
                  value: String(y),
                  label: String(y),
                }))}
              />
            </div>
          )}
          {spec.anchor !== "contemporary" && (
            <div className="field">
              <label htmlFor="uk-index">Uprating index</label>
              <PeSelect
                id="uk-index"
                ariaLabel="Uprating index"
                size="sm"
                className="w-full"
                value={spec.inflation_index}
                onValueChange={(v) => onField("inflation_index", v)}
                options={indexOptions(refData)}
              />
            </div>
          )}
          {spec.anchor === "contemporary" && (
            <>
              <div className="field">
                <label htmlFor="uk-median-source">Median</label>
                <PeSelect
                  id="uk-median-source"
                  ariaLabel="Median source"
                  size="sm"
                  className="w-full"
                  value={spec.median_source}
                  onValueChange={(v) => onField("median_source", v)}
                  options={[
                    { value: "model", label: "Recomputed on the data" },
                    { value: "published", label: "Published HBAI median" },
                  ]}
                />
              </div>
              {isFiniteNumber(smoothingYears) && smoothingYears > 1 && (
                <label className="check-row" htmlFor="uk-smoothing">
                  <input
                    id="uk-smoothing"
                    type="checkbox"
                    checked={spec.median_smoothing_years > 1}
                    onChange={(e) =>
                      onField(
                        "median_smoothing_years",
                        e.target.checked ? smoothingYears : 1,
                      )
                    }
                  />
                  Average the median over {smoothingYears} bundle years (as
                  the SMC does)
                </label>
              )}
            </>
          )}
          <div className="field">
            <label htmlFor="uk-scale" className="pov-label-tip">
              Equivalence scale
              <InfoTip
                title="Equivalence scale"
                concept="Adjusts income for household size and composition; the reference household is a couple with no children."
                method="Modified OECD weights come from policyengine-uk's parameters, with the AHC companion weights under AHC."
              />
            </label>
            <PeSelect
              id="uk-scale"
              ariaLabel="Equivalence scale"
              size="sm"
              className="w-full"
              value={spec.equivalence_scale}
              onValueChange={(v) => onField("equivalence_scale", v)}
              options={SCALE_OPTIONS}
            />
          </div>
        </>
      )}
      {structure === "budget_standard" && (
        <>
          <div className="field">
            <label htmlFor="uk-budget">Budget standard</label>
            <PeSelect
              id="uk-budget"
              ariaLabel="Budget standard"
              size="sm"
              className="w-full"
              value={spec.budget_standard}
              onValueChange={(v) => onField("budget_standard", v)}
              options={[
                { value: "mis", label: "Minimum Income Standard (CRSP/JRF)" },
                {
                  value: "destitution",
                  label: "Destitution income threshold (JRF)",
                },
              ]}
            />
          </div>
          <NumberField
            id="uk-budget-share"
            label="Share of the budget"
            value={spec.budget_share}
            step={0.05}
            min={0.05}
            max={2}
            onChange={(v) => onField("budget_share", v)}
          />
          <ShareChips
            label="Published shares"
            values={budgetShareOptions}
            current={spec.budget_share}
            onPick={(v) => onField("budget_share", v)}
          />
        </>
      )}
      {structure === "expenditure_share" && (
        <NumberField
          id="uk-energy-share"
          label="Energy spending share of income"
          value={spec.expenditure_share_limit}
          step={0.01}
          min={0.01}
          max={1}
          onChange={(v) => onField("expenditure_share_limit", v)}
        />
      )}
      <NumberField
        id="uk-multiplier"
        label="Line multiplier"
        value={spec.threshold_multiplier}
        step={0.05}
        min={0}
        max={5}
        onChange={(v) => onField("threshold_multiplier", v)}
      />

      <div className="section-title">Data</div>
      <div className="field">
        <label htmlFor="uk-benefit-source" className="pov-label-tip">
          Benefit amounts
          <InfoTip
            title="Modelled or reported benefits"
            concept="PolicyEngine models entitlement and take-up; the FRS records what people say they received."
            method="Reported amounts exist only for the base year of the data."
          />
        </label>
        <PeSelect
          id="uk-benefit-source"
          ariaLabel="Benefit amounts"
          size="sm"
          className="w-full"
          value={spec.benefit_source}
          onValueChange={(v) => onField("benefit_source", v)}
          options={[
            { value: "policyengine", label: "PolicyEngine modelled" },
            { value: "reported", label: "FRS reported (base year only)" },
          ]}
        />
      </div>
    </div>
  );
}
