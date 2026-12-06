/**
 * Client-side microdata poverty evaluator matching povcalc/engine.py bit-for-bit.
 *
 * Evaluates any arbitrary combination of unit, cash, in-kind, tax, credit,
 * expense, threshold, geographic, tenure, equivalence-scale, anchoring,
 * inflation-index, multiplier, and Pilot PPM toggles across ~55,400 SPM units
 * (or ~60,000 OPM units) in < 5 ms right in the browser.
 */

const HOUSING_SIZE_SCALE = [0, 0.78, 0.9, 1.0, 1.0, 1.22, 1.22];

function housingSizeScale(nper) {
  if (nper <= 1) return 0.78;
  if (nper <= 6) return HOUSING_SIZE_SCALE[nper];
  return 1.4;
}

export function getInflationFactor(refData, indexName, fromYear, toYear) {
  if (!fromYear || fromYear === toYear) return 1.0;
  const idx = refData.inflation_indices[indexName];
  if (!idx) return 1.0;
  const v0 = idx.values[String(fromYear)];
  const v1 = idx.values[String(toYear)];
  return v1 / v0;
}

export function defaultSpecForBase(base) {
  const spmOn = base === "spm";
  const ppmOn = base === "ppm";
  const opmOn = base === "opm";
  const isSpmUnit = spmOn || ppmOn;
  return {
    base,
    unit: isSpmUnit ? "spm" : "opm",
    universe: isSpmUnit ? "all" : "opm",
    // Cash sub-toggles (all ON by default)
    include_ss: true,
    include_ssi: true,
    include_tanf: true,
    include_ui: true,
    include_wc: true,
    include_csp_received: true,
    // In-kind transfers
    include_snap: isSpmUnit,
    include_housing: isSpmUnit,
    include_school_lunch: isSpmUnit,
    include_liheap: isSpmUnit,
    include_wic: isSpmUnit,
    include_broadband: isSpmUnit,
    // Taxes & credits
    include_fedtax_bc: isSpmUnit,
    include_eitc: isSpmUnit,
    include_actc: isSpmUnit,
    include_other_credits: isSpmUnit,
    include_sttax: isSpmUnit,
    include_fica: isSpmUnit,
    // Expenses
    include_work_cc: isSpmUnit,
    work_cc_capped: true,
    include_moop: spmOn, // PPM replaces raw MOOP with HIN/HIB + capped non-premium MOOP
    include_child_support_paid: isSpmUnit,
    // Pilot PPM resource additions
    include_ppm_health_benefit: ppmOn,
    include_ppm_homeowner_flow: ppmOn,
    ppm_owner_mortgage_flow_share: 0.15,
    ppm_owner_nomort_flow_share: 0.7,
    // Thresholds
    threshold_base: base, // "opm" | "spm" | "fpl" | "ppm"
    geographic_adjustment: true,
    tenure_adjustment: spmOn,
    equivalence_scale: "default", // "default" | "nas"
    nas_child_weight: 0.7,
    nas_economy_scale: 0.7,
    // OPM is natively anchored and CPI-U uprated; SPM, HHS FPL, and Pilot PPM are contemporaneous by default
    anchor_year: opmOn ? 2021 : null,
    inflation_index: "cpi_u",
    multiplier: 1.0,
  };
}

export function usesSpmOnlyResources(spec) {
  return (
    spec.include_snap ||
    spec.include_housing ||
    spec.include_school_lunch ||
    spec.include_liheap ||
    spec.include_wic ||
    spec.include_broadband ||
    spec.include_fedtax_bc ||
    spec.include_eitc ||
    spec.include_actc ||
    spec.include_other_credits ||
    spec.include_sttax ||
    spec.include_fica ||
    spec.include_work_cc ||
    spec.include_moop ||
    spec.include_child_support_paid ||
    spec.include_ppm_health_benefit ||
    spec.include_ppm_homeowner_flow
  );
}

/**
 * Evaluate ``spec`` on a single year's decoded unit bundle.
 * Returns weighted poverty rates (%) overall and by age, tenure, and insurance.
 */
export function evaluateBundle(bundle, refData, spec) {
  const t0 = performance.now();
  const yr = bundle.reference_year;
  const yrStr = String(yr);
  const useSpm =
    spec.unit === "spm" ||
    spec.threshold_base === "spm" ||
    spec.threshold_base === "ppm" ||
    usesSpmOnlyResources(spec);
  const u = useSpm ? bundle.spm : bundle.opm;
  const n = u.w_all.length;

  const wAll = u.w_all;
  const wChild = u.w_child;
  const wWork = u.w_work;
  const wOld = u.w_old;
  const wIns = u.w_ins;
  const wUnins = u.w_unins;
  const tenArr = u.ten;
  const fipsArr = u.fips;
  const nperArr = u.nper;
  const kidsArr = u.kids;
  const hageArr = u.hage;

  // Reference constants
  const ancYr = spec.anchor_year;
  const infFactor = ancYr
    ? getInflationFactor(refData, spec.inflation_index, ancYr, yr)
    : 1.0;
  const mult = Number(spec.multiplier) || 1.0;

  const opmMatYear = String(ancYr || yr);
  const opmMat = refData.opm_thresholds[opmMatYear];
  const fplYear = String(ancYr || yr);
  const fplInfo = refData.fpl_guidelines[fplYear];
  const fplC48Base = fplInfo.contiguous_48_dc.base_1;
  const fplC48Inc = fplInfo.contiguous_48_dc.increment;
  const fplAkBase = fplInfo.alaska.base_1;
  const fplAkInc = fplInfo.alaska.increment;
  const fplHiBase = fplInfo.hawaii.base_1;
  const fplHiInc = fplInfo.hawaii.increment;

  const spmBaseCur = refData.spm_base_thresholds[yrStr];
  const spmBaseAnc = ancYr
    ? refData.spm_base_thresholds[String(ancYr)]
    : spmBaseCur;
  const ppmYr = refData.ppm_benchmarks.years[yrStr];
  const ppmAncYr = ancYr
    ? refData.ppm_benchmarks.years[String(ancYr)]
    : ppmYr;
  const tfpAnnual = ppmAncYr.tfp_4p_monthly * 12.0 * infFactor;
  const fmrAnnual = ppmYr.fmr_2br_monthly * 12.0;
  const fmrAncAnnual = ppmAncYr.fmr_2br_monthly * 12.0 * infFactor;
  const otherAnnual = ppmAncYr.other_base_4p_annual * infFactor;
  const ppmHealthScale = ancYr
    ? (ppmAncYr.aca_silver_40_monthly / ppmYr.aca_silver_40_monthly) * infFactor
    : 1.0;

  const nasP = Number(spec.nas_child_weight) || 0.7;
  const nasF = Number(spec.nas_economy_scale) || 0.7;
  const nasRefNorm = Math.pow(2.0 + 2.0 * nasP, nasF);

  const isExactSpmThresh =
    useSpm &&
    spec.threshold_base === "spm" &&
    spec.geographic_adjustment &&
    spec.tenure_adjustment &&
    spec.equivalence_scale === "default" &&
    !ancYr;

  // Totals & poor sums (integers in 1/100 person units)
  let totAll = 0,
    poorAll = 0;
  let totChild = 0,
    poorChild = 0;
  let totWork = 0,
    poorWork = 0;
  let totOld = 0,
    poorOld = 0;
  let totIns = 0,
    poorIns = 0;
  let totUnins = 0,
    poorUnins = 0;
  let totMort = 0,
    poorMort = 0;
  let totNoMort = 0,
    poorNoMort = 0;
  let totRent = 0,
    poorRent = 0;

  for (let i = 0; i < n; i++) {
    // 1. Resources
    let res = useSpm ? u.totval[i] : u.raw21[i];
    if (!spec.include_ss) res -= u.ss[i];
    if (!spec.include_ssi) res -= u.ssi[i];
    if (!spec.include_tanf) res -= u.tanf[i];
    if (!spec.include_ui) res -= u.ui[i];
    if (!spec.include_wc) res -= u.wc[i];
    if (!spec.include_csp_received) res -= u.csp_rec[i];

    const ten = tenArr[i];
    let fmrUnit = 0;

    if (useSpm) {
      if (spec.include_snap) res += u.snap[i];
      if (spec.include_housing) res += u.house[i];
      if (spec.include_school_lunch) res += u.lunch[i];
      if (spec.include_liheap) res += u.liheap[i];
      if (spec.include_wic) res += u.wic[i];
      if (spec.include_broadband) res += u.bb[i];

      if (spec.include_fedtax_bc) res -= u.fedtax_bc[i];
      if (spec.include_eitc) res += u.eitc[i];
      if (spec.include_actc) res += u.actc[i];
      if (spec.include_other_credits) res += u.oth_cred[i];
      if (spec.include_sttax) res -= u.sttax[i];
      if (spec.include_fica) res -= u.fica[i];

      if (spec.include_work_cc) {
        res -= spec.work_cc_capped ? u.wkcc_cap[i] : u.wkcc_uncap[i];
      }
      if (spec.include_moop) res -= u.moop[i];
      if (spec.include_child_support_paid) res -= u.csp_paid[i];

      if (spec.include_ppm_health_benefit) {
        res += u.ppm_hib[i] - u.ppm_prem[i] - u.ppm_nonprem[i];
      }
      if (spec.include_ppm_homeowner_flow || spec.threshold_base === "ppm") {
        const geo = spec.geographic_adjustment ? u.geo10k[i] / 10000.0 : 1.0;
        fmrUnit = fmrAnnual * housingSizeScale(nperArr[i]) * geo;
      }
      if (spec.include_ppm_homeowner_flow) {
        if (ten === 1) res += fmrUnit * spec.ppm_owner_mortgage_flow_share;
        else if (ten === 2) res += fmrUnit * spec.ppm_owner_nomort_flow_share;
      }
    }

    // 2. Threshold
    let thresh = 0;
    if (spec.threshold_base === "opm") {
      if (!useSpm && (!ancYr || (ancYr === 2021 && spec.inflation_index === "cpi_u"))) {
        thresh = u.opm_thresh[i];
      } else {
        const np = Math.min(Math.max(nperArr[i], 1), 9);
        const kd = Math.min(Math.max(Math.min(kidsArr[i], np - 1), 0), 8);
        const eld = np <= 2 && hageArr[i] >= 65 ? 1 : 0;
        const baseVal = opmMat[`${np}|${kd}|${eld}`];
        thresh = ancYr ? Math.round(baseVal * infFactor) : baseVal;
      }
      thresh *= mult;
    } else if (spec.threshold_base === "fpl") {
      const sz = Math.max(nperArr[i], 1);
      const fp = fipsArr[i];
      let b = fplC48Base,
        inc = fplC48Inc;
      if (fp === 2) {
        b = fplAkBase;
        inc = fplAkInc;
      } else if (fp === 15) {
        b = fplHiBase;
        inc = fplHiInc;
      }
      let baseVal = b + inc * (sz - 1);
      if (ancYr && ancYr !== yr) baseVal = Math.round(baseVal * infFactor);
      thresh = baseVal * mult;
    } else if (spec.threshold_base === "spm") {
      if (isExactSpmThresh) {
        thresh = u.spm_thresh[i] * mult;
      } else {
        const curB = spmBaseCur[String(ten)];
        const tgtB =
          (spec.tenure_adjustment
            ? spmBaseAnc[String(ten)]
            : spmBaseAnc["3"]) * infFactor;
        let t = u.spm_thresh[i] * (tgtB / curB);
        if (!spec.geographic_adjustment) {
          const g = u.geo10k[i] / 10000.0;
          if (g > 0) t = t / g;
        }
        if (spec.equivalence_scale === "nas") {
          const ad =
            u.adults[i] === 0 && kidsArr[i] > 0 ? 1 : Math.max(u.adults[i], 0);
          const nasEq = Math.pow(ad + nasP * kidsArr[i], nasF) / nasRefNorm;
          const spmEq = u.eq10k[i] / 10000.0;
          if (spmEq > 0) t = t * (nasEq / spmEq);
        }
        thresh = Math.round(t) * mult;
      }
    } else if (spec.threshold_base === "ppm") {
      let eq = u.eq10k[i] / 10000.0;
      if (spec.equivalence_scale === "nas") {
        const ad =
          u.adults[i] === 0 && kidsArr[i] > 0 ? 1 : Math.max(u.adults[i], 0);
        eq = Math.pow(ad + nasP * kidsArr[i], nasF) / nasRefNorm;
      }
      const foodNeed = tfpAnnual * eq;
      const geo = spec.geographic_adjustment ? u.geo10k[i] / 10000.0 : 1.0;
      const housingNeed = ancYr
        ? fmrAncAnnual * housingSizeScale(nperArr[i]) * geo
        : fmrUnit;
      const otherNeed = otherAnnual * eq;
      const healthNeed = u.ppm_hin[i] * ppmHealthScale;
      thresh = Math.round(foodNeed + housingNeed + otherNeed + healthNeed) * mult;
    }

    // 3. Accumulate subgroup weights
    const wa = wAll[i];
    const wc = wChild[i];
    const ww = wWork[i];
    const wo = wOld[i];
    const wi = wIns[i];
    const wu = wUnins[i];

    totAll += wa;
    totChild += wc;
    totWork += ww;
    totOld += wo;
    totIns += wi;
    totUnins += wu;
    if (ten === 1) totMort += wa;
    else if (ten === 2) totNoMort += wa;
    else totRent += wa;

    if (res < thresh) {
      poorAll += wa;
      poorChild += wc;
      poorWork += ww;
      poorOld += wo;
      poorIns += wi;
      poorUnins += wu;
      if (ten === 1) poorMort += wa;
      else if (ten === 2) poorNoMort += wa;
      else poorRent += wa;
    }
  }

  const pct = (p, t) => (t > 0 ? (p / t) * 100.0 : 0.0);
  const elapsedMs = performance.now() - t0;

  return {
    reference_year: yr,
    unit_used: useSpm ? "spm" : "opm",
    n_units: n,
    elapsed_ms: Math.round(elapsedMs * 10) / 10,
    all_pct: pct(poorAll, totAll),
    child_pct: pct(poorChild, totChild),
    working_age_pct: pct(poorWork, totWork),
    older_adult_pct: pct(poorOld, totOld),
    owner_with_mortgage_pct: pct(poorMort, totMort),
    owner_without_mortgage_pct: pct(poorNoMort, totNoMort),
    renter_pct: pct(poorRent, totRent),
    insured_pct: pct(poorIns, totIns),
    uninsured_pct: pct(poorUnins, totUnins),
    poor_thousands: poorAll / 100000.0,
    universe_thousands: totAll / 100000.0,
  };
}

/**
 * Decode a gzipped unit bundle in the browser, handling both transparently
 * browser-decompressed responses (when the server sends Content-Encoding: gzip)
 * and raw gzip payloads (detected via 0x1f 0x8b magic bytes).
 */
export async function fetchGzipJson(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status} fetching ${url}`);
  const buf = new Uint8Array(await res.arrayBuffer());
  if (buf.length >= 2 && buf[0] === 0x1f && buf[1] === 0x8b) {
    const ds = new DecompressionStream("gzip");
    const stream = new Blob([buf]).stream().pipeThrough(ds);
    const text = await new Response(stream).text();
    return JSON.parse(text);
  }
  return JSON.parse(new TextDecoder("utf-8").decode(buf));
}

/**
 * Generate a matching Python snippet for the live UI configuration.
 */
export function generatePythonSnippetFromSpec(spec, year) {
  const overrides = [];
  const baseDef = defaultSpecForBase(spec.base);
  for (const [k, v] of Object.entries(spec)) {
    if (k === "base") continue;
    if (v !== baseDef[k]) {
      const val =
        typeof v === "string"
          ? `"${v}"`
          : typeof v === "boolean"
            ? v
              ? "True"
              : "False"
            : v === null
              ? "None"
              : String(v);
      overrides.push(`    ${k}=${val},`);
    }
  }
  const body =
    overrides.length > 0
      ? `PovertyMeasure.from_base(\n    "${spec.base}",\n${overrides.join("\n")}\n)`
      : `PovertyMeasure.from_base("${spec.base}")`;
  return `from povcalc import PovertyMeasure, evaluate_measure, load_asec_microdata, verify_microdata_identities

df = load_asec_microdata(${year})
assert verify_microdata_identities(df).all_core_zero

spec = ${body}
print(evaluate_measure(df, spec))`;
}

/**
 * Generate a matching Stata 16+ snippet for the live UI configuration.
 */
export function generateStataSnippetFromSpec(spec, year) {
  const py = generatePythonSnippetFromSpec(spec, year);
  return `* Reproducible Stata 16+ replication (RY${year})
version 16.0
clear all
python:
${py}
end
* For pure native Stata (.do without Python), run in Python:
*   from povcalc import generate_stata_do
*   open("replicate_${year}.do", "w").write(generate_stata_do(spec, ${year}, mode="native"))`;
}
