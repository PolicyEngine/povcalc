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
  StatusChip,
  StoryStep,
  TableWrap,
  presetIcon,
  shortMeasureLabel,
} from "../ui/index.js";

const REPO = "https://github.com/PolicyEngine/povcalc/blob/main/";
// [path, title, one-line description, icon key]
export const UK_DOCS = [
  ["docs/uk/methodology.md", "UK methodology", "Every measure, its official definition and source, what povcalc computes and where it departs.", "methods"],
  ["docs/uk/data-and-licensing.md", "Data and licensing", "Microcosm UK, the FRS and SPI licence position, and why unit-level UK data is not published.", "licence"],
  ["docs/uk/verification.md", "Verification", "The tier-1 reconstruction audit and the tier-2 benchmark comparison.", "tabVerification"],
  ["paper/uk-poverty-measurement.qmd", "Methods paper (source)", "The UK methods paper; its numbers are generated from the build receipt.", "document"],
];

const APPROX_NOTES = {
  smc_style:
    "Sharing unit approximated by the household; inescapable disability costs proxied by extra-costs disability benefit receipt; liquid assets from imputed savings.",
  mis_below:
    "Universe restricted to household types the Minimum Income Standard prices; the result reports the share of people covered.",
  destitution_income:
    "Income criterion only: the destitution definition's lack of essentials is not observed in a household survey.",
  energy_burden:
    "Uses actual energy spending (imputed) rather than the required fuel costs the official definitions use.",
  lilee_low_income_leg:
    "Only the low-income leg of LILEE; the energy-efficiency leg needs the EPC band.",
};

function approxNote(key) {
  const k = Object.keys(APPROX_NOTES).find((p) => key.startsWith(p));
  return k ? APPROX_NOTES[k] : null;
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
    return <Note icon="empty">Not in the reference data yet.</Note>;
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
                    <SourceChip source={src} />
                  </td>
                )}
              </tr>
            ))}
          </tbody>
        </table>
      </TableWrap>
      {shared && (
        <div className="uk-m-source-once">
          <SourceChip source={shared} prefix="Source: " />
        </div>
      )}
    </div>
  );
}

/** One step of the five-step rate flow: number, icon, name, one line, "More". */
function FlowStep({ n, icon, name, line, children }) {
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
          <div>
            <h2 id="uk-m-title" className="uk-h2 uk-m-title">
              Methods
            </h2>
            <p className="uk-m-lead">
              Every measure is one set of choices: unit, income, housing costs,
              threshold and data.
            </p>
          </div>
        </div>
        <IconBullets
          columns="1"
          items={[
            { key: "one", icon: "allControls", text: "Each control changes one choice and holds the rest fixed" },
            { key: "approx", icon: "approximation", text: "Approximations are labelled wherever they appear" },
            { key: "docs", icon: "document", text: "Full definitions and sources are in the documents below" },
          ]}
        />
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
            <FlowStep n={1} icon="income" name="Resources" line="Household net income rebuilt from its components">
              <p>
                HBAI household net income is rebuilt from PolicyEngine UK's own
                components (each income, benefit, tax and deduction column), with
                an integer residual so the rebuild is exact. Negative BHC income
                is reset to zero, as HBAI does. AHC deducts rent, water and
                sewerage, mortgage interest, structural insurance and service
                charges.
              </p>
            </FlowStep>
            <FlowStep n={2} icon="equivalence" name="Equivalisation" line="Divided by the household's equivalence factor">
              <p>
                Income is divided by the household's equivalence factor; the
                modified OECD weights come from PolicyEngine UK's parameters, with
                the AHC companion weights under AHC.
              </p>
            </FlowStep>
            <FlowStep n={3} icon="median" name="Median" line="Person-weighted median, recomputed for every change">
              <p>
                A person-weighted median of equivalised income, recomputed for
                every toggle
                {convention?.value
                  ? ` (convention: ${String(convention.value).replace(/_/g, " ")})`
                  : ""}
                .
              </p>
              <SourceChip record={convention} prefix="Source: " />
            </FlowStep>
            <FlowStep n={4} icon="threshold" name="Line" line="A share of the median, an uprated anchor, or a budget standard">
              <p>
                A share of the contemporary median (relative), or of an anchor
                year's published median uprated by a price index (absolute), or a
                budget standard for the family type.
              </p>
            </FlowStep>
            <FlowStep n={5} icon="peopleCount" name="Count" line="People whose household income is strictly below the line">
              <p>
                A person is poor when their household's equivalised income is
                strictly below the line, as in PolicyEngine UK and HBAI.
              </p>
            </FlowStep>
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
            const note = presets?.[k]?.description || approxNote(k) || "";
            const full = presetLabel(presets, k);
            return (
              <li key={k} className="uk-m-approx-card">
                <div className="uk-m-approx-head">
                  <IconBadge icon={presetIcon(k)} size="md" />
                  <strong className="uk-m-approx-name" title={full}>
                    {shortMeasureLabel(refData, k) || full}
                  </strong>
                </div>
                <StatusChip status="approximation" />
                {note && <p className="uk-m-approx-note">{note}</p>}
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
            <StatusChip status="referenceOnly" />
            <p className="uk-m-approx-note">
              Published series are shown on the{" "}
              <a href="?country=uk&tab=reference">Targets and reference tab</a>;
              the data cannot compute them.
            </p>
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
        subtitle="The method settings read from the reference data"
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
            columns="2"
            items={[
              { key: "pe", icon: "engineUk", text: "PolicyEngine UK run on Microcosm UK through policyengine.py" },
              { key: "frs", icon: "licence", text: "Microcosm UK derives from the Family Resources Survey and the Survey of Personal Incomes" },
              { key: "withheld", icon: "withheld", text: "Unit-level records are not published here" },
              { key: "synthetic", icon: "dataSynthetic", text: "Live custom measures run on published bundles when they exist, and on a synthetic demonstration bundle otherwise" },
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
