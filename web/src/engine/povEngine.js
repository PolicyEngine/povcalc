/**
 * Client-side measure-agnostic poverty evaluator matching povcalc/engine.py.
 *
 * Zero measure-specific names ("spm", "opm", "fpl", "ppm") exist inside the
 * specification schema; named measures are pure presets over atomic rules.
 */

const HOUSING_SIZE_SCALE = [0, 0.78, 0.9, 1.0, 1.0, 1.22, 1.22];
const TENURE_CODE_TO_KEY = {
  1: "owner_with_mortgage",
  2: "owner_without_mortgage",
  3: "renter",
};

function housingSizeScale(nper) {
  if (nper <= 1) return 0.78;
  if (nper <= 6) return HOUSING_SIZE_SCALE[nper];
  return 1.4;
}

function betsonThreeParam(adults, kids) {
  const a = adults === 0 && kids > 0 ? 1.0 : Math.max(adults, 0);
  const k = Math.max(kids, 0);
  const ref = Math.pow(3.0, 0.7);
  if (a === 1 && k === 0) return 1.0 / ref;
  if (a === 2 && k === 0) return 1.41 / ref;
  if (a === 1 && k >= 1) return Math.pow(1.0 + 0.8 + 0.5 * (k - 1), 0.7) / ref;
  return Math.pow(a + 0.5 * k, 0.7) / ref;
}

export function getInflationFactor(refData, indexName, fromYear, toYear) {
  if (!fromYear || fromYear === toYear) return 1.0;
  const idx = refData.inflation_indices[indexName];
  if (!idx) return 1.0;
  return idx.values[String(toYear)] / idx.values[String(fromYear)];
}

export function defaultSpecForPreset(preset) {
  const afterTaxDefaults = {
    pool_related_subfamilies: true,
    pool_cohabiting_partners: true,
    pool_foster_children: true,
    pool_unrelated_children_under_15: true,
    exclude_unrelated_children_under_15: false,
    include_social_security: true,
    include_ssi: true,
    include_tanf: true,
    include_unemployment_insurance: true,
    include_workers_comp: true,
    include_child_support_received: true,
    include_snap: true,
    include_housing_subsidies: true,
    include_school_lunch: true,
    include_liheap: true,
    include_wic: true,
    include_broadband_subsidies: true,
    include_federal_income_tax: true,
    include_eitc: true,
    include_refundable_ctc: true,
    include_other_refundable_credits: true,
    include_state_income_tax: true,
    include_payroll_tax: true,
    deduct_work_and_childcare: true,
    cap_work_and_childcare: true,
    deduct_medical_oop: true,
    deduct_child_support_paid: true,
    include_health_insurance_benefit: false,
    include_homeowner_net_flow: false,
    homeowner_mortgage_flow_share: 0.15,
    homeowner_free_and_clear_flow_share: 0.7,
    tax_model: "census_tax_model",
    transfer_source: "reported_receipt",
    threshold_structure: "component_basket",
    food_standard: "ce_expenditures",
    housing_standard: "ce_expenditures",
    ce_include_clothing: true,
    ce_include_telephone: true,
    ce_include_internet: true,
    ce_include_inkind: true,
    ce_reference_share: 0.82,
    harmonize_ce_methodology: false,
    other_needs_multiplier: 1.2,
    include_health_insurance_need: false,
    geographic_adjustment: "acs_rent_index",
    housing_tenure_split: true,
    equivalence_scale: "three_parameter",
    nas_child_weight: 0.7,
    nas_economy_scale: 0.7,
    anchor_year: null,
    inflation_index: "cpi_u",
    threshold_multiplier: 1.0,
  };

  const cashOnlyDefaults = {
    ...afterTaxDefaults,
    pool_cohabiting_partners: false,
    pool_foster_children: false,
    pool_unrelated_children_under_15: false,
    exclude_unrelated_children_under_15: true,
    include_snap: false,
    include_housing_subsidies: false,
    include_school_lunch: false,
    include_liheap: false,
    include_wic: false,
    include_broadband_subsidies: false,
    include_federal_income_tax: false,
    include_eitc: false,
    include_refundable_ctc: false,
    include_other_refundable_credits: false,
    include_state_income_tax: false,
    include_payroll_tax: false,
    deduct_work_and_childcare: false,
    deduct_medical_oop: false,
    deduct_child_support_paid: false,
    transfer_source: "reported_receipt",
    threshold_structure: "orshansky_food_multiplier",
    geographic_adjustment: "none",
    housing_tenure_split: false,
    equivalence_scale: "orshansky_48cell",
    anchor_year: null,
  };

  if (preset === "opm") return { ...cashOnlyDefaults };
  if (preset === "spm") return { ...afterTaxDefaults };
  if (preset === "fpl") {
    return {
      ...cashOnlyDefaults,
      threshold_structure: "administrative_guideline",
      geographic_adjustment: "alaska_hawaii",
      equivalence_scale: "linear_per_person",
      anchor_year: null,
    };
  }
  if (preset === "hipm") {
    return {
      ...afterTaxDefaults,
      deduct_medical_oop: false,
      include_health_insurance_benefit: true,
      include_health_insurance_need: true,
    };
  }
  if (preset === "ppm") {
    return {
      ...afterTaxDefaults,
      deduct_medical_oop: false,
      include_health_insurance_benefit: true,
      include_homeowner_net_flow: true,
      threshold_structure: "component_basket",
      food_standard: "usda_tfp",
      housing_standard: "hud_fmr",
      ce_include_clothing: true,
      ce_include_telephone: true,
      ce_include_internet: true,
      other_needs_multiplier: 1.2,
      include_health_insurance_need: true,
      housing_tenure_split: false,
    };
  }
  return { ...afterTaxDefaults };
}

export function usesAnyInkind(spec) {
  return (
    spec.include_snap ||
    spec.include_housing_subsidies ||
    spec.include_school_lunch ||
    spec.include_liheap ||
    spec.include_wic ||
    spec.include_broadband_subsidies
  );
}

export function requiresCohabitingUnit(spec) {
  const needsCensusInkind =
    spec.transfer_source === "reported_receipt" && usesAnyInkind(spec);
  return (
    needsCensusInkind ||
    spec.deduct_work_and_childcare ||
    spec.deduct_child_support_paid
  );
}

function isDefaultBlsCeBasket(spec) {
  return (
    spec.food_standard === "ce_expenditures" &&
    spec.housing_standard === "ce_expenditures" &&
    spec.ce_include_clothing &&
    spec.ce_include_telephone &&
    spec.ce_include_internet &&
    spec.ce_include_inkind &&
    Math.abs(Number(spec.ce_reference_share) - 0.82) < 1e-9 &&
    Math.abs(Number(spec.other_needs_multiplier) - 1.2) < 1e-9
  );
}

function componentBasket2a2c(refData, yearStr, spec) {
  const ceYr = refData.ce_components.years[yearStr];
  const p = ceYr.pooled;
  const bt = ceYr.by_tenure;
  const ppmYr = refData.ppm_benchmarks.years[yearStr];

  const share = Number(spec.ce_reference_share);
  const mult = Number(spec.other_needs_multiplier);
  const incIk = Boolean(spec.ce_include_inkind);

  const food4p =
    spec.food_standard === "usda_tfp"
      ? ppmYr.tfp_4p_monthly * 12.0
      : share * (p.food + (incIk ? p.nslp + p.wic : 0.0));

  const clothing4p = spec.ce_include_clothing ? share * p.clothing : 0.0;
  const telephone4p = spec.ce_include_telephone ? share * p.telephone : 0.0;
  const internet4p = spec.ce_include_internet
    ? share * (p.internet + (incIk ? p.broadband : 0.0))
    : 0.0;

  let housingPooled4p = 0.0;
  const housingByTenure = { 1: 0, 2: 0, 3: 0 };
  if (spec.housing_standard === "hud_fmr") {
    housingPooled4p = ppmYr.fmr_2br_monthly * 12.0;
    housingByTenure[1] = housingPooled4p;
    housingByTenure[2] = housingPooled4p;
    housingByTenure[3] = housingPooled4p;
  } else {
    housingPooled4p =
      share *
      (p.shelter +
        p.utilities +
        (incIk ? p.liheap + p.rental_assistance : 0.0));
    for (const tCode of [1, 2, 3]) {
      const tKey = TENURE_CODE_TO_KEY[tCode];
      if (spec.housing_tenure_split) {
        housingByTenure[tCode] =
          share *
          (bt[tKey].shelter +
            bt[tKey].utilities +
            (incIk ? bt[tKey].liheap + bt[tKey].rental_assistance : 0.0));
      } else {
        housingByTenure[tCode] = housingPooled4p;
      }
    }
  }

  const corePooled =
    food4p + clothing4p + telephone4p + internet4p + housingPooled4p;
  const other4p = (mult - 1.0) * corePooled;
  const nonFoodNonHousing4p = clothing4p + telephone4p + internet4p + other4p;
  const nonHousing4p = food4p + nonFoodNonHousing4p;

  const totalByTenure = {
    1: nonHousing4p + housingByTenure[1],
    2: nonHousing4p + housingByTenure[2],
    3: nonHousing4p + housingByTenure[3],
  };
  const housingShareByTenure = {
    1: totalByTenure[1] > 0 ? housingByTenure[1] / totalByTenure[1] : 0,
    2: totalByTenure[2] > 0 ? housingByTenure[2] / totalByTenure[2] : 0,
    3: totalByTenure[3] > 0 ? housingByTenure[3] / totalByTenure[3] : 0,
  };

  const pub = ceYr.published_bls_thresholds_082;
  const defaultBlsByTenure = {
    1: pub.owner_with_mortgage,
    2: pub.owner_without_mortgage,
    3: pub.renter,
  };
  const mix = ceYr.tenure_mix;
  const defaultBlsPooled =
    mix.owner_with_mortgage * pub.owner_with_mortgage +
    mix.owner_without_mortgage * pub.owner_without_mortgage +
    mix.renter * pub.renter;

  return {
    food4p,
    nonFoodNonHousing4p,
    nonHousing4p,
    housingByTenure,
    housingShareByTenure,
    totalByTenure,
    defaultBlsByTenure,
    defaultBlsPooled,
    mix,
  };
}

function recoverMgiAt(geoVal, ten, ceCurShares) {
  const s =
    ten === 1
      ? ceCurShares.owner_with_mortgage
      : ten === 2
        ? ceCurShares.owner_without_mortgage
        : ceCurShares.renter;
  const mgi = 1.0 + (geoVal - 1.0) / (s > 0 ? s : 0.43);
  return Math.min(Math.max(mgi, 0.4), 3.0);
}

/**
 * Evaluate any measure-agnostic ``spec`` on a year's decoded unit bundle.
 */
export function evaluateBundle(bundle, refData, spec) {
  const t0 = performance.now();
  const yr = bundle.reference_year ?? bundle.year;
  const yrStr = String(yr);
  const isCalculatedOnly = Boolean(bundle.calculated_only);

  const useCohab =
    spec.pool_cohabiting_partners ||
    spec.pool_foster_children ||
    spec.pool_unrelated_children_under_15 ||
    requiresCohabitingUnit(spec) ||
    (isCalculatedOnly && usesAnyInkind(spec));
  const u = useCohab
    ? bundle.cohabiting
    : spec.pool_related_subfamilies || !bundle.split_related
      ? bundle.related
      : bundle.split_related;
  const n = u.w_all.length;

  const wAll = u.w_all;
  const wChild = u.w_child;
  const wWork = u.w_work;
  const wOld = u.w_old;
  const wIns = u.w_ins;
  const wUnins = u.w_unins;
  const wWhite = u.w_white || null;
  const wBlack = u.w_black || null;
  const wHisp = u.w_hisp || null;
  const wAsian = u.w_asian || null;
  const wOther = u.w_other || null;
  const wMetro = u.w_metro || null;
  const wNonMetro = u.w_nonmetro || null;
  const tfpArr = u.tfp || null;
  const tenArr = u.ten;
  const fipsArr = u.fips;
  const nperArr = u.nper;
  const kidsArr = u.kids;
  const adultsArr = u.adults;
  const hageArr = u.hage;
  const geo10k = u.geo10k;

  const ancYr = spec.anchor_year;
  const targetYrStr = String(ancYr || yr);
  const infFactor = ancYr
    ? getInflationFactor(refData, spec.inflation_index, ancYr, yr)
    : 1.0;
  const mult = Number(spec.threshold_multiplier) || 1.0;

  const orshMat = refData.opm_thresholds[targetYrStr];
  const hhsInfo = refData.fpl_guidelines[targetYrStr];
  const hhsC48Base = hhsInfo.contiguous_48_dc.base_1;
  const hhsC48Inc = hhsInfo.contiguous_48_dc.increment;
  const hhsAkBase = hhsInfo.alaska.base_1;
  const hhsAkInc = hhsInfo.alaska.increment;
  const hhsHiBase = hhsInfo.hawaii.base_1;
  const hhsHiInc = hhsInfo.hawaii.increment;

  const ceBaseCur = refData.spm_base_thresholds[yrStr];
  const ceBaseTarget = refData.spm_base_thresholds[targetYrStr];
  const ceCurShares =
    refData.ce_components.years[yrStr]?.housing_share_of_threshold || {
      owner_with_mortgage: 0.43,
      owner_without_mortgage: 0.31,
      renter: 0.43,
    };

  const polYr = refData.ppm_benchmarks.years[yrStr];
  const polTarget = refData.ppm_benchmarks.years[targetYrStr];
  const fmrCurAnnual = polYr.fmr_2br_monthly * 12.0;
  const fmrTargetAnnual = polTarget.fmr_2br_monthly * 12.0 * infFactor;
  const tfpScale =
    (polTarget.tfp_4p_monthly / polYr.tfp_4p_monthly) * infFactor;
  const healthNeedScale = ancYr
    ? (polTarget.aca_silver_40_monthly / polYr.aca_silver_40_monthly) * infFactor
    : 1.0;

  const comp =
    spec.threshold_structure === "component_basket"
      ? componentBasket2a2c(refData, targetYrStr, spec)
      : null;

  const useHarmonizedCe =
    spec.threshold_structure === "component_basket" &&
    spec.food_standard === "ce_expenditures" &&
    spec.housing_standard === "ce_expenditures" &&
    (Boolean(spec.harmonize_ce_methodology) || !isDefaultBlsCeBasket(spec));

  let asecPooledTarget = 0.0;
  const ceRefBaseByTen = { 1: 0, 2: 0, 3: 0 };
  if (
    comp &&
    spec.food_standard === "ce_expenditures" &&
    spec.housing_standard === "ce_expenditures"
  ) {
    asecPooledTarget =
      comp.mix.owner_with_mortgage * ceBaseTarget["1"] +
      comp.mix.owner_without_mortgage * ceBaseTarget["2"] +
      comp.mix.renter * ceBaseTarget["3"];
    for (const tCode of [1, 2, 3]) {
      if (useHarmonizedCe) {
        ceRefBaseByTen[tCode] = comp.totalByTenure[tCode] * infFactor;
      } else if (spec.housing_tenure_split) {
        ceRefBaseByTen[tCode] = ceBaseTarget[String(tCode)] * infFactor;
      } else {
        ceRefBaseByTen[tCode] = asecPooledTarget * infFactor;
      }
    }
  }

  const nasP = Number(spec.nas_child_weight) || 0.7;
  const nasF = Number(spec.nas_economy_scale) || 0.7;
  const nasRefNorm = Math.pow(2.0 + 2.0 * nasP, nasF);

  const isExactCensusCe =
    spec.threshold_structure === "component_basket" &&
    !useHarmonizedCe &&
    isDefaultBlsCeBasket(spec) &&
    useCohab &&
    spec.geographic_adjustment === "acs_rent_index" &&
    spec.housing_tenure_split &&
    spec.equivalence_scale === "three_parameter" &&
    !ancYr;

  const isReportedDollarsOnly =
    !isCalculatedOnly && spec.transfer_source === "reported_dollars_only";
  const isPeTransfers =
    !isCalculatedOnly &&
    spec.transfer_source === "policyengine" &&
    Boolean(u.pe_snap);

  // Select tax model arrays (Census Tax Model, NBER TAXSIM 35, or PolicyEngine US).
  // For calculated-only datasets (Microcosm), base arrays are already PolicyEngine US calculated.
  let taxFedBc = u.fedtax_bc;
  let taxEitc = u.eitc;
  let taxActc = u.actc;
  let taxOthCred = u.oth_cred;
  let taxSt = u.sttax;
  let taxFica = u.fica;
  let taxModelAvailable = true;
  if (!isCalculatedOnly && spec.tax_model === "taxsim") {
    if (u.ts_fedtax_bc) {
      taxFedBc = u.ts_fedtax_bc;
      taxEitc = u.ts_eitc;
      taxActc = u.ts_actc;
      taxOthCred = u.ts_oth_cred;
      taxSt = u.ts_sttax;
      taxFica = u.ts_fica;
    } else {
      taxModelAvailable = false;
    }
  } else if (!isCalculatedOnly && spec.tax_model === "policyengine") {
    if (u.pe_fedtax_bc) {
      taxFedBc = u.pe_fedtax_bc;
      taxEitc = u.pe_eitc;
      taxActc = u.pe_actc;
      taxOthCred = u.pe_oth_cred;
      taxSt = u.pe_sttax;
      taxFica = u.pe_fica;
    } else {
      taxModelAvailable = false;
    }
  }
  const transferSourceAvailable =
    isCalculatedOnly ||
    spec.transfer_source !== "policyengine" ||
    isPeTransfers;

  const geoMultAt = (i) => {
    if (spec.geographic_adjustment === "none") return 1.0;
    if (spec.geographic_adjustment === "acs_rent_index") {
      return geo10k[i] / 10000.0;
    }
    const fp = fipsArr[i];
    return fp === 2 ? 1.25 : fp === 15 ? 1.15 : 1.0;
  };

  const mgiMultAt = (i) => {
    if (spec.geographic_adjustment === "none") return 1.0;
    if (spec.geographic_adjustment === "acs_rent_index") {
      return recoverMgiAt(geo10k[i] / 10000.0, tenArr[i], ceCurShares);
    }
    const fp = fipsArr[i];
    return fp === 2 ? 1.25 : fp === 15 ? 1.15 : 1.0;
  };

  const eqScaleAt = (i) => {
    if (spec.equivalence_scale === "three_parameter") {
      return useCohab
        ? u.eq10k[i] / 10000.0
        : betsonThreeParam(adultsArr[i], kidsArr[i]);
    }
    if (spec.equivalence_scale === "nas_two_parameter") {
      const ad =
        adultsArr[i] === 0 && kidsArr[i] > 0 ? 1 : Math.max(adultsArr[i], 0);
      return Math.pow(ad + nasP * kidsArr[i], nasF) / nasRefNorm;
    }
    if (spec.equivalence_scale === "linear_per_person") {
      return (1.0 + 0.35 * (nperArr[i] - 1.0)) / (1.0 + 0.35 * 3.0);
    }
    return useCohab
      ? u.eq10k[i] / 10000.0
      : betsonThreeParam(adultsArr[i], kidsArr[i]);
  };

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
  let totWhite = 0,
    poorWhite = 0;
  let totBlack = 0,
    poorBlack = 0;
  let totHisp = 0,
    poorHisp = 0;
  let totAsian = 0,
    poorAsian = 0;
  let totOther = 0,
    poorOther = 0;
  let totMetro = 0,
    poorMetro = 0;
  let totNonMetro = 0,
    poorNonMetro = 0;
  let poorDeep50 = 0;
  let poorNear200 = 0;
  let fgt1Num = 0;
  const stateTot = new Float64Array(60);
  const statePoor = new Float64Array(60);
  let totMort = 0,
    poorMort = 0;
  let totNoMort = 0,
    poorNoMort = 0;
  let totRent = 0,
    poorRent = 0;

  for (let i = 0; i < n; i++) {
    // 1. Resources
    let res = u.cash[i];
    if (!spec.include_social_security) res -= u.ss[i];
    if (isPeTransfers) {
      if (spec.include_ssi) res += u.pe_ssi[i] - u.ssi[i];
      else res -= u.ssi[i];
      if (spec.include_tanf) res += u.pe_tanf[i] - u.tanf[i];
      else res -= u.tanf[i];
    } else {
      if (!spec.include_ssi) res -= u.ssi[i];
      if (!spec.include_tanf) res -= u.tanf[i];
    }
    if (!spec.include_unemployment_insurance) res -= u.ui[i];
    if (!spec.include_workers_comp) res -= u.wc[i];
    if (!spec.include_child_support_received) res -= u.csp_rec[i];

    // Taxes, credits, and MOOP work on BOTH sharing units
    if (spec.include_federal_income_tax) res -= taxFedBc[i];
    if (spec.include_eitc) res += taxEitc[i];
    if (spec.include_refundable_ctc) res += taxActc[i];
    if (spec.include_other_refundable_credits) res += taxOthCred[i];
    if (spec.include_state_income_tax) res -= taxSt[i];
    if (spec.include_payroll_tax) res -= taxFica[i];
    if (spec.deduct_medical_oop) res -= u.moop[i];

    // In-kind transfers: PolicyEngine US, reported-dollars-only, or CPS ASEC reported receipt
    if (isPeTransfers) {
      if (spec.include_snap) res += u.pe_snap[i];
      if (spec.include_housing_subsidies) res += u.pe_house[i];
      if (spec.include_school_lunch) res += u.pe_lunch[i];
      if (spec.include_liheap) res += u.pe_liheap[i];
      if (spec.include_wic) res += u.pe_wic[i];
      if (spec.include_broadband_subsidies) res += u.pe_bb[i];
    } else if (isReportedDollarsOnly) {
      if (spec.include_snap) res += u.rep_snap[i];
      if (spec.include_liheap) res += u.rep_liheap[i];
      // Housing, school lunch, WIC, broadband are yes/no-only in ASEC ($0 here)
    } else if (useCohab) {
      if (spec.include_snap) res += u.snap[i];
      if (spec.include_housing_subsidies) res += u.house[i];
      if (spec.include_school_lunch) res += u.lunch[i];
      if (spec.include_liheap) res += u.liheap[i];
      if (spec.include_wic) res += u.wic[i];
      if (spec.include_broadband_subsidies) res += u.bb[i];
    }

    if (useCohab) {
      if (spec.deduct_work_and_childcare) {
        res -= spec.cap_work_and_childcare ? u.wkcc_cap[i] : u.wkcc_uncap[i];
      }
      if (spec.deduct_child_support_paid) res -= u.csp_paid[i];
    }

    if (spec.include_health_insurance_benefit) {
      res += Math.max(u.hib[i] - u.prem[i], 0.0) - u.nonprem[i];
    }

    const ten = tenArr[i];
    if (spec.include_homeowner_net_flow) {
      const fmrUnit = fmrCurAnnual * housingSizeScale(nperArr[i]) * mgiMultAt(i);
      if (ten === 1) res += fmrUnit * spec.homeowner_mortgage_flow_share;
      else if (ten === 2)
        res += fmrUnit * spec.homeowner_free_and_clear_flow_share;
    }

    // 2. Threshold
    let baseThresh = 0;
    if (spec.threshold_structure === "orshansky_food_multiplier") {
      if (!useCohab && !ancYr) {
        baseThresh = u.orsh_thresh[i];
      } else {
        const np = Math.min(Math.max(nperArr[i], 1), 9);
        const kd = Math.min(Math.max(Math.min(kidsArr[i], np - 1), 0), 8);
        const eld = np <= 2 && hageArr[i] >= 65 ? 1 : 0;
        const val = orshMat[`${np}|${kd}|${eld}`];
        baseThresh = ancYr ? Math.round(val * infFactor) : val;
      }
      if (spec.geographic_adjustment !== "none") {
        baseThresh = Math.round(baseThresh * geoMultAt(i));
      }
    } else if (spec.threshold_structure === "administrative_guideline") {
      const sz = Math.max(nperArr[i], 1);
      if (spec.geographic_adjustment === "alaska_hawaii") {
        const fp = fipsArr[i];
        let b = hhsC48Base,
          inc = hhsC48Inc;
        if (fp === 2) {
          b = hhsAkBase;
          inc = hhsAkInc;
        } else if (fp === 15) {
          b = hhsHiBase;
          inc = hhsHiInc;
        }
        baseThresh = b + inc * (sz - 1);
      } else {
        baseThresh = hhsC48Base + hhsC48Inc * (sz - 1);
        if (spec.geographic_adjustment === "acs_rent_index") {
          baseThresh *= geo10k[i] / 10000.0;
        }
      }
      if (ancYr && ancYr !== yr) baseThresh = Math.round(baseThresh * infFactor);
    } else if (spec.threshold_structure === "component_basket") {
      if (
        spec.food_standard === "ce_expenditures" &&
        spec.housing_standard === "ce_expenditures"
      ) {
        if (isExactCensusCe) {
          baseThresh = u.ce_thresh[i];
        } else if (useHarmonizedCe) {
          const targetB = ceRefBaseByTen[ten];
          let gCustom = geoMultAt(i);
          if (spec.geographic_adjustment === "acs_rent_index") {
            const sh = comp.housingShareByTenure[ten];
            gCustom = sh * mgiMultAt(i) + (1.0 - sh);
          }
          baseThresh = Math.round(targetB * eqScaleAt(i) * gCustom);
        } else {
          const targetB = ceRefBaseByTen[ten];
          if (
            useCohab &&
            (spec.geographic_adjustment === "acs_rent_index" ||
              spec.geographic_adjustment === "none")
          ) {
            const curB = ceBaseCur[String(ten)];
            let t = u.ce_thresh[i] * (targetB / curB);
            if (spec.geographic_adjustment === "none") {
              const g = geo10k[i] / 10000.0;
              if (g > 0) t /= g;
            }
            if (spec.equivalence_scale !== "three_parameter") {
              const spmEq = u.eq10k[i] / 10000.0;
              if (spmEq > 0) t *= eqScaleAt(i) / spmEq;
            }
            baseThresh = Math.round(t);
          } else {
            baseThresh = Math.round(targetB * eqScaleAt(i) * geoMultAt(i));
          }
        }
      } else if (spec.housing_standard === "ce_expenditures") {
        const eq = eqScaleAt(i);
        const foodUnit = tfpArr
          ? tfpArr[i] * tfpScale
          : comp.food4p * infFactor * eq;
        const nonFoodUnit = comp.nonFoodNonHousing4p * infFactor * eq;
        const housingUnit =
          comp.housingByTenure[ten] * infFactor * eq * mgiMultAt(i);
        baseThresh = Math.round(foodUnit + nonFoodUnit + housingUnit);
      } else {
        const eq = eqScaleAt(i);
        const nonHousing =
          spec.food_standard === "usda_tfp" && tfpArr
            ? tfpArr[i] * tfpScale + comp.nonFoodNonHousing4p * infFactor * eq
            : comp.nonHousing4p * infFactor * eq;
        const housing =
          fmrTargetAnnual * housingSizeScale(nperArr[i]) * mgiMultAt(i);
        baseThresh = Math.round(nonHousing + housing);
      }
    }

    // Optional orthogonal Health Insurance Need
    if (spec.include_health_insurance_need) {
      baseThresh = Math.round(baseThresh + u.hin[i] * healthNeedScale);
    }

    const thresh = baseThresh * mult;

    // 3. Accumulate subgroup weights
    const wa = wAll[i];
    const wc = wChild[i];
    const ww = wWork[i];
    const wo = wOld[i];
    const wi = wIns[i];
    const wu = wUnins[i];
    const wwh = wWhite ? wWhite[i] : 0;
    const wbl = wBlack ? wBlack[i] : 0;
    const whi = wHisp ? wHisp[i] : 0;
    const was = wAsian ? wAsian[i] : 0;
    const wot = wOther ? wOther[i] : 0;
    const wme = wMetro ? wMetro[i] : 0;
    const wnm = wNonMetro ? wNonMetro[i] : 0;
    const fp = fipsArr[i];

    totAll += wa;
    totChild += wc;
    totWork += ww;
    totOld += wo;
    totIns += wi;
    totUnins += wu;
    totWhite += wwh;
    totBlack += wbl;
    totHisp += whi;
    totAsian += was;
    totOther += wot;
    totMetro += wme;
    totNonMetro += wnm;
    if (fp >= 1 && fp < 60) stateTot[fp] += wa;
    if (ten === 1) totMort += wa;
    else if (ten === 2) totNoMort += wa;
    else totRent += wa;

    if (res < 0.5 * thresh) poorDeep50 += wa;
    if (res < 2.0 * thresh) poorNear200 += wa;
    if (res < thresh) {
      poorAll += wa;
      poorChild += wc;
      poorWork += ww;
      poorOld += wo;
      poorIns += wi;
      poorUnins += wu;
      poorWhite += wwh;
      poorBlack += wbl;
      poorHisp += whi;
      poorAsian += was;
      poorOther += wot;
      poorMetro += wme;
      poorNonMetro += wnm;
      if (fp >= 1 && fp < 60) statePoor[fp] += wa;
      if (ten === 1) poorMort += wa;
      else if (ten === 2) poorNoMort += wa;
      else poorRent += wa;
      if (thresh > 0) {
        const gapFrac = Math.min(Math.max((thresh - Math.max(res, 0)) / thresh, 0), 1);
        fgt1Num += wa * gapFrac;
      }
    }
  }

  const pct = (p, t) => (t > 0 ? (p / t) * 100.0 : 0.0);
  const byState = {};
  for (let f = 1; f < 60; f++) {
    if (stateTot[f] > 0) {
      byState[String(f)] = {
        poor_w: statePoor[f],
        tot_w: stateTot[f],
        pct: pct(statePoor[f], stateTot[f]),
      };
    }
  }
  return {
    reference_year: yr,
    n_units: n,
    tax_model_available: taxModelAvailable,
    transfer_source_available: transferSourceAvailable,
    elapsed_ms: Math.round((performance.now() - t0) * 10) / 10,
    all_pct: pct(poorAll, totAll),
    child_pct: pct(poorChild, totChild),
    working_age_pct: pct(poorWork, totWork),
    older_adult_pct: pct(poorOld, totOld),
    white_pct: pct(poorWhite, totWhite),
    black_pct: pct(poorBlack, totBlack),
    hispanic_pct: pct(poorHisp, totHisp),
    asian_pct: pct(poorAsian, totAsian),
    other_race_pct: pct(poorOther, totOther),
    metro_pct: pct(poorMetro, totMetro),
    nonmetro_pct: pct(poorNonMetro, totNonMetro),
    owner_with_mortgage_pct: pct(poorMort, totMort),
    owner_without_mortgage_pct: pct(poorNoMort, totNoMort),
    renter_pct: pct(poorRent, totRent),
    insured_pct: pct(poorIns, totIns),
    uninsured_pct: pct(poorUnins, totUnins),
    deep_50_pct: pct(poorDeep50, totAll),
    near_200_pct: pct(poorNear200, totAll),
    fgt1_pct: pct(fgt1Num, totAll),
    by_state: byState,
    poor_thousands: poorAll / 100000.0,
    universe_thousands: totAll / 100000.0,
  };
}

export async function fetchGzipJson(url, onProgress) {
  const res = await fetch(url);
  if (!res.ok) throw new Error(`HTTP ${res.status} fetching ${url}`);
  const total = Number(res.headers.get("Content-Length")) || 0;
  let buf;
  if (res.body && typeof res.body.getReader === "function") {
    const reader = res.body.getReader();
    const chunks = [];
    let loaded = 0;
    let lastEmit = 0;
    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      chunks.push(value);
      loaded += value.byteLength;
      const now = performance.now();
      if (onProgress && (now - lastEmit > 80 || (total > 0 && loaded >= total))) {
        lastEmit = now;
        onProgress({
          stage: "downloading",
          loaded,
          total,
          pct: total > 0 ? Math.min(99, Math.round((loaded / total) * 100)) : null,
        });
      }
    }
    buf = new Uint8Array(loaded);
    let offset = 0;
    for (const c of chunks) {
      buf.set(c, offset);
      offset += c.byteLength;
    }
  } else {
    buf = new Uint8Array(await res.arrayBuffer());
  }
  if (onProgress) {
    onProgress({ stage: "parsing", loaded: buf.byteLength, total: total || buf.byteLength, pct: 99 });
  }
  if (buf.length >= 2 && buf[0] === 0x1f && buf[1] === 0x8b) {
    const ds = new DecompressionStream("gzip");
    const stream = new Blob([buf]).stream().pipeThrough(ds);
    const text = await new Response(stream).text();
    return JSON.parse(text);
  }
  return JSON.parse(new TextDecoder("utf-8").decode(buf));
}

export function generatePythonSnippetFromSpec(
  spec,
  activePreset,
  year,
  dataset = "cps",
) {
  const baseName = activePreset || "spm";
  const baseDef = defaultSpecForPreset(baseName);
  const effectiveSpec =
    dataset === "microcosm"
      ? { ...spec, tax_model: "policyengine", transfer_source: "policyengine" }
      : spec;
  const overrides = [];
  for (const [k, v] of Object.entries(effectiveSpec)) {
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
  const presetKey =
    baseName === "fpl"
      ? "fpl_100pct"
      : baseName === "ppm"
        ? "ppm_pilot"
        : baseName;
  const body =
    overrides.length > 0
      ? `PovertyMeasure.from_preset(\n    "${presetKey}",\n${overrides.join("\n")}\n)`
      : `PovertyMeasure.from_preset("${presetKey}")`;
  if (dataset === "microcosm") {
    return `# Prerequisite: build or download units_microcosm_${year}.json.gz into ~/.cache/povcalc/microcosm/
#   python scripts/build_microcosm_bundles.py
from povcalc import PovertyMeasure, evaluate_microcosm_measure

# Microcosm US (populace-us-2024-spm-20260915): policyengine-us calculated taxes & calibrated take-up
spec = ${body}
print(evaluate_microcosm_measure(${year}, spec))`;
  }
  const needsOverlay =
    spec.tax_model !== "census_tax_model" ||
    spec.transfer_source === "policyengine";
  const ovNote = needsOverlay
    ? `# Prerequisite: precompute ${spec.tax_model !== "census_tax_model" ? spec.tax_model : "policyengine"} overlay via scripts/build_${spec.tax_model === "taxsim" ? "taxsim" : "policyengine"}_overlays.py\n`
    : "";
  return `${ovNote}from povcalc import PovertyMeasure, evaluate_measure, load_asec_microdata, verify_microdata_identities

df = load_asec_microdata(${year}, download=True)
assert verify_microdata_identities(df).all_core_zero

spec = ${body}
print(evaluate_measure(df, spec))`;
}

export function generateStataSnippetFromSpec(
  spec,
  activePreset,
  year,
  dataset = "cps",
  stataMode = "native",
) {
  const py = generatePythonSnippetFromSpec(spec, activePreset, year, dataset);
  if (dataset === "microcosm" || stataMode === "bridge") {
    return `* Reproducible Stata 16+ Python bridge (${dataset === "microcosm" ? "Microcosm US" : "CPS ASEC"} ${year})
version 16.0
clear all
python:
${py}
end`;
  }
  const yy = String((year + 1) % 100).padStart(2, "0");
  const unsupported = [];
  if (spec.tax_model !== "census_tax_model")
    unsupported.push(`tax_model="${spec.tax_model}" (native Stata uses Census Tax Model)`);
  if (spec.transfer_source === "policyengine")
    unsupported.push('transfer_source="policyengine"');
  if (spec.include_health_insurance_benefit || spec.include_health_insurance_need)
    unsupported.push("HIPM/PPM ACA SLCSP & Medicare health-inclusive accounting");
  if (spec.include_homeowner_net_flow)
    unsupported.push("Pilot PPM implicit homeowner net flow");
  if (
    spec.threshold_structure === "component_basket" &&
    (spec.food_standard !== "ce_expenditures" ||
      spec.housing_standard !== "ce_expenditures" ||
      spec.harmonize_ce_methodology ||
      !isDefaultBlsCeBasket(spec))
  ) {
    unsupported.push("custom CE component basket / USDA TFP / HUD FMR");
  }
  const warnBlock =
    unsupported.length > 0
      ? `*\n* WARNING: Native Stata cannot replicate these options without external tables:\n${unsupported.map((u) => `*   - ${u}`).join("\n")}\n* Switch to "Stata 16+ bridge" or Python povcalc for exact replication.\n`
      : "";
  const useCohab = spec.pool_cohabiting_partners || requiresCohabitingUnit(spec);
  return `* Native Stata .do snippet for CPS ASEC RY${year} (survey year ${year + 1})
* Prerequisite: unzip asecpub${yy}csv.zip into your working directory.
* IPUMS-CPS crosswalk: MARSUPWT/100 -> ASECWT, SPM_ID -> SPMFAMUNIT, SPM_POVTHRESHOLD -> SPMTHRESH
${warnBlock}version 16.0
clear all
import delimited using "pppub${yy}.csv", case(upper) clear
capture confirm variable SPM_BBSUBVAL
if _rc gen double SPM_BBSUBVAL = 0
gen double pwgt = MARSUPWT / 100
${
  useCohab
    ? `* Cohabiting-unit (SPM) identity (0 diffs across 2019-2025)
bysort SPM_ID: egen double rec_totval = total(PTOTVAL)
gen double rec_res = rec_totval + SPM_SNAPSUB + SPM_CAPHOUSESUB + SPM_SCHLUNCH ///
    + SPM_ENGVAL + SPM_WICVAL + SPM_BBSUBVAL - SPM_FEDTAX - SPM_STTAX - SPM_FICA ///
    - SPM_CAPWKCCXPNS - SPM_MEDXPNS - SPM_CHILDSUPPD
assert rec_res == SPM_RESOURCES
gen byte poor = (rec_res < SPM_POVTHRESHOLD * ${Number(spec.threshold_multiplier) || 1})
summarize poor [aw=pwgt]`
    : `* Related-family (OPM) identity (run full povcalc.generate_stata_do for FTYPE 3->1 family merge)
gen byte poor = (PERLIS == 1) if POV_UNIV == 1
summarize poor [aw=pwgt] if POV_UNIV == 1`
}
* For the complete standalone .do file with every atomic toggle:
*   python -c 'from povcalc import PovertyMeasure, generate_stata_do; print(generate_stata_do(${activePreset ? `PovertyMeasure.from_preset("${activePreset === "fpl" ? "fpl_100pct" : activePreset === "ppm" ? "ppm_pilot" : activePreset}")` : "spec"}, ${year}, mode="native"))'`;
}
