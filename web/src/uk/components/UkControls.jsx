import React from "react";
import { InfoTip } from "../../components/InfoTip.jsx";
import { PeSelect } from "../../components/PeSelect.jsx";
import { ChoiceChip, Icon, IconBadge, InfoChip } from "../ui/index.js";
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

/** Section of the rail: an icon title and its fields. */
function Section({ icon, title, children }) {
  return (
    <section className="uk-ctl-section" aria-label={title}>
      <div className="section-title uk-ctl-title">
        <IconBadge icon={icon} size="sm" />
        <span>{title}</span>
      </div>
      <div className="uk-ctl-fields">{children}</div>
    </section>
  );
}

/** A field label with a leading icon and an optional InfoTip. */
function FieldLabel({ htmlFor, icon, children, tip }) {
  return (
    <label htmlFor={htmlFor} className="pov-label-tip uk-ctl-label">
      {icon && <Icon icon={icon} size="sm" className="uk-ctl-label-icon" />}
      <span>{children}</span>
      {tip}
    </label>
  );
}

function Accordion({ id, title, icon, meta, openGroups, onToggleGroup, children }) {
  const open = openGroups?.has(id);
  return (
    <div className={`accordion uk-ctl-acc${open ? " is-open" : ""}`}>
      <button
        type="button"
        className="accordion-trigger uk-ctl-acc-trigger"
        aria-expanded={Boolean(open)}
        aria-controls={`uk-acc-${id}`}
        onClick={() => onToggleGroup(id)}
      >
        {icon && <Icon icon={icon} size="sm" className="uk-ctl-acc-icon" />}
        <span className="uk-ctl-acc-title">{title}</span>
        <span className="accordion-meta uk-ctl-acc-meta uk-num">{meta}</span>
        <Icon icon="chevronDown" size="sm" className="uk-ctl-acc-chevron" />
      </button>
      {open && (
        <div className="accordion-body uk-ctl-acc-body" id={`uk-acc-${id}`}>
          {children}
        </div>
      )}
    </div>
  );
}

export function CheckList({ fields, spec, onField, idPrefix = "uk" }) {
  return fields.map(([key, label]) => (
    <label className="check-row uk-ctl-check" key={key} htmlFor={`${idPrefix}-${key}`}>
      <input
        id={`${idPrefix}-${key}`}
        type="checkbox"
        checked={Boolean(spec[key])}
        onChange={(e) => onField(key, e.target.checked)}
      />
      <span>{label}</span>
    </label>
  ));
}

function NumberField({ id, label, icon, value, step, min, max, onChange, hint }) {
  return (
    <div className="field uk-ctl-field">
      <FieldLabel htmlFor={id} icon={icon}>
        {label}
      </FieldLabel>
      <input
        id={id}
        type="number"
        className="uk-number uk-num"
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
    <div className="wiz-chip-group uk-ctl-chips" role="group" aria-label={label}>
      {values.map((v) => (
        <ChoiceChip
          key={v}
          icon="median"
          className="uk-ctl-share"
          active={current === v}
          onClick={() => onPick(v)}
        >
          {Math.round(v * 1000) / 10}%
        </ChoiceChip>
      ))}
    </div>
  );
}

function SelectField({ id, label, icon, tip, ariaLabel, value, onValueChange, options }) {
  return (
    <div className="field uk-ctl-field">
      <FieldLabel htmlFor={id} icon={icon} tip={tip}>
        {label}
      </FieldLabel>
      <PeSelect
        id={id}
        ariaLabel={ariaLabel || label}
        size="sm"
        className="w-full"
        value={value}
        onValueChange={onValueChange}
        options={options}
      />
    </div>
  );
}

const countOn = (spec, fields) => fields.filter(([k]) => spec[k]).length;

/**
 * Every field of the UK measure grammar, grouped as in the design: who
 * and where, income components, costs, threshold, data.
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
    <div className="uk-controls uk-ctl">
      <Section icon="geography" title="Who and where">
        <SelectField
          id="uk-universe"
          icon="allPeople"
          label="Headline group"
          value={spec.universe}
          onValueChange={(v) => onField("universe", v)}
          options={UNIVERSE_OPTIONS}
        />
        <SelectField
          id="uk-geography"
          icon="region"
          label="Geography"
          tip={
            <InfoTip
              title="Geography"
              concept="Restricts the people counted to one nation or ITL1 region."
              method="The median stays UK-wide unless you choose a local median, as HBAI's regional tables do."
            />
          }
          value={spec.geography}
          onValueChange={(v) => onField("geography", v)}
          options={geographyOptions(regionCodes)}
        />
        {spec.geography !== "uk" && (
          <label className="check-row uk-ctl-check" htmlFor="uk-median-geo">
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
            <span>Use the median of this area, not the UK median</span>
          </label>
        )}
        <SelectField
          id="uk-unit"
          icon="unit"
          label="Income-sharing unit"
          tip={
            <InfoTip
              title="Income-sharing unit"
              concept="HBAI assumes everyone in a household shares income."
              method="The benefit unit (a single adult or couple and their dependent children) is offered as an experimental alternative; household-level costs go to the head's benefit unit."
            />
          }
          value={spec.unit}
          onValueChange={(v) => onField("unit", v)}
          options={UNIT_OPTIONS}
        />
      </Section>

      <Section icon="income" title="Income">
        <Accordion
          id="market"
          icon="marketIncome"
          title="Market and private income"
          meta={`${countOn(spec, MARKET_FIELDS)}/${MARKET_FIELDS.length}`}
          openGroups={openGroups}
          onToggleGroup={onToggleGroup}
        >
          <CheckList fields={MARKET_FIELDS} spec={spec} onField={onField} />
        </Accordion>
        <Accordion
          id="state"
          icon="stateSupport"
          title="State support"
          meta={`${countOn(spec, STATE_FIELDS)}/${STATE_FIELDS.length}`}
          openGroups={openGroups}
          onToggleGroup={onToggleGroup}
        >
          <CheckList fields={STATE_FIELDS} spec={spec} onField={onField} />
          <InfoChip
            icon="about"
            tip={'Removing a benefit is a static "without this income" counterfactual: nobody\'s behaviour or other entitlements change.'}
          >
            Static counterfactual
          </InfoChip>
        </Accordion>
        <Accordion
          id="deductions"
          icon="taxes"
          title="Taxes and deductions"
          meta={`${countOn(spec, DEDUCTION_FIELDS)}/${DEDUCTION_FIELDS.length}`}
          openGroups={openGroups}
          onToggleGroup={onToggleGroup}
        >
          <CheckList fields={DEDUCTION_FIELDS} spec={spec} onField={onField} />
        </Accordion>
      </Section>

      <Section icon="costs" title="Costs">
        <SelectField
          id="uk-housing"
          icon="ahc"
          label="Housing costs"
          tip={
            <InfoTip
              title="Before or after housing costs"
              concept="AHC deducts rent, water and sewerage, mortgage interest, structural insurance and service charges."
              method="Exactly the five subtracts of policyengine-uk's hbai_household_net_income_ahc, after the BHC zero reset, so AHC income can be negative."
            />
          }
          value={spec.housing_costs}
          onValueChange={(v) => onField("housing_costs", v)}
          options={HOUSING_OPTIONS}
        />
        <CheckList fields={COST_FIELDS} spec={spec} onField={onField} />
      </Section>

      <Section icon="threshold" title="Threshold">
        <SelectField
          id="uk-structure"
          icon="thresholds"
          label="Structure"
          ariaLabel="Threshold structure"
          value={structure}
          onValueChange={(v) => onField("threshold_structure", v)}
          options={STRUCTURE_OPTIONS}
        />
        {structure === "median_share" && (
          <>
            <NumberField
              id="uk-median-share"
              icon="median"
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
            <SelectField
              id="uk-anchor"
              icon="anchor"
              label="Median anchor"
              tip={
                <InfoTip
                  title="Relative or absolute"
                  concept="Relative low income uses this year's median; absolute low income holds an earlier year's line fixed in real terms."
                  method="FYE 2025 is the current HBAI absolute anchor; FYE 2011 is the legacy HBAI and statutory anchor (Child Poverty Act 2010, Child Poverty (Scotland) Act 2017)."
                />
              }
              value={spec.anchor}
              onValueChange={(v) => {
                onField("anchor", v);
                if (v === "bundle_year" && spec.anchor_year == null) {
                  onField("anchor_year", baseYear ?? year);
                }
              }}
              options={ANCHOR_OPTIONS}
            />
            {spec.anchor === "bundle_year" && (
              <SelectField
                id="uk-anchor-year"
                icon="year"
                label="Anchor year"
                value={spec.anchor_year == null ? "" : String(spec.anchor_year)}
                onValueChange={(v) => onField("anchor_year", Number(v))}
                options={(bundleYears || []).map((y) => ({
                  value: String(y),
                  label: String(y),
                }))}
              />
            )}
            {spec.anchor !== "contemporary" && (
              <SelectField
                id="uk-index"
                icon="inflation"
                label="Uprating index"
                value={spec.inflation_index}
                onValueChange={(v) => onField("inflation_index", v)}
                options={indexOptions(refData)}
              />
            )}
            {spec.anchor === "contemporary" && (
              <>
                <SelectField
                  id="uk-median-source"
                  icon="median"
                  label="Median"
                  ariaLabel="Median source"
                  value={spec.median_source}
                  onValueChange={(v) => onField("median_source", v)}
                  options={[
                    { value: "model", label: "Recomputed on the data" },
                    { value: "published", label: "Published HBAI median" },
                  ]}
                />
                {isFiniteNumber(smoothingYears) && smoothingYears > 1 && (
                  <label className="check-row uk-ctl-check" htmlFor="uk-smoothing">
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
                    <span>
                      Average the median over {smoothingYears} bundle years
                      (as the SMC does)
                    </span>
                  </label>
                )}
              </>
            )}
            <SelectField
              id="uk-scale"
              icon="equivalence"
              label="Equivalence scale"
              tip={
                <InfoTip
                  title="Equivalence scale"
                  concept="Adjusts income for household size and composition; the reference household is a couple with no children."
                  method="Modified OECD weights come from policyengine-uk's parameters, with the AHC companion weights under AHC."
                />
              }
              value={spec.equivalence_scale}
              onValueChange={(v) => onField("equivalence_scale", v)}
              options={SCALE_OPTIONS}
            />
          </>
        )}
        {structure === "budget_standard" && (
          <>
            <SelectField
              id="uk-budget"
              icon="mis"
              label="Budget standard"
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
            <NumberField
              id="uk-budget-share"
              icon="mis"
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
            icon="fuelPoverty"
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
          icon="threshold"
          label="Line multiplier"
          value={spec.threshold_multiplier}
          step={0.05}
          min={0}
          max={5}
          onChange={(v) => onField("threshold_multiplier", v)}
        />
      </Section>

      <Section icon="dataSource" title="Data">
        <SelectField
          id="uk-benefit-source"
          icon="stateSupport"
          label="Benefit amounts"
          tip={
            <InfoTip
              title="Modelled or reported benefits"
              concept="PolicyEngine models entitlement and take-up; the FRS records what people say they received."
              method="Reported amounts exist only for the base year of the data."
            />
          }
          value={spec.benefit_source}
          onValueChange={(v) => onField("benefit_source", v)}
          options={[
            { value: "policyengine", label: "PolicyEngine modelled" },
            { value: "reported", label: "FRS reported (base year only)" },
          ]}
        />
      </Section>
    </div>
  );
}
