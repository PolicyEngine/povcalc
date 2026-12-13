import React from "react";
import { PeSelect } from "../../components/PeSelect.jsx";
import {
  CheckList,
  DEDUCTION_FIELDS,
  HOUSING_OPTIONS,
  MARKET_FIELDS,
  STATE_FIELDS,
  ShareChips,
  UNIVERSE_OPTIONS,
  geographyOptions,
} from "./UkControls.jsx";
import {
  PRESET_FAMILIES,
  housingBasisLabel,
  isApproximationSpec,
  presetFamily,
  presetLabel,
  thresholdText,
} from "./ukData.jsx";

export const UK_WIZARD_STEPS = [
  "Measure",
  "Housing costs",
  "Income",
  "Threshold",
  "Who and where",
];

const FAMILY_NOTES = {
  relative:
    "DWP Households Below Average Income: people in households below a share of this year's median equivalised income.",
  absolute:
    "The same line held fixed in real terms from an anchor year, so it moves with prices rather than with the median.",
  statutory:
    "The child poverty measures of the Child Poverty Act 2010 and the Child Poverty (Scotland) Act 2017, for children.",
  alternative:
    "Social Metrics Commission-style, Minimum Income Standard, destitution income and energy cost measures. Each is computed as a labelled approximation of the published measure.",
  counterfactual:
    "Poverty before taxes and state support, at the headline line: the start of the tax-benefit waterfall.",
  other: "Other presets.",
};

const HOUSING_NOTES = {
  none: "Income after taxes and including state support, before rent or mortgage costs.",
  hbai: "Also deducts rent, water and sewerage, mortgage interest, structural insurance and service charges. DWP's child poverty headline is AHC.",
  hbai_plus_mortgage_capital:
    "AHC and mortgage capital repayments, as the Social Metrics Commission does. Labelled an approximation.",
};

function OptionCard({ title, desc, active, onClick, badge }) {
  return (
    <button
      type="button"
      className={`wiz-option-card${active ? " active" : ""}`}
      aria-pressed={active}
      onClick={onClick}
    >
      <span className="wiz-option-head">
        <span className="wiz-option-title">{title}</span>
        {badge && <span className="wiz-option-badge">{badge}</span>}
      </span>
      {desc && <span className="wiz-option-desc">{desc}</span>}
    </button>
  );
}

/** Preset keys grouped by family, in engine order. */
export function presetsByFamily(presets) {
  const out = {};
  for (const key of Object.keys(presets || {})) {
    const fam = presetFamily(key);
    (out[fam] ||= []).push(key);
  }
  return out;
}

/**
 * Guided set-up in five steps. Holds no state: the step, the spec and the
 * preset live in UkApp, so a shared link restores them.
 */
export function UkWizard({
  step,
  setStep,
  spec,
  activePreset,
  presets,
  onPreset,
  onField,
  onDone,
  onReset,
  shareOptions,
  regionCodes,
  presetDescription,
}) {
  const grouped = presetsByFamily(presets);
  const family = activePreset ? presetFamily(activePreset) : null;
  const last = UK_WIZARD_STEPS.length - 1;
  return (
    <div className="wiz-container uk-wizard">
      <div className="wiz-progress-row">
        <span className="wiz-step-counter">
          Step {step + 1} of {UK_WIZARD_STEPS.length}
        </span>
        <div className="wiz-step-pills" role="tablist" aria-label="Set-up steps">
          {UK_WIZARD_STEPS.map((s, i) => (
            <button
              key={s}
              type="button"
              role="tab"
              aria-selected={i === step}
              className={`wiz-step-pill${i === step ? " active" : ""}${i < step ? " done" : ""}`}
              onClick={() => setStep(i)}
            >
              {s}
            </button>
          ))}
        </div>
      </div>
      <div className="wiz-progress-track">
        <div
          className="wiz-progress-fill"
          style={{ width: `${((step + 1) / UK_WIZARD_STEPS.length) * 100}%` }}
        />
      </div>

      <div className="wiz-step-body">
        {step === 0 && (
          <>
            <div className="wiz-title">Which measure?</div>
            <div className="wiz-subtitle">
              Start from a published measure; every later step can change it.
            </div>
            {PRESET_FAMILIES.filter((f) => grouped[f.id]?.length).map((f) => (
              <div className="wiz-subsection" key={f.id}>
                <div className="wiz-subhead">{f.label}</div>
                <div className="wiz-note">{FAMILY_NOTES[f.id]}</div>
                <div className="wiz-card-stack">
                  {grouped[f.id].map((key) => (
                    <OptionCard
                      key={key}
                      title={presetLabel(presets, key)}
                      desc={presetDescription?.(key)}
                      badge={f.id === "alternative" ? "Approximation" : null}
                      active={activePreset === key}
                      onClick={() => onPreset(key)}
                    />
                  ))}
                </div>
              </div>
            ))}
          </>
        )}
        {step === 1 && (
          <>
            <div className="wiz-title">Before or after housing costs?</div>
            <div className="wiz-subtitle">
              HBAI publishes both. Housing costs vary widely between tenures
              and regions, so the two bases can rank tenures and regions
              differently.
            </div>
            <div className="wiz-card-stack">
              {HOUSING_OPTIONS.map((o) => (
                <OptionCard
                  key={o.value}
                  title={o.label}
                  desc={HOUSING_NOTES[o.value]}
                  active={spec.housing_costs === o.value}
                  onClick={() => onField("housing_costs", o.value)}
                />
              ))}
            </div>
          </>
        )}
        {step === 2 && (
          <>
            <div className="wiz-title">What counts as income?</div>
            <div className="wiz-subtitle">
              HBAI counts all of these. Unticking one shows poverty without it,
              holding everything else fixed.
            </div>
            <div className="wiz-two-col">
              <div>
                <div className="wiz-subhead">Market and private income</div>
                <CheckList
                  idPrefix="ukw"
                  fields={MARKET_FIELDS}
                  spec={spec}
                  onField={onField}
                />
                <div className="wiz-subhead">Taxes and deductions</div>
                <CheckList
                  idPrefix="ukw"
                  fields={DEDUCTION_FIELDS}
                  spec={spec}
                  onField={onField}
                />
              </div>
              <div>
                <div className="wiz-subhead">State support</div>
                <CheckList
                  idPrefix="ukw"
                  fields={STATE_FIELDS}
                  spec={spec}
                  onField={onField}
                />
              </div>
            </div>
          </>
        )}
        {step === 3 && (
          <>
            <div className="wiz-title">Where is the line?</div>
            <div className="wiz-subtitle">{thresholdText(spec)}.</div>
            {(spec.threshold_structure || "median_share") === "median_share" ? (
              <>
                <div className="wiz-subhead">Share of median</div>
                <ShareChips
                  label="Share of median"
                  values={shareOptions}
                  current={spec.median_share}
                  onPick={(v) => onField("median_share", v)}
                />
                <div className="wiz-subhead">Relative or absolute</div>
                <div className="wiz-card-stack">
                  <OptionCard
                    title="Relative: this year's median"
                    desc="The line rises and falls with median income."
                    active={spec.anchor === "contemporary"}
                    onClick={() => onField("anchor", "contemporary")}
                  />
                  <OptionCard
                    title="Absolute: FYE 2025 anchor"
                    desc="The current HBAI absolute line, uprated by the HBAI deflator."
                    active={spec.anchor === "fye2025"}
                    onClick={() => onField("anchor", "fye2025")}
                  />
                  <OptionCard
                    title="Absolute: FYE 2011 anchor"
                    desc="The legacy HBAI and statutory line in the Child Poverty Acts."
                    active={spec.anchor === "fye2011"}
                    onClick={() => onField("anchor", "fye2011")}
                  />
                </div>
              </>
            ) : (
              <p className="wiz-note">
                This measure uses a {spec.threshold_structure === "budget_standard"
                  ? "budget standard"
                  : "cost-burden"}{" "}
                line. Use All controls to change its share.
              </p>
            )}
          </>
        )}
        {step === 4 && (
          <>
            <div className="wiz-title">Who and where?</div>
            <div className="wiz-subtitle">
              Every group, nation and region is always reported; this picks the
              headline.
            </div>
            <div className="wiz-card-stack">
              {UNIVERSE_OPTIONS.map((o) => (
                <OptionCard
                  key={o.value}
                  title={o.label}
                  active={spec.universe === o.value}
                  onClick={() => onField("universe", o.value)}
                />
              ))}
            </div>
            <div className="field">
              <label htmlFor="ukw-geography">Geography</label>
              <PeSelect
                id="ukw-geography"
                ariaLabel="Geography"
                size="sm"
                className="w-full"
                value={spec.geography}
                onValueChange={(v) => onField("geography", v)}
                options={geographyOptions(regionCodes)}
              />
            </div>
          </>
        )}
      </div>

      <div className="wiz-footer">
        <button type="button" className="wiz-btn-secondary" onClick={onReset}>
          Reset
        </button>
        <div className="wiz-mini-actions">
          {step > 0 && (
            <button
              type="button"
              className="wiz-btn-secondary"
              onClick={() => setStep(step - 1)}
            >
              Back
            </button>
          )}
          {step < last ? (
            <button
              type="button"
              className="wiz-btn-primary"
              onClick={() => setStep(step + 1)}
            >
              Next
            </button>
          ) : (
            <button type="button" className="wiz-btn-primary" onClick={onDone}>
              Show results
            </button>
          )}
        </div>
      </div>
      {family === "alternative" && (
        <p className="wiz-note">
          Approximation: see the Methods tab for how this departs from the
          published measure.
        </p>
      )}
    </div>
  );
}

/** Compact summary of the chosen measure, with an edit link per step. */
export function UkWizardSummary({
  spec,
  activePreset,
  basePreset,
  presets,
  onEditStep,
  onReset,
  onSwitchAllControls,
  copyLinkStatus,
  onCopyLink,
}) {
  const changed = [...MARKET_FIELDS, ...STATE_FIELDS, ...DEDUCTION_FIELDS]
    .filter(([k]) => spec[k] === false)
    .map(([, label]) => label);
  const rows = [
    [
      0,
      "Measure",
      activePreset
        ? presetLabel(presets, activePreset)
        : `Custom${basePreset ? `, from ${presetLabel(presets, basePreset)}` : ""}`,
    ],
    [1, "Housing costs", housingBasisLabel(spec)],
    [
      2,
      "Income",
      changed.length ? `Excludes ${changed.join(", ")}` : "HBAI net income",
    ],
    [3, "Threshold", thresholdText(spec)],
    [
      4,
      "Who and where",
      `${UNIVERSE_OPTIONS.find((o) => o.value === spec.universe)?.label || "All people"} · ${String(spec.geography || "uk").replace(/_/g, " ")}`,
    ],
  ];
  return (
    <div className="wiz-summary">
      <div className="wiz-summary-head">
        <div className="wiz-title">Your measure</div>
        {isApproximationSpec(spec) && (
          <span className="uk-badge uk-badge-approx">Approximation</span>
        )}
      </div>
      <div className="wiz-summary-card">
        {rows.map(([s, k, v]) => (
          <div className="wiz-summary-row" key={k}>
            <div>
              <div className="wiz-summary-sec-head">{k}</div>
              <div>{v}</div>
            </div>
            <button
              type="button"
              className="text-btn"
              aria-label={`Edit ${k.toLowerCase()}`}
              onClick={() => onEditStep(s)}
            >
              Edit
            </button>
          </div>
        ))}
      </div>
      <div className="wiz-summary-actions">
        <button type="button" className="btn-outline" onClick={onCopyLink}>
          {copyLinkStatus === "copied" ? "Copied link" : "Copy link"}
        </button>
        <button type="button" className="text-btn" onClick={onSwitchAllControls}>
          All controls
        </button>
        <button type="button" className="text-btn" onClick={onReset}>
          Start again
        </button>
      </div>
    </div>
  );
}
