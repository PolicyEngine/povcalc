export function headlineResult(result) {
  if (
    !result ||
    result.anchor_year_available === false ||
    result.ce_choices_available === false ||
    result.household_unit_available === false ||
    !result.tax_model_available ||
    !result.transfer_source_available
  ) return null;
  return result;
}

// Say why an evaluation has no headline: a base year without threshold
// tables, CE choices without ratios for the year, or a tax or transfer
// model without results for the year.
export function unavailableModelNotice(result, spec, year) {
  if (result?.anchor_year_available === false) {
    return result.anchor_year_notice;
  }
  if (result?.ce_choices_available === false) {
    return result.ce_choices_notice;
  }
  const models = [];
  if (result?.tax_model_available === false) {
    models.push(spec.tax_model === "taxsim"
      ? "NBER TAXSIM 35"
      : "PolicyEngine US tax");
  }
  if (result?.transfer_source_available === false) {
    models.push("PolicyEngine US transfer");
  }
  return models.length
    ? `${models.join(" and ")} results are not available for ${year}.`
    : null;
}
