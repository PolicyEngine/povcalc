export function headlineResult(result) {
  if (
    !result ||
    result.household_unit_available === false ||
    !result.tax_model_available ||
    !result.transfer_source_available
  ) return null;
  return result;
}

export function unavailableModelNotice(result, spec, year) {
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
