import React from "react";
import { PeSelect } from "../../components/PeSelect.jsx";
import {
  Button,
  ChoiceChip,
  Disclosure,
  Icon,
  IconBadge,
  IconBullets,
  IconButton,
  InfoChip,
  StatusChip,
  SubTabs,
  basisIcon,
  familyIcon,
  groupIcon,
  presetIcon,
  presetMeta,
  shortMeasureLabel,
  wizardStepIcon,
} from "../ui/index.js";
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
import { ApproxBadge, SourceTag } from "./UkHeadline.jsx";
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

// Family cards: a short title and a one-line description. The longer
// notes sit in the card's title and in "About these measures".
const FAMILY_CARDS = {
  relative: ["Relative low income", "Below a share of this year's median income"],
  absolute: ["Absolute low income", "The line held fixed in real terms from an anchor year"],
  statutory: ["Statutory child poverty", "The measures in the two Child Poverty Acts"],
  alternative: [
    "Alternative measures",
    "SMC-style, Minimum Income Standard, destitution, energy costs",
  ],
  counterfactual: ["Counterfactual", "Before taxes and state support"],
  other: ["Other measures", "Other presets"],
};

// Family notes as icon bullets: one idea each, shown in "About these
// measures" and joined into the family card's tooltip.
const FAMILY_NOTES = {
  relative: [
    ["published", "DWP Households Below Average Income (HBAI)"],
    ["relative", "Below a share of this year's median"],
    ["equivalence", "Median of equivalised household income"],
  ],
  absolute: [
    ["anchor", "Same line held fixed in real terms from an anchor year"],
    ["inflation", "Moves with prices, not with the median"],
  ],
  statutory: [
    ["statutory", "Child Poverty Act 2010"],
    ["scotland", "Child Poverty (Scotland) Act 2017"],
    ["children", "Measures for children"],
  ],
  alternative: [
    ["smc", "Social Metrics Commission-style"],
    ["mis", "Minimum Income Standard"],
    ["destitution", "Destitution income"],
    ["fuelPoverty", "Energy costs"],
    ["approximation", "Each a labelled PolicyEngine approximation of the official measure"],
  ],
  counterfactual: [
    ["counterfactual", "Poverty before taxes and state support"],
    ["threshold", "At the headline line"],
    ["decompWaterfall", "Start of the tax-benefit waterfall"],
  ],
  other: [["measure", "Other presets"]],
};

const familyNoteText = (id) =>
  (FAMILY_NOTES[id] || FAMILY_NOTES.other).map(([, t]) => t).join(" · ");

// Housing-cost option notes, one idea per line.
const HOUSING_NOTES = {
  none: [
    ["income", "After taxes, including state support"],
    ["bhc", "Before rent or mortgage costs"],
  ],
  hbai: [
    ["ahc", "Also deducts rent, water and sewerage"],
    ["mortgageCapital", "And mortgage interest"],
    ["owner", "And structural insurance, service charges"],
    ["published", "DWP child poverty headline: AHC"],
  ],
  hbai_plus_mortgage_capital: [
    ["ahc", "AHC plus mortgage capital repayments"],
    ["smc", "As the Social Metrics Commission does"],
    ["approximation", "PolicyEngine approximation"],
  ],
};

const STATUTORY_SUFFIX = {
  relative: "Relative",
  absolute: "Absolute",
  combined_low_income: "Combined",
};

/** Icon lines inside an option card (spans: a button holds no lists). */
function OptionPoints({ points }) {
  if (!points?.length) return null;
  return (
    <span className="uk-wz-points">
      {points.map(([icon, text]) => (
        <span className="uk-wz-point" key={text}>
          <Icon icon={icon} size="xs" className="uk-wz-point-icon" />
          <span>{text}</span>
        </span>
      ))}
    </span>
  );
}

function OptionCard({ title, desc, points, active, onClick, badge, icon }) {
  return (
    <button
      type="button"
      className={`wiz-option-card uk-wz-option${active ? " active" : ""}`}
      aria-pressed={active}
      onClick={onClick}
    >
      {icon && (
        <IconBadge
          icon={icon}
          shape="circle"
          size="md"
          tone={active ? "accent" : "neutral"}
          className="uk-wz-option-icon"
        />
      )}
      <span className="uk-wz-option-text">
        <span className="wiz-option-head">
          <span className="wiz-option-title">{title}</span>
          {badge && <span className="wiz-option-badge">{badge}</span>}
        </span>
        {desc && <span className="wiz-option-desc">{desc}</span>}
        <OptionPoints points={points} />
      </span>
      {active && <Icon icon="copied" size="sm" className="uk-wz-option-check" />}
    </button>
  );
}

function StepHead({ icon, title, children }) {
  return (
    <div className="uk-wz-step-head">
      <IconBadge icon={icon} shape="circle" size="lg" />
      <div className="uk-wz-step-titles">
        <div className="wiz-title">{title}</div>
        {children && <div className="wiz-subtitle">{children}</div>}
      </div>
    </div>
  );
}

function SubHead({ icon, children }) {
  return (
    <div className="wiz-subhead uk-wz-subhead">
      <Icon icon={icon} size="sm" />
      <span>{children}</span>
    </div>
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
 * Relative or absolute presets: a BHC / AHC toggle and one chip per
 * threshold (share or anchor). Falls back to one chip per preset when
 * the reference data has no share or anchor.
 */
function ThresholdPicker({ famId, keys, refData, presets, spec, activePreset, onPreset }) {
  const metas = keys.map((k) => presetMeta(refData, k));
  const groupOf = (m) => (famId === "relative" ? m.share : m.anchor);
  const groupText = (m) => (famId === "relative" ? m.shareText : m.anchorText);
  const usable = metas.every(
    (m) => m.basis && groupOf(m) != null && groupText(m),
  );
  if (!usable) {
    return (
      <div className="uk-wz-chips" role="group" aria-label="Presets">
        {keys.map((k) => (
          <ChoiceChip
            key={k}
            icon={presetIcon(k)}
            active={activePreset === k}
            title={presetLabel(presets, k)}
            onClick={() => onPreset(k)}
          >
            {presetLabel(presets, k)}
          </ChoiceChip>
        ))}
      </div>
    );
  }
  const activeMeta = metas.find((m) => m.key === activePreset) || null;
  const basis = activeMeta
    ? activeMeta.basis
    : spec?.housing_costs === "none"
      ? "bhc"
      : "ahc";
  const groups = [];
  for (const m of metas) {
    if (!groups.some((g) => g.id === groupOf(m))) {
      groups.push({ id: groupOf(m), text: groupText(m) });
    }
  }
  if (famId === "relative") groups.sort((a, b) => a.id - b.id);
  const pick = (b) => {
    const same = activeMeta
      ? metas.find((m) => m.basis === b && groupOf(m) === groupOf(activeMeta))
      : null;
    const target = same || metas.find((m) => m.basis === b);
    if (target) onPreset(target.key);
  };
  return (
    <div className="uk-wz-threshold">
      <SubTabs
        role="group"
        size="sm"
        ariaLabel="Housing cost basis"
        value={basis}
        onChange={pick}
        options={[
          { id: "bhc", label: "BHC", icon: "bhc", title: "Before housing costs" },
          { id: "ahc", label: "AHC", icon: "ahc", title: "After housing costs" },
        ]}
      />
      <div
        className="uk-wz-chips"
        role="group"
        aria-label={famId === "relative" ? "Share of median" : "Anchor year"}
      >
        {groups.map((g) => {
          const m = metas.find((x) => x.basis === basis && groupOf(x) === g.id);
          if (!m) return null;
          return (
            <ChoiceChip
              key={String(g.id)}
              icon={famId === "relative" ? "relative" : "absolute"}
              active={activePreset === m.key}
              title={presetLabel(presets, m.key)}
              onClick={() => onPreset(m.key)}
            >
              {g.text}
            </ChoiceChip>
          );
        })}
      </div>
    </div>
  );
}

/** Statutory presets: one row of chips per Act. */
function StatutoryPicker({ keys, presets, activePreset, onPreset, presetDescription }) {
  const acts = [];
  for (const k of keys) {
    const cut = k.indexOf("_");
    const prefix = cut > 0 ? k.slice(0, cut) : k;
    let act = acts.find((a) => a.prefix === prefix);
    if (!act) {
      const year = (/\d+/.exec(prefix) || [""])[0];
      const scot = prefix.startsWith("scotland");
      act = {
        prefix,
        icon: scot ? "scotland" : "statutory",
        title: `${scot ? "Child Poverty (Scotland) Act" : "Child Poverty Act"} ${year}`.trim(),
        keys: [],
      };
      acts.push(act);
    }
    act.keys.push(k);
  }
  return acts.map((a) => (
    <div className="uk-wz-act" key={a.prefix}>
      <SubHead icon={a.icon}>{a.title}</SubHead>
      <div className="uk-wz-chips" role="group" aria-label={a.title}>
        {a.keys.map((k) => {
          const suffix = k.slice(a.prefix.length + 1);
          const combined = suffix.startsWith("combined");
          return (
            <span className="uk-wz-chip-wrap" key={k}>
              <ChoiceChip
                icon={combined ? "legOnly" : presetIcon(k)}
                active={activePreset === k}
                title={presetLabel(presets, k)}
                onClick={() => onPreset(k)}
              >
                {STATUTORY_SUFFIX[suffix] || presetLabel(presets, k)}
              </ChoiceChip>
              {combined && (
                <StatusChip
                  status="legOnly"
                  tip={presetDescription?.(k) || presetLabel(presets, k)}
                />
              )}
            </span>
          );
        })}
      </div>
    </div>
  ));
}

/** Alternative, counterfactual and other presets: compact rows. */
function PresetRows({ keys, refData, presets, activePreset, onPreset, presetDescription, approx }) {
  return (
    <ul className="uk-wz-rows">
      {keys.map((k) => (
        <li key={k} className="uk-wz-row">
          <ChoiceChip
            className="uk-wz-row-btn"
            icon={presetIcon(k)}
            active={activePreset === k}
            title={presetLabel(presets, k)}
            onClick={() => onPreset(k)}
          >
            {shortMeasureLabel(refData, k)}
          </ChoiceChip>
          {approx && (
            <StatusChip
              status="approximation"
              tip={presetDescription?.(k) || presetLabel(presets, k)}
            />
          )}
        </li>
      ))}
    </ul>
  );
}

/**
 * Guided set-up in five steps. Holds no state: the step, the spec, the
 * preset and the open family live in UkApp, so a shared link restores them.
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
  family = null,
  onFamily,
  refData,
}) {
  const grouped = presetsByFamily(presets);
  const activeFamily = activePreset ? presetFamily(activePreset) : null;
  const families = [
    ...PRESET_FAMILIES.filter((f) => grouped[f.id]?.length),
    ...(grouped.other?.length ? [{ id: "other" }] : []),
  ];
  const openFamily =
    (family && grouped[family]?.length ? family : null) ??
    activeFamily ??
    families[0]?.id ??
    null;
  const openKeys = openFamily ? grouped[openFamily] || [] : [];
  const last = UK_WIZARD_STEPS.length - 1;
  const pickerProps = {
    keys: openKeys,
    refData,
    presets,
    spec,
    activePreset,
    onPreset,
    presetDescription,
  };
  return (
    <div className="wiz-container uk-wizard uk-wz">
      <p className="uk-visually-hidden" aria-live="polite">
        Step {step + 1} of {UK_WIZARD_STEPS.length}
      </p>
      <ol className="uk-wz-steps" role="tablist" aria-label="Set-up steps">
        {UK_WIZARD_STEPS.map((s, i) => {
          const state = i === step ? "active" : i < step ? "done" : "todo";
          return (
            <li key={s} role="presentation" className={`uk-wz-step is-${state}`}>
              <button
                type="button"
                role="tab"
                aria-selected={i === step}
                className={`wiz-step-pill uk-wz-step-btn${i === step ? " active" : ""}${i < step ? " done" : ""}`}
                onClick={() => setStep(i)}
              >
                <span className="uk-wz-step-dot">
                  <Icon icon={i < step ? "copied" : wizardStepIcon(i)} size="sm" />
                </span>
                <span className="uk-wz-step-name">{s}</span>
              </button>
            </li>
          );
        })}
      </ol>

      <div className="wiz-step-body uk-wz-body">
        {step === 0 && (
          <>
            <StepHead icon={wizardStepIcon(0)} title="Which measure?">
              Official measures as a starting point, adjustable in later steps
            </StepHead>
            <div className="uk-wz-families">
              {families.map((f) => {
                const [title, desc] = FAMILY_CARDS[f.id] || FAMILY_CARDS.other;
                const on = openFamily === f.id;
                return (
                  <React.Fragment key={f.id}>
                    <button
                      type="button"
                      className={`uk-wz-family${on ? " active" : ""}`}
                      aria-pressed={on}
                      title={familyNoteText(f.id)}
                      onClick={() => onFamily?.(f.id)}
                    >
                      <IconBadge
                        icon={familyIcon(f.id)}
                        shape="circle"
                        size="lg"
                        tone={on ? "accent" : "neutral"}
                      />
                      <span className="uk-wz-family-text">
                        <span className="uk-wz-family-title">{title}</span>
                        <span className="uk-wz-family-desc">{desc}</span>
                      </span>
                      <span className="uk-wz-family-count uk-num">
                        {grouped[f.id].length}
                      </span>
                    </button>
                    {on && (
                      <div
                        className="uk-wz-presets"
                        role="group"
                        aria-label={`${title}: presets`}
                      >
                        {f.id === "relative" || f.id === "absolute" ? (
                          <ThresholdPicker famId={f.id} {...pickerProps} />
                        ) : f.id === "statutory" ? (
                          <StatutoryPicker {...pickerProps} />
                        ) : (
                          <PresetRows {...pickerProps} approx={f.id === "alternative"} />
                        )}
                      </div>
                    )}
                  </React.Fragment>
                );
              })}
            </div>

            <Disclosure compact icon="about" title="About these measures">
              <div className="uk-wz-about">
                {families.map((f) => (
                  <div className="uk-wz-about-family" key={f.id}>
                    <SubHead icon={familyIcon(f.id)}>
                      {(FAMILY_CARDS[f.id] || FAMILY_CARDS.other)[0]}
                    </SubHead>
                    <IconBullets
                      items={(FAMILY_NOTES[f.id] || FAMILY_NOTES.other).map(([icon, text]) => ({
                        key: text,
                        icon,
                        text,
                      }))}
                    />
                  </div>
                ))}
              </div>
            </Disclosure>
          </>
        )}
        {step === 1 && (
          <>
            <StepHead icon={wizardStepIcon(1)} title="Before or after housing costs?">
              Both official in HBAI{" "}
              <InfoChip
                icon="about"
                tip={
                  <IconBullets
                    items={[
                      { key: "vary", icon: "tenure", text: "Housing costs vary widely by tenure and region" },
                      { key: "rank", icon: "differentlyDefined", text: "The two bases can rank tenures and regions differently" },
                    ]}
                  />
                }
              >
                Why it matters
              </InfoChip>
            </StepHead>
            <div className="wiz-card-stack uk-wz-stack">
              {HOUSING_OPTIONS.map((o) => (
                <OptionCard
                  key={o.value}
                  icon={basisIcon(o.value)}
                  title={o.label}
                  points={HOUSING_NOTES[o.value]}
                  active={spec.housing_costs === o.value}
                  onClick={() => onField("housing_costs", o.value)}
                />
              ))}
            </div>
          </>
        )}
        {step === 2 && (
          <>
            <StepHead icon={wizardStepIcon(2)} title="What counts as income?">
              HBAI net income: all of these{" "}
              <InfoChip
                icon="about"
                tip={
                  <IconBullets
                    items={[
                      { key: "without", icon: "counterfactual", text: "Unticking one: poverty without it" },
                      { key: "fixed", icon: "lineFloating", text: "Other settings unchanged; a relative line is recomputed from the new median" },
                    ]}
                  />
                }
              >
                Unticking one
              </InfoChip>
            </StepHead>
            <div className="uk-wz-income">
              <div className="uk-wz-group">
                <SubHead icon="marketIncome">Market and private income</SubHead>
                <CheckList idPrefix="ukw" fields={MARKET_FIELDS} spec={spec} onField={onField} />
              </div>
              <div className="uk-wz-group">
                <SubHead icon="taxes">Taxes and deductions</SubHead>
                <CheckList idPrefix="ukw" fields={DEDUCTION_FIELDS} spec={spec} onField={onField} />
              </div>
              <div className="uk-wz-group">
                <SubHead icon="stateSupport">State support</SubHead>
                <CheckList idPrefix="ukw" fields={STATE_FIELDS} spec={spec} onField={onField} />
              </div>
            </div>
          </>
        )}
        {step === 3 && (
          <>
            <StepHead icon={wizardStepIcon(3)} title="Where is the line?">
              {thresholdText(spec)}
            </StepHead>
            {(spec.threshold_structure || "median_share") === "median_share" ? (
              <>
                <div className="uk-wz-group">
                  <SubHead icon="median">Share of median</SubHead>
                  <ShareChips
                    label="Share of median"
                    values={shareOptions}
                    current={spec.median_share}
                    onPick={(v) => onField("median_share", v)}
                  />
                </div>
                <div className="uk-wz-group">
                  <SubHead icon="anchor">Relative or absolute</SubHead>
                  <div className="wiz-card-stack uk-wz-stack">
                    <OptionCard
                      icon="relative"
                      title="Relative: this year's median"
                      points={[["chartLine", "Line rises and falls with median income"]]}
                      active={spec.anchor === "contemporary"}
                      onClick={() => onField("anchor", "contemporary")}
                    />
                    <OptionCard
                      icon="absolute"
                      title="Absolute: FYE 2025 anchor"
                      points={[
                        ["published", "Current official HBAI absolute line"],
                        ["indexHbai", "Uprated by the HBAI deflator"],
                      ]}
                      active={spec.anchor === "fye2025"}
                      onClick={() => onField("anchor", "fye2025")}
                    />
                    <OptionCard
                      icon="absolute"
                      title="Absolute: FYE 2011 anchor"
                      points={[
                        ["persistence", "Legacy HBAI line"],
                        ["statutory", "Statutory line in the Child Poverty Acts"],
                      ]}
                      active={spec.anchor === "fye2011"}
                      onClick={() => onField("anchor", "fye2011")}
                    />
                  </div>
                </div>
              </>
            ) : (
              <IconBullets
                className="uk-wz-note"
                items={[
                  {
                    key: "kind",
                    icon: spec.threshold_structure === "budget_standard" ? "mis" : "fuelPoverty",
                    text:
                      spec.threshold_structure === "budget_standard"
                        ? "Budget standard line"
                        : "Cost-burden line",
                  },
                  { key: "share", icon: "allControls", text: "Share: change in All controls" },
                ]}
              />
            )}
          </>
        )}
        {step === 4 && (
          <>
            <StepHead icon={wizardStepIcon(4)} title="Who and where?">
              Headline group and area{" "}
              <InfoChip
                icon="about"
                tip={
                  <IconBullets
                    items={[
                      { key: "all", icon: "allPeople", text: "Every group, nation and region: always reported" },
                      { key: "pick", icon: "headline", text: "This step: the headline only" },
                    ]}
                  />
                }
              >
                All groups stay reported
              </InfoChip>
            </StepHead>
            <div className="wiz-card-stack uk-wz-stack">
              {UNIVERSE_OPTIONS.map((o) => (
                <OptionCard
                  key={o.value}
                  icon={groupIcon(o.value)}
                  title={o.label}
                  active={spec.universe === o.value}
                  onClick={() => onField("universe", o.value)}
                />
              ))}
            </div>
            <div className="field uk-wz-field">
              <label htmlFor="ukw-geography" className="uk-wz-label">
                <Icon icon="geography" size="sm" />
                Geography
              </label>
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

      <div className="wiz-footer uk-wz-footer">
        <Button variant="ghost" icon="reset" onClick={onReset}>
          Reset
        </Button>
        <div className="wiz-mini-actions uk-wz-nav">
          {step > 0 && (
            <Button icon="arrowLeft" onClick={() => setStep(step - 1)}>
              Back
            </Button>
          )}
          {step < last ? (
            <Button variant="primary" iconRight="arrowRight" onClick={() => setStep(step + 1)}>
              Next
            </Button>
          ) : (
            <Button variant="primary" icon="copied" onClick={onDone}>
              Show results
            </Button>
          )}
        </div>
      </div>
      {activeFamily === "alternative" && (
        <div className="uk-wz-foot-chip">
          <SourceTag kind="pe-approx" publisher="Departures from the official measure: Methods tab" />
        </div>
      )}
    </div>
  );
}

/** Compact summary of the chosen measure, with an edit button per step. */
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
    <div className="wiz-summary uk-wz-summary">
      <div className="wiz-summary-head uk-wz-summary-head">
        <IconBadge icon="measure" shape="circle" size="lg" />
        <div className="wiz-title">Your measure</div>
        {isApproximationSpec(spec) && <ApproxBadge />}
      </div>
      <ul className="wiz-summary-card uk-wz-summary-list">
        {rows.map(([s, k, v]) => (
          <li className="wiz-summary-row uk-wz-summary-row" key={k}>
            <IconBadge icon={wizardStepIcon(s)} size="sm" tone="neutral" />
            <div className="uk-wz-summary-text">
              <div className="wiz-summary-sec-head">{k}</div>
              <div className="uk-wz-summary-value">{v}</div>
            </div>
            <IconButton
              icon="edit"
              variant="ghost"
              label={`Edit ${k.toLowerCase()}`}
              onClick={() => onEditStep(s)}
            />
          </li>
        ))}
      </ul>
      <div className="wiz-summary-actions uk-wz-summary-actions">
        <Button icon={copyLinkStatus === "copied" ? "copied" : "link"} onClick={onCopyLink}>
          {copyLinkStatus === "copied" ? "Copied link" : "Copy link"}
        </Button>
        <Button variant="ghost" icon="allControls" onClick={onSwitchAllControls}>
          All controls
        </Button>
        <Button variant="ghost" icon="reset" onClick={onReset}>
          Start again
        </Button>
      </div>
    </div>
  );
}
