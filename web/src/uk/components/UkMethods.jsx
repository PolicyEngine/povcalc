import React from "react";
import { RecordTable } from "./UkReference.jsx";
import {
  codeLabel,
  isFiniteNumber,
  presetFamily,
  presetLabel,
  recordSource,
} from "./ukData.jsx";
import {
  Card,
  Chip,
  Disclosure,
  Icon,
  IconBadge,
  IconBullets,
  Note,
  SourceChip,
  SourceTag,
  StatusChip,
  StoryStep,
  TableWrap,
  presetIcon,
  proseItems,
  shortMeasureLabel,
} from "../ui/index.js";

const REPO = "https://github.com/PolicyEngine/povcalc/blob/main/";
// [path, title, one-line description fragment, icon key]
export const UK_DOCS = [
  ["docs/uk/methodology.md", "UK methodology", "Each measure: official definition, source, what povcalc computes, departures", "methods"],
  ["docs/uk/data-and-licensing.md", "Data and licensing", "Microcosm UK, FRS and SPI licence position, why unit-level data is withheld", "licence"],
  ["docs/uk/verification.md", "Verification", "Tier-1 reconstruction audit and tier-2 benchmark comparison", "tabVerification"],
  ["paper/uk-poverty-measurement.qmd", "Methods paper (source)", "UK methods paper, numbers generated from the build receipt", "document"],
];

// Fallback notes for approximations with no preset description: one
// [icon, fragment] per bullet.
const APPROX_NOTES = {
  smc_style: [
    ["unit", "Sharing unit: approximated by the household"],
    ["disability", "Inescapable disability costs: proxied by extra-costs disability benefit receipt"],
    ["costs", "Liquid assets: from imputed savings"],
  ],
  mis_below: [
    ["coverage", "Universe: household types the Minimum Income Standard prices"],
    ["peopleCount", "Reports the share of people covered"],
  ],
  destitution_income: [
    ["income", "Income criterion only"],
    ["notComputed", "Lack of essentials: not observed in a household survey"],
  ],
  energy_burden: [
    ["fuelPoverty", "Actual energy spending (imputed)"],
    ["differentlyDefined", "Official definitions use required fuel costs instead"],
  ],
  lilee_low_income_leg: [
    ["legOnly", "Only the low-income leg of LILEE"],
    ["notComputed", "Energy-efficiency leg: needs the EPC band"],
  ],
};

function approxItems(key, description) {
  if (description) return proseItems(description, "approximation");
  const k = Object.keys(APPROX_NOTES).find((p) => key.startsWith(p));
  return k
    ? APPROX_NOTES[k].map(([icon, text]) => ({ key: text, icon, text }))
    : [];
}

const SECTIONS = [
  ["uk-m-how", "How a rate is computed", "steps"],
  ["uk-m-approx", "Approximations", "approximation"],
  ["uk-m-scales", "Equivalence scales", "equivalence"],
  ["uk-m-params", "Parameters", "parameters"],
  ["uk-m-data", "Data", "dataSource"],
  ["uk-m-docs", "Documents", "document"],
];

function sourceKey(src) {
  return src ? `${src.title || ""}|${src.url || ""}` : "";
}

function ScaleTable({ scales }) {
  const rows = [];
  for (const [scale, def] of Object.entries(scales || {})) {
    if (!def || typeof def !== "object") continue;
    for (const basis of ["bhc", "ahc", "any"]) {
      const w = def[basis];
      if (!w || typeof w !== "object") continue;
      rows.push({ scale, basis, w, def, src: recordSource(def) || recordSource(w) });
    }
  }
  if (!rows.length) {
    return <Note icon="empty">Not in the reference data yet</Note>;
  }
  // One shared source is stated once under the table, not on every row.
  const keys = new Set(rows.map((r) => sourceKey(r.src)));
  const shared = keys.size === 1 ? rows[0].src : null;
  const perRow = keys.size > 1;
  const cell = (v) => (isFiniteNumber(v) ? v.toFixed(2) : "–");
  return (
    <div className="uk-m-scales">
      <TableWrap>
        <table className="clean-table uk-table">
          <caption className="uk-visually-hidden">Equivalence scales</caption>
          <thead>
            <tr>
              <th scope="col">Scale</th>
              <th scope="col">Basis</th>
              <th scope="col" className="uk-num">First adult</th>
              <th scope="col" className="uk-num">Other adults</th>
              <th scope="col" className="uk-num">Child 14+</th>
              <th scope="col" className="uk-num">Child under 14</th>
              {perRow && <th scope="col">Source</th>}
            </tr>
          </thead>
          <tbody>
            {rows.map(({ scale, basis, w, def, src }) => (
              <tr key={`${scale}-${basis}`}>
                <th scope="row">
                  <span className="uk-m-scale-name">
                    <Icon icon="equivalence" size="sm" />
                    <span>
                      {def.label || codeLabel(scale)}
                      {def.form === "power" && isFiniteNumber(def.exponent) && (
                        <span className="uk-hint">Size to the power {def.exponent}</span>
                      )}
                    </span>
                  </span>
                </th>
                <td>
                  {basis === "any" ? (
                    <Chip>Both</Chip>
                  ) : (
                    <Chip icon={basis}>{basis.toUpperCase()}</Chip>
                  )}
                </td>
                <td className="uk-num">{cell(w.first_adult)}</td>
                <td className="uk-num">{cell(w.other_adult)}</td>
                <td className="uk-num">{cell(w.child_14_plus)}</td>
                <td className="uk-num">{cell(w.child_under_14)}</td>
                {perRow && (
                  <td>
                    <span className="uk-m-source-cell">
                      <SourceTag kind="official" publisher={src?.title} compact />
                      <SourceChip source={src} />
                    </span>
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </TableWrap>
      {shared ? (
        <div className="uk-m-source-once">
          <SourceTag kind="official" publisher={shared.title} />
          <SourceChip source={shared} prefix="Source: " />
        </div>
      ) : (
        !perRow && (
          <div className="uk-m-source-once">
            <SourceTag kind="official" />
          </div>
        )
      )}
    </div>
  );
}

/** One step of the five-step rate flow: number, icon, name, one line, "More" bullets. */
function FlowStep({ n, icon, name, line, items, children }) {
  return (
    <li className="uk-m-flow-step">
      <div className="uk-m-flow-head">
        <span className="uk-m-flow-num" aria-hidden="true">
          {n}
        </span>
        <IconBadge icon={icon} size="md" shape="circle" />
      </div>
      <h3 className="uk-m-flow-name">{name}</h3>
      <p className="uk-m-flow-line">{line}</p>
      <Disclosure compact icon="about" title="More" className="uk-m-flow-more">
        <IconBullets compact items={items} />
        {children}
      </Disclosure>
    </li>
  );
}

/** The Methods tab: how the UK measures are computed, with sources. */
export function UkMethods({ refData, presets }) {
  const convention = refData?.methods?.median_convention;
  const approximations = Object.keys(presets || {}).filter(
    (k) => presetFamily(k) === "alternative",
  );
  const paramCount =
    refData?.methods && typeof refData.methods === "object"
      ? Object.keys(refData.methods).length
      : 0;
  return (
    <div className="uk-methods uk-story">
      <Card accent className="uk-m-intro" aria-labelledby="uk-m-title">
        <div className="uk-m-intro-head">
          <IconBadge icon="methods" size="lg" shape="circle" />
          <h2 id="uk-m-title" className="uk-h2 uk-m-title">
            Methods
          </h2>
        </div>
        <IconBullets
          columns="1"
          items={[
            { key: "measure", icon: "measure", text: "Every measure: one set of choices on unit, income, housing costs, threshold and data" },
            { key: "one", icon: "allControls", text: "Each control: changes one choice, holds the rest fixed" },
            { key: "pe", icon: "engineUk", text: "PolicyEngine tag: estimates computed by PolicyEngine on Microcosm UK" },
            { key: "official", icon: "published", text: "Official tag: published statistics, publisher named on hover" },
            { key: "approx", icon: "approximation", text: "Approximations: labelled wherever they appear" },
            { key: "docs", icon: "document", text: "Full definitions and sources: in the documents below" },
          ]}
        />
        <div className="uk-m-intro-tags">
          <SourceTag kind="pe" />
          <SourceTag kind="pe-approx" />
          <SourceTag kind="official" />
        </div>
        <nav className="uk-m-toc" aria-label="On this page">
          <span className="uk-m-toc-label">On this page</span>
          {SECTIONS.map(([id, label, icon]) => (
            <a key={id} className="uk-chip uk-m-toc-chip" href={`#${id}`}>
              <Icon icon={icon} size="xs" />
              <span className="uk-chip-text">{label}</span>
            </a>
          ))}
        </nav>
      </Card>

      <StoryStep
        n={1}
        kicker="Calculation"
        icon="steps"
        id="uk-m-how"
        title="How a rate is computed"
        subtitle="Five steps, from household income to a count of people"
      >
        <Card className="uk-m-flow-card">
          <ol className="uk-m-flow">
            <FlowStep
              n={1}
              icon="income"
              name="Resources"
              line="Household net income rebuilt from its components"
              items={[
                { key: "rebuild", icon: "engineUk", text: "HBAI household net income: rebuilt from PolicyEngine UK's own components" },
                { key: "cols", icon: "income", text: "Each income, benefit, tax and deduction column" },
                { key: "resid", icon: "povertyGap", text: "Integer residual: makes the rebuild exact" },
                { key: "neg", icon: "bhc", text: "Negative BHC income: reset to zero, as in HBAI" },
                { key: "ahc1", icon: "ahc", text: "AHC deducts: rent, water and sewerage, mortgage interest" },
                { key: "ahc2", icon: "ahc", text: "AHC also deducts: structural insurance and service charges" },
              ]}
            />
            <FlowStep
              n={2}
              icon="equivalence"
              name="Equivalisation"
              line="Divided by the household's equivalence factor"
              items={[
                { key: "div", icon: "equivalence", text: "Income divided by the household's equivalence factor" },
                { key: "oecd", icon: "parameters", text: "Modified OECD weights: from PolicyEngine UK's parameters" },
                { key: "ahc", icon: "ahc", text: "AHC: the AHC companion weights" },
              ]}
            />
            <FlowStep
              n={3}
              icon="median"
              name="Median"
              line="Person-weighted median, recomputed for every change"
              items={[
                { key: "median", icon: "median", text: "Person-weighted median of equivalised income" },
                { key: "toggle", icon: "retry", text: "Recomputed for every toggle" },
                convention?.value && {
                  key: "conv",
                  icon: "parameters",
                  text: `Convention: ${String(convention.value).replace(/_/g, " ")}`,
                },
              ]}
            >
              <SourceChip record={convention} prefix="Source: " />
            </FlowStep>
            <FlowStep
              n={4}
              icon="threshold"
              name="Line"
              line="A share of the median, an uprated anchor, or a budget standard"
              items={[
                { key: "rel", icon: "relative", text: "Relative: a share of the contemporary median" },
                { key: "abs", icon: "absolute", text: "Absolute: a share of an anchor year's official median" },
                { key: "uprate", icon: "inflation", text: "Absolute line: uprated by a price index" },
                { key: "budget", icon: "mis", text: "Budget standard: priced for the family type" },
              ]}
            />
            <FlowStep
              n={5}
              icon="peopleCount"
              name="Count"
              line="People whose household income is strictly below the line"
              items={[
                { key: "poor", icon: "peopleCount", text: "Poor: household equivalised income strictly below the line" },
                { key: "same", icon: "engineUk", text: "Same rule as PolicyEngine UK and HBAI" },
              ]}
            />
          </ol>
        </Card>
      </StoryStep>

      <StoryStep
        n={2}
        kicker="Measures"
        icon="approximation"
        id="uk-m-approx"
        title="Approximations"
        subtitle="Measures the survey data can only approximate"
      >
        <ul className="uk-m-approx-grid">
          {approximations.map((k) => {
            const items = approxItems(k, presets?.[k]?.description);
            const full = presetLabel(presets, k);
            return (
              <li key={k} className="uk-m-approx-card">
                <div className="uk-m-approx-head">
                  <IconBadge icon={presetIcon(k)} size="md" />
                  <strong className="uk-m-approx-name" title={full}>
                    {shortMeasureLabel(refData, k) || full}
                  </strong>
                </div>
                <SourceTag kind="pe-approx" />
                <IconBullets compact items={items} className="uk-m-approx-note" />
              </li>
            );
          })}
          <li className="uk-m-approx-card uk-m-approx-ref">
            <div className="uk-m-approx-head">
              <IconBadge icon="referenceOnly" size="md" tone="neutral" />
              <strong className="uk-m-approx-name">
                Material deprivation, persistent low income, full LILEE
              </strong>
            </div>
            <span className="uk-m-approx-tags">
              <StatusChip status="referenceOnly" />
              <SourceTag kind="official" />
            </span>
            <IconBullets
              compact
              className="uk-m-approx-note"
              items={[
                {
                  key: "where",
                  icon: "tabReference",
                  text: (
                    <>
                      Official series: on the{" "}
                      <a href="?country=uk&tab=reference">Targets and reference tab</a>
                    </>
                  ),
                },
                { key: "cannot", icon: "notComputed", text: "Not computable from the survey data" },
              ]}
            />
          </li>
        </ul>
      </StoryStep>

      <StoryStep
        n={3}
        kicker="Household size"
        icon="equivalence"
        id="uk-m-scales"
        title="Equivalence scales"
        subtitle="Weights that put households of different sizes on one footing"
      >
        <Card>
          <ScaleTable scales={refData?.equivalence_scales} />
        </Card>
      </StoryStep>

      <StoryStep
        n={4}
        kicker="Settings"
        icon="parameters"
        id="uk-m-params"
        title="Parameters"
        subtitle="Method settings from the reference data"
      >
        <Disclosure
          icon="table"
          title="Show all parameters"
          preview={paramCount ? `${paramCount} values` : undefined}
          defaultOpen
        >
          <RecordTable data={refData?.methods} caption="Method parameters" />
        </Disclosure>
      </StoryStep>

      <StoryStep
        n={5}
        kicker="Data"
        icon="dataSource"
        id="uk-m-data"
        title="Data"
        subtitle="Where the population figures come from"
      >
        <Card>
          <IconBullets
            columns="1"
            items={[
              { key: "pe", icon: "engineUk", text: "PolicyEngine UK, run on Microcosm UK through policyengine.py" },
              { key: "frs", icon: "licence", text: "Microcosm UK: derived from the Family Resources Survey and the Survey of Personal Incomes" },
              { key: "withheld", icon: "withheld", text: "Unit-level records: not published here" },
              { key: "live", icon: "live", text: "Live custom measures: run on published bundles when they exist" },
              { key: "synthetic", icon: "dataSynthetic", text: "Otherwise: a synthetic demonstration bundle" },
            ]}
          />
        </Card>
      </StoryStep>

      <StoryStep
        n={6}
        kicker="Read more"
        icon="document"
        id="uk-m-docs"
        title="Documents"
        subtitle="Full definitions, licensing and verification, in the repository"
      >
        <ul className="uk-m-docs">
          {UK_DOCS.map(([path, title, desc, icon]) => (
            <li key={path}>
              <a
                className="uk-m-doc"
                href={`${REPO}${path}`}
                target="_blank"
                rel="noopener noreferrer"
              >
                <IconBadge icon={icon || "document"} size="md" />
                <span className="uk-m-doc-text">
                  <span className="uk-m-doc-title">{title}</span>
                  <span className="uk-m-doc-desc">{desc}</span>
                </span>
                <Icon icon="external" size="sm" label="(opens in a new tab)" className="uk-m-doc-ext" />
              </a>
            </li>
          ))}
        </ul>
      </StoryStep>
    </div>
  );
}
