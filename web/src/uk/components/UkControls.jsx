import React from "react";
import { PeSelect } from "../../components/PeSelect.jsx";
import { ChoiceChip, Icon, IconBadge, IconBullets, InfoChip } from "../ui/index.js";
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
  { value: "bundle_year", label: "PolicyEngine median in another year" },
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

/**
 * An info button beside a field label that opens icon bullets: a native
 * <details>, so it needs no state and works on tap, click and keyboard.
 * points: IconBullets items.
 */
export function RailTip({ title, points }) {
  return (
    <details className="uk-info-chip uk-tone-neutral uk-ctl-tip">
      <summary className="uk-chip uk-ctl-tip-btn" aria-label={`About ${title}`} title={title}>
        <Icon icon="info" size="xs" />
      </summary>
      <span className="uk-info-pop uk-ctl-tip-pop" role="note">
        <span className="uk-ctl-tip-title">{title}</span>
        <IconBullets items={points} />
      </span>
    </details>
  );
}

/** A field label with a leading icon and an optional RailTip beside it. */
function FieldLabel({ htmlFor, icon, children, tip }) {
  return (
    <div className="uk-ctl-label-row">
      <label htmlFor={htmlFor} className="pov-label-tip uk-ctl-label">
        {icon && <Icon icon={icon} size="sm" className="uk-ctl-label-icon" />}
        <span>{children}</span>
      </label>
      {tip}
    </div>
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
            <RailTip
              title="Geography"
              points={[
                { key: "who", icon: "region", text: "Counts people in one nation or ITL1 region" },
                { key: "uk", icon: "median", text: "Median: UK-wide by default" },
                { key: "local", icon: "geography", text: "Local median: optional, as in HBAI regional tables" },
              ]}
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
            <RailTip
              title="Income-sharing unit"
              points={[
                { key: "hbai", icon: "households", text: "HBAI: everyone in a household shares income" },
                { key: "bu", icon: "unit", text: "Benefit unit: single adult or couple, with dependent children" },
                { key: "exp", icon: "dataSynthetic", text: "Benefit unit: experimental alternative" },
                { key: "costs", icon: "costs", text: "Household-level costs: to the head's benefit unit" },
              ]}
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
            tip={
              <IconBullets
                items={[
                  { key: "static", icon: "counterfactual", text: "Removing a benefit: static \u201cwithout this income\u201d counterfactual" },
                  { key: "fixed", icon: "lineFixed", text: "No change in behaviour or other entitlements" },
                ]}
              />
            }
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
            <RailTip
              title="Before or after housing costs"
              points={[
                { key: "rent", icon: "ahc", text: "AHC deducts rent, water and sewerage" },
                { key: "mort", icon: "mortgageCapital", text: "And mortgage interest" },
                { key: "more", icon: "owner", text: "And structural insurance, service charges" },
                { key: "pe", icon: "engineUk", text: "The five subtracts of hbai_household_net_income_ahc" },
                { key: "neg", icon: "deepPoverty", text: "After the BHC zero reset: AHC income can be negative" },
              ]}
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
              hint="Fraction of the median; chips: shares the named measures use"
            />
            <ShareChips
              label="Shares used by named measures"
              values={shareOptions}
              current={spec.median_share}
              onPick={(v) => onField("median_share", v)}
            />
            <SelectField
              id="uk-anchor"
              icon="anchor"
              label="Median anchor"
              tip={
                <RailTip
                  title="Relative or absolute"
                  points={[
                    { key: "rel", icon: "relative", text: "Relative: this year's median" },
                    { key: "abs", icon: "absolute", text: "Absolute: an earlier year's line, fixed in real terms" },
                    { key: "2025", icon: "anchor", text: "FYE 2025: current HBAI absolute anchor" },
                    { key: "2011", icon: "statutory", text: "FYE 2011: legacy HBAI and statutory anchor" },
                    { key: "acts", icon: "document", text: "Child Poverty Act 2010, Child Poverty (Scotland) Act 2017" },
                  ]}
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
                    { value: "model", label: "PolicyEngine median, recomputed on the data" },
                    { value: "published", label: "Official HBAI median (DWP)" },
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
                      Median averaged over {smoothingYears} bundle years, as the SMC does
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
                <RailTip
                  title="Equivalence scale"
                  points={[
                    { key: "adj", icon: "equivalence", text: "Adjusts income for household size and composition" },
                    { key: "ref", icon: "couple", text: "Reference household: couple with no children" },
                    { key: "oecd", icon: "parameters", text: "Modified OECD weights: policyengine-uk parameters" },
                    { key: "ahc", icon: "ahc", text: "AHC companion weights under AHC" },
                  ]}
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
              label="Shares used by named measures"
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
            <RailTip
              title="Modelled or reported benefits"
              points={[
                { key: "pe", icon: "engineUk", text: "PolicyEngine: modelled entitlement and take-up" },
                { key: "frs", icon: "source", text: "FRS: amounts people report receiving" },
                { key: "base", icon: "year", text: "Reported amounts: base year of the data only" },
              ]}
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
