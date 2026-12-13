import React from "react";
import { ApproxBadge, SourceLink } from "./UkHeadline.jsx";
import { RecordTable } from "./UkReference.jsx";
import {
  codeLabel,
  isFiniteNumber,
  presetFamily,
  presetLabel,
  recordSource,
} from "./ukData.jsx";

const REPO = "https://github.com/PolicyEngine/povcalc/blob/main/";
export const UK_DOCS = [
  ["docs/uk/methodology.md", "UK methodology", "Every measure, its official definition and source, what povcalc computes and where it departs."],
  ["docs/uk/data-and-licensing.md", "Data and licensing", "Microcosm UK, the FRS and SPI licence position, and why unit-level UK data is not published."],
  ["docs/uk/verification.md", "Verification", "The tier-1 reconstruction audit and the tier-2 benchmark comparison."],
  ["paper/uk-poverty-measurement.qmd", "Methods paper (source)", "The UK methods paper; its numbers are generated from the build receipt."],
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

function ScaleTable({ scales }) {
  const rows = [];
  for (const [scale, def] of Object.entries(scales || {})) {
    if (!def || typeof def !== "object") continue;
    for (const basis of ["bhc", "ahc", "any"]) {
      const w = def[basis];
      if (!w || typeof w !== "object") continue;
      rows.push({ scale, basis, w, def });
    }
  }
  if (!rows.length) return <p className="uk-muted">Not in the reference data yet.</p>;
  const cell = (v) => (isFiniteNumber(v) ? v.toFixed(2) : "–");
  return (
    <div className="table-scroll">
      <table className="clean-table">
        <caption className="uk-visually-hidden">Equivalence scales</caption>
        <thead>
          <tr>
            <th scope="col">Scale</th>
            <th scope="col">Basis</th>
            <th scope="col">First adult</th>
            <th scope="col">Other adults</th>
            <th scope="col">Child 14+</th>
            <th scope="col">Child under 14</th>
            <th scope="col">Source</th>
          </tr>
        </thead>
        <tbody>
          {rows.map(({ scale, basis, w, def }) => (
            <tr key={`${scale}-${basis}`}>
              <th scope="row">
                {def.label || codeLabel(scale)}
                {def.form === "power" && isFiniteNumber(def.exponent) && (
                  <div className="uk-hint">Size to the power {def.exponent}</div>
                )}
              </th>
              <td>{basis === "any" ? "Both" : basis.toUpperCase()}</td>
              <td>{cell(w.first_adult)}</td>
              <td>{cell(w.other_adult)}</td>
              <td>{cell(w.child_14_plus)}</td>
              <td>{cell(w.child_under_14)}</td>
              <td>
                <SourceLink source={recordSource(def) || recordSource(w)} prefix="" />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** The Methods tab: how the UK measures are computed, with sources. */
export function UkMethods({ refData, presets }) {
  const convention = refData?.methods?.median_convention;
  const approximations = Object.keys(presets || {}).filter(
    (k) => presetFamily(k) === "alternative",
  );
  return (
    <div className="uk-methods">
      <h2 className="uk-h2">Methods</h2>
      <p className="chart-sub">
        The UK workbench treats every published measure as a point in one
        grammar of choices: unit, income components, housing costs, threshold
        and data. Each toggle changes one choice, holding the rest fixed.
      </p>

      <section className="chart-block" aria-labelledby="uk-m-docs">
        <h3 id="uk-m-docs" className="uk-h3">
          Documents
        </h3>
        <ul className="uk-doc-list">
          {UK_DOCS.map(([path, title, desc]) => (
            <li key={path}>
              <a href={`${REPO}${path}`} target="_blank" rel="noopener noreferrer">
                {title}
              </a>{" "}
              <span className="uk-muted">{desc}</span>
            </li>
          ))}
        </ul>
      </section>

      <section className="chart-block" aria-labelledby="uk-m-how">
        <h3 id="uk-m-how" className="uk-h3">
          How a rate is computed
        </h3>
        <ol className="uk-steps">
          <li>
            <strong>Resources.</strong> HBAI household net income is rebuilt
            from PolicyEngine UK's own components (each income, benefit, tax
            and deduction column), with an integer residual so the rebuild is
            exact. Negative BHC income is reset to zero, as HBAI does. AHC
            deducts rent, water and sewerage, mortgage interest, structural
            insurance and service charges.
          </li>
          <li>
            <strong>Equivalisation.</strong> Income is divided by the
            household's equivalence factor; the modified OECD weights come
            from PolicyEngine UK's parameters, with the AHC companion weights
            under AHC.
          </li>
          <li>
            <strong>Median.</strong> A person-weighted median of equivalised
            income, recomputed for every toggle
            {convention?.value ? ` (convention: ${String(convention.value).replace(/_/g, " ")})` : ""}
            . <SourceLink record={convention} />
          </li>
          <li>
            <strong>Line.</strong> A share of the contemporary median
            (relative), or of an anchor year's published median uprated by a
            price index (absolute), or a budget standard for the family type.
          </li>
          <li>
            <strong>Count.</strong> A person is poor when their household's
            equivalised income is strictly below the line, as in PolicyEngine
            UK and HBAI.
          </li>
        </ol>
      </section>

      <section className="chart-block" aria-labelledby="uk-m-approx">
        <h3 id="uk-m-approx" className="uk-h3">
          Approximations
        </h3>
        <ul className="uk-doc-list">
          {approximations.map((k) => (
            <li key={k}>
              <strong>{presetLabel(presets, k)}</strong> <ApproxBadge />{" "}
              <span className="uk-muted">
                {presets?.[k]?.description || approxNote(k) || ""}
              </span>
            </li>
          ))}
          <li>
            <strong>Material deprivation, persistent low income, full LILEE</strong>{" "}
            <span className="uk-badge">Reference only</span>{" "}
            <span className="uk-muted">
              Published series are shown on the Targets and reference tab; the
              data cannot compute them.
            </span>
          </li>
        </ul>
      </section>

      <section className="chart-block" aria-labelledby="uk-m-scales">
        <h3 id="uk-m-scales" className="uk-h3">
          Equivalence scales
        </h3>
        <ScaleTable scales={refData?.equivalence_scales} />
      </section>

      <section className="chart-block" aria-labelledby="uk-m-params">
        <h3 id="uk-m-params" className="uk-h3">
          Method parameters
        </h3>
        <RecordTable data={refData?.methods} caption="Method parameters" />
      </section>

      <section className="chart-block" aria-labelledby="uk-m-data">
        <h3 id="uk-m-data" className="uk-h3">
          Data
        </h3>
        <p className="chart-sub">
          Population figures come from PolicyEngine UK run on Microcosm UK
          through policyengine.py. Microcosm UK derives from the Family
          Resources Survey and the HMRC Survey of Personal Incomes, so its
          unit-level records are not published here; the live workbench runs
          on published bundles when they exist and on a synthetic
          demonstration bundle otherwise.
        </p>
      </section>
    </div>
  );
}
