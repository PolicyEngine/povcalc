// Labels for the PolicyEngine US overlays, read from summary.json's
// versions.policyengine_overlays (scripts/build_all_artifacts.py writes it
// from the published overlay manifest, or from the legacy record before the
// first publish). The site states the take-up mode, school meal scope,
// income splits and SNAP shelter rule of the overlays its numbers come from,
// so no component may type them.

const TAKEUP_SHORT = {
  reported: "reported receipt",
  full: "full take-up",
};

// A summary.json written before build_all_artifacts recorded
// policyengine_overlays came from the legacy flat overlays: full take-up,
// school breakfast and lunch, and fixed income splits.
const BEFORE_THE_RECORD = {
  status: "legacy",
  recognized: true,
  transfer_mode: "full",
  transfer_takeup: "full take-up",
  school_meals_scope: "school breakfast and lunch",
};

const LEGACY_SPLITS =
  "splits CPS interest 90/10 taxable/tax-exempt, dividends 75/25 qualified/non-qualified and pensions 85/15 taxable/tax-exempt";
const SOI_SPLITS =
  "splits CPS interest, dividends, capital gains and pensions by IRS SOI shares from PolicyEngine US's raw calibration files (the pension split is an imputation) and maps retirement account distributions by their CPS account codes";

const PROGRAMS = "SNAP, SSI, TANF, WIC and school meals";

// The SNAP shelter deduction the transfer overlays give. No overlay maps rent
// or utility costs, so the deduction is at most the standard utility
// allowance, which PolicyEngine US gives only in states that always grant
// it. P.L. 119-21 section 10103 took effect July 4, 2025. The pinned build
// (policyengine-us 2.184.2) evaluates policy at the start of each month, so
// it limits that allowance to units with an elderly or disabled member from
// August 2025 (see the snap_shelter_utilities_only disclosure in
// povcalc/pe_diagnostics.py). The legacy build (1.822.5 + cae6fc2) predates
// that rule.
const LEGACY_SHELTER =
  "the SNAP shelter deduction counts only the standard utility allowance, which PolicyEngine US gives only in states that always grant it";
const PUBLISHED_SHELTER =
  "the SNAP shelter deduction counts only the standard utility allowance, which PolicyEngine US gives only in states that always grant it and, from August 2025, only to units with an elderly or disabled member (the law took effect July 4, 2025)";
const UNKNOWN_SHELTER =
  "the SNAP shelter deduction counts at most the standard utility allowance (these overlays do not record where PolicyEngine US grants it)";

export function peOverlayInfo(versions) {
  const raw = versions?.policyengine_overlays;
  const unpublished = raw?.status === "unpublished";
  const rec = !raw ? BEFORE_THE_RECORD : unpublished ? raw.overlays_read || {} : raw;
  const mode = Object.hasOwn(TAKEUP_SHORT, rec.transfer_mode) ? rec.transfer_mode : null;
  const legacy = rec.status === "legacy" && rec.recognized !== false;
  return {
    status: rec.status || "none",
    unpublished,
    mode,
    takeupShort: mode ? TAKEUP_SHORT[mode] : "take-up not recorded",
    takeup: rec.transfer_takeup || "take-up not recorded",
    schoolMeals: rec.school_meals_scope || "school meal scope not recorded",
    splits: rec.status === "published" ? SOI_SPLITS : legacy ? LEGACY_SPLITS : "income splits not recorded",
    // Published sets keep CPS other assistance (PAW_TYP 2) in resources;
    // the legacy overlays replaced all of it.
    keepsOtherAssistance: rec.status === "published",
    // The shelter rule follows the transfer overlays' build, known only
    // when their take-up mode is recorded.
    shelter: !mode ? UNKNOWN_SHELTER : rec.status === "published" ? PUBLISHED_SHELTER : rec.status === "legacy" ? LEGACY_SHELTER : UNKNOWN_SHELTER,
  };
}

const suffix = (info) => (info.unpublished ? ", unpublished" : "");

// Transfer source option in the full controls.
export function peTransferOptionLabel(info) {
  return `PolicyEngine US (2024–2025, ${info.takeupShort}${suffix(info)})`;
}

// Transfer source chip in the wizard.
export function peTransferChipLabel(info) {
  return `PolicyEngine US (${info.takeupShort}${suffix(info)})`;
}

// Transfer source row in the wizard summary.
export function peTransferSummaryLabel(info, peVer) {
  return `policyengine-us v${peVer} (modeled, ${info.takeupShort}${suffix(info)})`;
}

// "...or PolicyEngine US modeled benefits (<take-up>)."
export function peTransferConcept(info) {
  return `PolicyEngine US modeled benefits (${info.takeupShort})`;
}

function takeupClause(info) {
  if (info.mode === "full") {
    return `gives full take-up to ${PROGRAMS} among units PolicyEngine US models as eligible`;
  }
  if (info.mode === "reported") {
    return `computes ${PROGRAMS} for units that report receiving each program in CPS ASEC and that PolicyEngine US models as eligible`;
  }
  return `computes ${PROGRAMS} (take-up mode not recorded)`;
}

// The tooltip sentence on the PolicyEngine US transfer source.
export function peTransferMethod(info, peVer) {
  const parts = [`PolicyEngine US (v${peVer}, 2024–2025) ${takeupClause(info)}`, `school meals: ${info.schoolMeals}`];
  if (info.keepsOtherAssistance) {
    parts.push("CPS other public assistance (PAW_TYP 2) stays in resources");
  }
  if (info.unpublished) {
    parts.push("these overlays are unpublished");
  }
  return parts.join("; ");
}

// The parenthetical in the note under the transfer source.
export function peTransferNoteDetail(info) {
  const takeup =
    info.mode === "full"
      ? "full take-up among units PolicyEngine US models as eligible"
      : info.mode === "reported"
        ? "take-up follows CPS ASEC reported receipt among units PolicyEngine US models as eligible"
        : "take-up mode not recorded";
  return `2024–2025, ${takeup}; school meals: ${info.schoolMeals}${suffix(info)}`;
}

// How the PolicyEngine US tax overlay splits CPS income.
export function peTaxSplits(info) {
  return info.splits;
}

// "...overlays pass $0 rent and $0 assets, so <this clause>, and..."
export function peSnapShelter(info) {
  return info.shelter;
}
