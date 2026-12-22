// The summary records the commit IDs but omits these dates.
const COMMIT_DATES = {
  taxsim: {
    "550e194": "2026-12-06", // git log -1 550e194 in PolicyEngine/taxsim
    "1e9dc85": "2026-12-20", // git log -1 1e9dc850 in PolicyEngine/taxsim
  },
  policyengine_us: { a03e82e: "2026-09-07" }, // Upstream, not the local checkout
};

const missing = "not recorded";

export function dateLabel(iso, month = "long") {
  if (!iso) return "date not recorded";
  const date = new Date(`${iso}T00:00:00Z`);
  if (Number.isNaN(date.getTime())) return "date not recorded";
  const name = date.toLocaleString("en", { month, timeZone: "UTC" });
  return `${date.getUTCDate()} ${name} ${date.getUTCFullYear()}`;
}

export function summaryVersions(summary) {
  const v = summary.versions || {};
  const history = summary.historical_series;
  return {
    povcalc: v.povcalc || missing,
    policyengine_us: v.policyengine_us || v.policyengine_us_build?.version || missing,
    policyengine_us_build: v.policyengine_us_build,
    taxsim_repo: v.taxsim_repo || missing,
    taxsim_commit: v.taxsim_commit || missing,
    taxsim_compile_date: v.taxsim_compile_date || missing,
    taxsim_law_through: v.taxsim_law_through || missing,
    taxsim_trend_start: history?.measures.spm_taxsim ? history.reference_years[0] : null,
    microcosm_release: v.microcosm_release || summary.microcosm?.release || missing,
    microcosm_build: v.microcosm_build || summary.microcosm?.build || missing,
  };
}

function taxsimSource(versions) {
  const { taxsim_repo: repo, taxsim_commit: commit } = versions;
  if (!repo || repo === missing) return `repository not recorded, commit ${commit || missing}`;
  return `${repo} commit ${commit || missing}`;
}

export function taxsimMethod(versions) {
  const year = versions.taxsim_law_through;
  const law = year && year !== missing
    ? `federal and state law through ${year}`
    : "law year not recorded";
  return `NBER TAXSIM 35 (${taxsimSource(versions)}, ${law})`;
}

/** The TAXSIM years a reader can choose, and how far back the chart goes. */
export function taxsimCoverage(versions) {
  const start = versions.taxsim_trend_start;
  return "covers 2018–2025 on Census's tax units" +
    (start ? `, and the trend chart takes the SPM with TAXSIM taxes back to ${start}` : "");
}

export function modelOptions(versions = {}) {
  const build = versions.policyengine_us_build || {};
  const plus = build.version && build.extra_commits?.count > 0 ? "+" : "";
  const pe = `PolicyEngine US ${build.version || versions.policyengine_us || missing}${plus}`;
  const published = dateLabel(build.published_to_pypi_on, "short");
  const commit = versions.taxsim_commit || missing;
  const committed = dateLabel(COMMIT_DATES.taxsim[commit], "short");
  const takeUp = build.take_up === "reported" ? "reported take-up" : "full take-up";
  return {
    taxModels: [
      { value: "census_tax_model", label: "Census Tax Model" },
      { value: "taxsim", label: `NBER TAXSIM 35 (${commit}, ${committed})` },
      { value: "policyengine", label: `${pe} (${published}, 2021–2025)` },
    ],
    transferSources: [
      { value: "reported_receipt", label: "Reported receipt (CPS ASEC)" },
      { value: "reported_dollars_only", label: "Reported dollars only" },
      { value: "policyengine", label: `${pe} (${published}, 2024–2025, ${takeUp})` },
    ],
  };
}

// The help beside "Transfer source" in the wizard and All controls, for readers
// who don't know the survey. The paper names the survey's columns.
export function transferHelp(versions) {
  return {
    title: "Where benefit amounts come from",
    label: "Where benefit amounts come from",
    concept: "Sets the dollar value of benefits such as food aid and housing help.",
    method:
      "Every option starts from the Census Bureau's yearly income survey, CPS ASEC. " +
      "“Reported receipt” counts the cash benefits people report, plus Census's values for food, " +
      "housing, energy and internet help. " +
      "“Reported dollars only” counts just the dollars people report for cash benefits, SNAP " +
      "and energy help. " +
      `“PolicyEngine US”, a computer model of benefit rules (version ${versions.policyengine_us || missing}, ` +
      "2024–2025), starts from the benefits families report and checks who is eligible " +
      "(“reported take-up”). It calculates SNAP and WIC food aid, school lunch, and SSI and TANF " +
      "cash aid, as if people took part all year (the school year for lunch). Some cash aid and " +
      "all other benefits keep their survey values. The public file leaves out rent and savings, " +
      "so SNAP doesn't count rent, and everyone passes the limits on savings. Interest on " +
      "savings can still count as income.",
  };
}

function upstreamChanges(build) {
  const extra = build.extra_commits;
  const upstream = build.upstream_commit;
  const date = dateLabel(COMMIT_DATES.policyengine_us[upstream]);
  if (!extra?.count) {
    return upstream ? `, upstream commit ${upstream} (${date})` : "";
  }
  const topic = extra.short_label === "MD CCS"
    ? "Maryland child-care-subsidy"
    : extra.short_label || "upstream";
  const count = extra.count === 2 ? "two" : extra.count;
  const noun = extra.count === 1 ? "commit" : "commits";
  return ` plus ${count} ${topic} ${noun} through ${upstream || missing} (${date})`;
}

export function figuresAsOf(versions, dataVersion) {
  const asOf = dateLabel(dataVersion.asOf);
  const taxsimDate = COMMIT_DATES.taxsim[versions.taxsim_commit];
  const committed = taxsimDate ? `committed ${dateLabel(taxsimDate)}` : "date not recorded";
  const build = versions.policyengine_us_build || {};
  const published = build.published_to_pypi_on
    ? `on ${dateLabel(build.published_to_pypi_on)}`
    : "date not recorded";
  return `Figures as of ${asOf} (data version ${dataVersion.figures}). We used povcalc ${versions.povcalc}, ` +
    `NBER TAXSIM 35 version ${versions.taxsim_compile_date} (${taxsimSource(versions)}, ${committed}) ` +
    `and policyengine-us ${build.version || versions.policyengine_us} (PyPI release ${published})${upstreamChanges(build)}.`;
}
