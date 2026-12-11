import React from "react";

import {
  CE_CHOICE_DEFAULTS,
  CE_CHOICE_FIELDS,
} from "../engine/povEngine.js";
import { ceChoiceSummary } from "../lib/ceChoices.js";
import { InfoTip } from "./InfoTip.jsx";
import { PeSelect } from "./PeSelect.jsx";

/**
 * Selects for the five CE threshold choices BLS makes. Each choice's
 * options, BLS's first, come from the ratio file.
 */
export function CeChoiceControls({ spec, refData, year, onChange }) {
  const data = refData.ce_choice_ratios;
  const byKey = Object.fromEntries(data.choices.map((choice) => [choice.key, choice]));
  const summary = ceChoiceSummary(refData, year, spec);
  return (
    <div className="ce-choices">
      <label className="pov-label-tip">
        CE threshold choices
        <InfoTip
          title="CE threshold choices"
          concept="Under its current method, BLS sets SPM thresholds from five years of Consumer Expenditure Interview data, brought to the threshold year by its FCSUti price index, among consumer units with children, at the 47th to 53rd percentiles, with one band for the three tenure groups."
          method="spm-calculator reruns its CE microdata replication under each combination of choices and divides by its run under BLS's choices, which prices spending with the replication's composite of CPI-U components in place of BLS's posted FCSUti index. povcalc multiplies the threshold the measure would otherwise use by that ratio before adding any health insurance need, so BLS's choices leave every measure's thresholds as they were. Under BLS's basket that is BLS's threshold as Census applied it in the CPS ASEC (on Microcosm, each unit's threshold as PolicyEngine calculates it), pooled across tenure groups when the tenure split is off; under a harmonized or toggled basket, that basket's own threshold. The choices apply from 2020: the CPS ASEC's 2018 and 2019 thresholds follow BLS's original method. The ratio is the replication's response, estimated on its out-of-pocket basket without internet or in-kind benefits."
        />
      </label>
      {CE_CHOICE_FIELDS.map(([field, key]) => {
        const choice = byKey[key];
        const numeric = typeof CE_CHOICE_DEFAULTS[field] === "number";
        return (
          <div className="field" key={field}>
            <label>{choice.label}</label>
            <PeSelect
              ariaLabel={choice.label}
              size="sm"
              className="w-full"
              value={String(spec[field])}
              onValueChange={(v) => onChange(field, numeric ? Number(v) : v)}
              options={choice.options.map((option) => ({
                value: option.value,
                label: option.label,
              }))}
            />
          </div>
        );
      })}
      {summary && <p className="pov-pumf-note">{summary}</p>}
    </div>
  );
}
