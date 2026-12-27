// Read-side helpers shared by the UK panels: tolerant accessors for
// summary.json, reference.json and engine results, labels for bundle codes,
// and number formatting. Nothing here holds a policy or statistical value;
// every number shown comes from the data files or the engine.

/** The four HBAI person groups every result reports. */
export const UK_GROUPS = Object.freeze([
  { id: "all", label: "All people", key: "all_pct" },
  { id: "child", label: "Children", key: "child_pct" },
  { id: "working_age", label: "Working-age adults", key: "working_age_pct" },
  { id: "pensioner", label: "Pensioners", key: "pensioner_pct" },
]);

/** Breakdowns every result carries (section 2.2), with their code lists. */
export const UK_BREAKDOWNS = Object.freeze([
  { id: "group", label: "Person group" },
  { id: "country", label: "Nation", key: "by_country", codes: "country" },
  { id: "region", label: "Region", key: "by_region", codes: "region" },
  { id: "tenure", label: "Tenure", key: "by_tenure", codes: "tenure" },
  {
    id: "family",
    label: "Family type",
    key: "by_family_type",
    codes: "famtype",
  },
  { id: "work", label: "Work status", key: "by_work_status", codes: "work" },
]);

const CODE_LABELS = {
  NORTH_EAST: "North East",
  NORTH_WEST: "North West",
  YORKSHIRE: "Yorkshire and the Humber",
  EAST_MIDLANDS: "East Midlands",
  WEST_MIDLANDS: "West Midlands",
  EAST_OF_ENGLAND: "East of England",
  LONDON: "London",
  SOUTH_EAST: "South East",
  SOUTH_WEST: "South West",
  WALES: "Wales",
  SCOTLAND: "Scotland",
  NORTHERN_IRELAND: "Northern Ireland",
  ENGLAND: "England",
  RENT_FROM_COUNCIL: "Social rent (council)",
  RENT_FROM_HA: "Social rent (housing association)",
  RENT_PRIVATELY: "Private rent",
  OWNED_OUTRIGHT: "Owned outright",
  OWNED_WITH_MORTGAGE: "Owned with mortgage",
  SINGLE: "Single, no children",
  COUPLE_NO_CHILDREN: "Couple, no children",
  LONE_PARENT: "Lone parent",
  COUPLE_WITH_CHILDREN: "Couple with children",
  MULTI_UNIT: "Multi-benefit-unit household",
  ALL_ADULTS_WORKING: "All adults in work",
  SOME_WORKING: "Some adults in work",
  WORKLESS: "Workless",
  PENSIONER_HOUSEHOLD: "Pensioner household",
  SINGLE_WORKING_AGE: "Single adult, working-age",
  SINGLE_PENSIONER: "Single pensioner",
  COUPLE_WORKING_AGE: "Couple, working-age",
  COUPLE_PENSIONER: "Couple, pensioners",
  LONE_PARENT_1: "Lone parent, 1 child",
  LONE_PARENT_2: "Lone parent, 2 children",
  LONE_PARENT_3: "Lone parent, 3 children",
  LONE_PARENT_4: "Lone parent, 4 children",
  COUPLE_1: "Couple, 1 child",
  COUPLE_2: "Couple, 2 children",
  COUPLE_3: "Couple, 3 children",
  COUPLE_4: "Couple, 4 children",
  material_deprivation: "Material deprivation",
  persistent_low_income: "Persistent low income",
  fuel_poverty: "Fuel poverty",
  lilee: "LILEE fuel poverty (full measure)",
  lilee_low_income_leg: "LILEE low-income leg",
  affordability10: "Energy spending above 10% of income",
  energy_burden_10pct: "Energy spending above 10% of income",
  uk: "United Kingdom",
  england: "England",
  scotland: "Scotland",
  wales: "Wales",
  northern_ireland: "Northern Ireland",
};

/** A readable label for an enum code such as ``EAST_OF_ENGLAND``. */
// Acronyms that keep their capitals when a code is turned into words.
const ACRONYMS = /\b(lilee|hbai|smc|mis|jrf|bhc|ahc|epc|uk|frs|oecd|cpi|cpih|rpi|desnz)\b/g;

export function codeLabel(code) {
  if (code == null) return "";
  const key = String(code);
  if (CODE_LABELS[key]) return CODE_LABELS[key];
  const words = key
    .replace(/[_-]+/g, " ")
    .trim()
    .toLowerCase()
    .replace(ACRONYMS, (m) => m.toUpperCase());
  return words.charAt(0).toUpperCase() + words.slice(1);
}

export function isFiniteNumber(v) {
  return typeof v === "number" && Number.isFinite(v);
}

/** The first finite number among ``keys`` of ``obj``. */
export function pickNumber(obj, keys) {
  if (!obj || typeof obj !== "object") return null;
  for (const k of keys) {
    if (isFiniteNumber(obj[k])) return obj[k];
  }
  return null;
}

export function fmtPct(v, digits = 1) {
  return isFiniteNumber(v) ? `${v.toFixed(digits)}%` : "–";
}

export function fmtPp(v, digits = 1) {
  if (!isFiniteNumber(v)) return "–";
  const sign = v > 0 ? "+" : v < 0 ? "−" : "";
  return `${sign}${Math.abs(v).toFixed(digits)} pp`;
}

export function fmtPounds(v, digits = 2) {
  if (!isFiniteNumber(v)) return "–";
  return `£${v.toLocaleString("en-GB", {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  })}`;
}

/** Thousands of people as "4.3 million" or "870 thousand". */
export function fmtPeople(thousands) {
  if (!isFiniteNumber(thousands)) return "–";
  if (Math.abs(thousands) >= 1000) {
    return `${(thousands / 1000).toFixed(1)} million`;
  }
  return `${Math.round(thousands)} thousand`;
}

/** "FYE 2025 (2024-25)"-style label for a policyengine-uk period. */
export function fiscalYearLabel(year, ...sources) {
  for (const s of sources) {
    const label =
      s?.fiscal_year_labels?.[String(year)] ?? s?.fiscal_year_label ?? null;
    if (typeof label === "string" && label) return label;
  }
  const y = Number(year);
  if (!Number.isFinite(y)) return String(year);
  const next = String(y + 1);
  return `FYE ${next} (${y}-${next.slice(-2)})`;
}

/** Whether ``r`` is an evaluable result (not suppressed or pending). */
export function isUsableResult(r) {
  return Boolean(
    r && typeof r === "object" && !r.suppressed && isFiniteNumber(r.all_pct),
  );
}

/** A named preset's result for ``year`` from summary.json, or null. */
export function summaryResult(summary, year, preset) {
  if (!summary || !preset) return null;
  const y = String(year);
  const r =
    summary.presets?.[y]?.[preset] ?? summary.presets?.[preset]?.[y] ?? null;
  return isUsableResult(r) ? r : null;
}

/** The years summary.json covers, else ``fallback``. */
export function summaryYears(summary, fallback = []) {
  const list = Array.isArray(summary?.years)
    ? summary.years
    : summary?.presets
      ? Object.keys(summary.presets).filter((k) => /^\d+$/.test(k))
      : [];
  const years = list.map(Number).filter(Number.isFinite);
  const out = years.length ? years : [...fallback];
  return [...new Set(out)].sort((a, b) => a - b);
}

/**
 * The real bundles reference.json lists for download: { kind, years }.
 * Accepts a list of years, a list of {kind, year} records or a map
 * {kind: [years]}; an empty or missing list means synthetic mode.
 */
export function publishedBundles(refData) {
  const raw = refData?.published_bundles;
  const years = new Set();
  let kind = "microcosm_uk";
  const add = (y) => {
    const n = Number(y);
    if (Number.isFinite(n)) years.add(n);
  };
  if (Array.isArray(raw)) {
    for (const item of raw) {
      if (item && typeof item === "object") {
        if (item.kind) kind = item.kind;
        add(item.year);
      } else {
        add(item);
      }
    }
  } else if (raw && typeof raw === "object") {
    for (const [k, v] of Object.entries(raw)) {
      if (Array.isArray(v) && v.length) {
        kind = k;
        v.forEach(add);
      }
    }
  }
  return { kind, years: [...years].sort((a, b) => a - b) };
}

/** Normalises a ``by_*`` breakdown to rows {key, label, pct, ...}. */
export function breakdownRows(byValue, codes = null) {
  if (!byValue || typeof byValue !== "object") return [];
  const entries = Array.isArray(byValue)
    ? byValue.map((item, i) => [
        item?.key ?? item?.code ?? (codes ? codes[i] : i),
        item,
      ])
    : Object.entries(byValue);
  return entries
    .map(([rawKey, v]) => {
      const key =
        codes && /^\d+$/.test(String(rawKey)) && codes[Number(rawKey)]
          ? codes[Number(rawKey)]
          : String(rawKey);
      const obj = v && typeof v === "object" ? v : { pct: v };
      return {
        key,
        label: obj.label || codeLabel(key),
        pct: pickNumber(obj, ["pct", "all_pct", "rate", "value"]),
        child_pct: pickNumber(obj, ["child_pct"]),
        poor_thousands: pickNumber(obj, ["poor_thousands"]),
        universe_thousands: pickNumber(obj, ["universe_thousands"]),
        // Cells withheld under disclosure control are blanked by the build
        // and carry tier "withheld"; thin cells carry "approximate".
        suppressed: Boolean(obj.suppressed) || obj.tier === "withheld",
        approximate: obj.tier === "approximate",
        note: obj.note || obj.reason || null,
      };
    })
    .filter((row) => row.suppressed || row.pct !== null);
}

const isPlainObject = (x) =>
  Boolean(x && typeof x === "object" && !Array.isArray(x));

function hasSource(x) {
  return (
    isPlainObject(x) &&
    ("source_url" in x || "source_title" in x ||
      (typeof x.source === "string" && x.source.length > 0))
  );
}

function hasSourcedChild(x) {
  return Object.values(x).some(
    (v) =>
      (isPlainObject(v) && (hasSource(v) || hasSourcedChild(v))) ||
      (Array.isArray(v) && v.some((item) => hasSource(item))),
  );
}

/**
 * Whether ``x`` is a sourced reference record: it names a source and holds
 * no sourced records of its own (those are listed instead).
 */
export function isSourcedRecord(x) {
  return hasSource(x) && !hasSourcedChild(x);
}

/**
 * Every sourced record under ``obj``, depth first: [{path, record}].
 * Lets the reference panels show whatever piece 2 recorded, each with its
 * source, without hard-coding the file layout.
 */
export function collectRecords(obj, path = [], out = [], depth = 0) {
  if (!obj || typeof obj !== "object" || depth > 8) return out;
  if (isSourcedRecord(obj)) {
    out.push({ path, record: obj });
    return out;
  }
  if (Array.isArray(obj)) {
    obj.forEach((v, i) =>
      collectRecords(v, [...path, String(i)], out, depth + 1),
    );
    return out;
  }
  for (const [k, v] of Object.entries(obj)) {
    collectRecords(v, [...path, k], out, depth + 1);
  }
  return out;
}

/**
 * Keeps the latest year of each series among ``records`` (same measure,
 * preset, group, geography and unit), so a reference table shows the
 * current published value rather than every year.
 */
export function latestRecords(records) {
  const best = new Map();
  const order = [];
  for (const item of records) {
    const r = item.record;
    const year = Number(r.year ?? r.reference_year);
    if (!Number.isFinite(year)) {
      order.push(item);
      continue;
    }
    const key = [
      r.measure, r.preset, r.group, r.geography, r.unit, r.housing_costs,
      r.question_suite, item.path.slice(0, -1).join("."),
    ].join("|");
    const prev = best.get(key);
    if (!prev) {
      best.set(key, { item, year, count: 1 });
      order.push(key);
    } else {
      prev.count += 1;
      if (year > prev.year) {
        prev.item = item;
        prev.year = year;
      }
    }
  }
  return order.map((k) => {
    if (typeof k !== "string") return { ...k, count: 1 };
    const { item, count } = best.get(k);
    return { ...item, count };
  });
}

/** A record's source as {title, url} (url only when it is http(s)). */
export function recordSource(record) {
  if (!record || typeof record !== "object") return null;
  const src = record.source;
  const title =
    record.source_title ||
    (typeof src === "string" ? src : src?.title) ||
    null;
  const rawUrl =
    record.source_url || (typeof src === "object" ? src?.url : null) || null;
  const url =
    typeof rawUrl === "string" && /^https?:\/\//.test(rawUrl) ? rawUrl : null;
  if (!title && !url) return null;
  return { title: title || url, url };
}

/** Whether a record is marked pending or unsourced by its writer. */
export function isPendingRecord(record) {
  if (!record || typeof record !== "object") return false;
  const status = String(record.status || "").toLowerCase();
  return (
    status.startsWith("pending") ||
    status === "unsourced" ||
    record.pending === true
  );
}

/** A readable label for a record found at ``path``. */
export function recordLabel(record, path) {
  if (record?.label) return record.label;
  const idHead = typeof record?.id === "string" ? record.id.split(".")[0] : null;
  // A differently defined official figure is named by what it measures,
  // not by the PolicyEngine preset it is compared with.
  const named = record?.differently_defined && idHead ? idHead : null;
  const parts = [named || record?.measure || record?.preset || idHead, record?.group]
    .filter(Boolean)
    .map(codeLabel);
  if (record?.geography && !["UK", "uk"].includes(record.geography)) {
    parts.push(codeLabel(record.geography));
  }
  // A series published as both a rate and a count: say which this row is.
  const unit = String(record?.unit || "");
  // Material deprivation was asked on more than one question suite.
  if (parts.length && record?.question_suite) {
    parts.push(String(record.question_suite).replace(/ suite of questions$/, " questions"));
  }
  if (parts.length && /households/.test(unit) && /million/.test(unit)) parts.push("number of households");
  else if (parts.length && /million|count|number/.test(unit)) parts.push("number of people");
  else if (parts.length && /percent|share/.test(unit) && record?.measure) parts.push("rate");
  if (parts.length) return parts.join(" · ");
  return path
    .filter((p) => !/^\d+$/.test(p) && p !== "records")
    .map(codeLabel)
    .join(" · ");
}

// Fields of a record that describe it rather than hold a value.
const META_FIELDS = new Set([
  "id", "year", "reference_year", "period", "unit", "group", "preset",
  "measure", "geography", "housing_costs", "anchor", "section", "sha256",
  "pinned_file", "retrieved_on", "table", "sheet", "row", "column",
  "location", "source", "source_title", "source_url", "status", "note",
  "evidence", "label", "year_basis", "question_suite", "reference_only",
  "differently_defined", "base_year", "target_year",
]);

function unitValueText(v, unit) {
  if (/percentage_points|\bpp\b/.test(unit)) return `${v.toFixed(1)} pp`;
  if (/percent|pct|%/.test(unit)) return fmtPct(v);
  if (/share|fraction|ratio/.test(unit)) return fmtPct(v * 100);
  if (/gbp|£|pound/i.test(unit)) {
    return `${fmtPounds(v)}${/week/.test(unit) ? " per week" : ""}`;
  }
  if (/million/.test(unit)) return `${v.toLocaleString("en-GB")} million`;
  return `${v.toLocaleString("en-GB")}${unit ? ` ${unit.replace(/_/g, " ")}` : ""}`;
}

/** A record's value as display text, with its unit. */
export function recordValueText(record) {
  if (!record || typeof record !== "object") return "–";
  if (isPendingRecord(record)) return "Pending source";
  const v = record.value;
  const unit = String(record.unit || "");
  if (isFiniteNumber(v)) return unitValueText(v, unit);
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (typeof v === "string") return codeLabel(v);
  // No single value: list the record's own numbers, shares as percent.
  const parts = [];
  for (const [k, x] of Object.entries(record)) {
    if (META_FIELDS.has(k)) continue;
    if (isFiniteNumber(x)) {
      parts.push(
        `${codeLabel(k)} ${/share|relative|absolute|combined|persistent/.test(k) && x <= 1 ? fmtPct(x * 100) : x.toLocaleString("en-GB")}`,
      );
    } else if (x === null && /share/.test(k)) {
      parts.push(`${codeLabel(k)} not set`);
    }
  }
  return parts.length ? parts.join(" · ") : "–";
}

function matchesYear(record, year, fyLabel) {
  const ry = record.year ?? record.reference_year ?? record.period_year;
  if (ry != null && String(ry) === String(year)) return true;
  const period = String(record.period || "");
  return Boolean(fyLabel && period && fyLabel.startsWith(period));
}

const GROUP_ALIASES = {
  all: ["all", "all_people", "individuals", "people", "total"],
  child: ["child", "children"],
  working_age: ["working_age", "working_age_adults", "working-age"],
  pensioner: ["pensioner", "pensioners"],
};

const isRate = (record) =>
  !record.unit || /percent|pct/.test(String(record.unit));
const isNational = (record) =>
  record.geography == null ||
  typeof record.geography === "object" ||
  ["UK", "uk", "GB"].includes(record.geography);

function matchesPresetGroup(record, path, preset, aliases) {
  const name = record.preset ?? record.measure ?? null;
  if (name !== preset && !path.includes(preset)) return false;
  const g = String(record.group ?? record.person_type ?? "all");
  return aliases.includes(g);
}

/**
 * The published comparator for a preset, year and group: a percent
 * benchmark record whose ``preset`` (or ``measure``) names the preset, for
 * the UK as a whole. Returns the record (value, source) or null.
 */
export function publishedComparator(refData, preset, year, group, fyLabel) {
  if (!refData || !preset) return null;
  // A statutory measure the model computes only part of compares with the
  // published series of its comparable part, or with nothing.
  const cmp = refData.preset_published_comparison?.[preset];
  if (cmp) {
    if (!cmp.low_income_series) return null;
    const rec = publishedComparator(
      refData, cmp.low_income_series, year, group, fyLabel,
    );
    return rec ? { ...rec, note: cmp.comparable_note || rec.note } : null;
  }
  const aliases = GROUP_ALIASES[group] || [group];
  const found = collectRecords(refData.benchmarks).find(
    ({ path, record }) =>
      isFiniteNumber(record.value) &&
      isRate(record) &&
      isNational(record) &&
      matchesPresetGroup(record, path, preset, aliases) &&
      matchesYear(record, year, fyLabel),
  );
  return found ? found.record : null;
}

/**
 * A published annual series for a preset and group, as {year: value} with
 * its source, for drawing behind the model points. Uses benchmark records
 * with a ``series`` or ``values`` map, else gathers single-year records of
 * the same preset and group (percent, UK-wide).
 */
export function publishedSeries(refData, preset, group) {
  if (!refData || !preset) return null;
  const cmp = refData.preset_published_comparison?.[preset];
  if (cmp) {
    return cmp.low_income_series
      ? publishedSeries(refData, cmp.low_income_series, group)
      : null;
  }
  const aliases = GROUP_ALIASES[group] || [group];
  const records = collectRecords(refData.benchmarks).filter(
    ({ path, record }) =>
      isRate(record) &&
      isNational(record) &&
      matchesPresetGroup(record, path, preset, aliases),
  );
  const values = {};
  let source = null;
  for (const { record } of records) {
    const map = record.series || record.values;
    if (map && typeof map === "object") {
      for (const [y, v] of Object.entries(map)) {
        const val = isFiniteNumber(v) ? v : pickNumber(v, ["value"]);
        if (val !== null && /^\d+$/.test(y)) values[Number(y)] = val;
      }
    } else if (isFiniteNumber(record.value)) {
      const y = Number(record.year ?? record.reference_year);
      if (Number.isFinite(y) && !(y in values)) values[y] = record.value;
    }
    source ??= recordSource(record);
  }
  return Object.keys(values).length ? { values, source } : null;
}

/**
 * The published statistic filed under a preset that is not comparable with
 * what the model computes (the combined low income and material
 * deprivation rate), with the label to show instead of a gap:
 * {record, label} or null.
 */
export function publishedContext(refData, preset, year, group, fyLabel) {
  const cmp = refData?.preset_published_comparison?.[preset];
  if (!cmp) return null;
  const aliases = GROUP_ALIASES[group] || [group];
  const found = collectRecords(refData.benchmarks).find(
    ({ path, record }) =>
      isFiniteNumber(record.value) &&
      isRate(record) &&
      isNational(record) &&
      matchesPresetGroup(record, path, preset, aliases) &&
      matchesYear(record, year, fyLabel),
  );
  return found ? { record: found.record, label: cmp.context_label } : null;
}

/** Preset families for the pickers, by key pattern. */
export const PRESET_FAMILIES = Object.freeze([
  { id: "relative", label: "HBAI relative low income", test: /^hbai_relative_/ },
  {
    id: "absolute",
    label: "HBAI absolute low income",
    test: /^hbai_absolute_/,
  },
  {
    id: "statutory",
    label: "Statutory child poverty measures",
    test: /^(cpa\d+|scotland\d+)_/,
  },
  {
    id: "alternative",
    label: "Alternative measures (approximations)",
    test: /^(smc_|mis_|destitution|energy_burden|lilee)/,
  },
  { id: "counterfactual", label: "Counterfactuals", test: /^pre_tax/ },
]);

export function presetFamily(key) {
  return PRESET_FAMILIES.find((f) => f.test.test(key))?.id ?? "other";
}

/** The companion of a preset with the other housing-cost basis, or null. */
export function housingCompanion(key, presets, toAhc) {
  if (!key || !presets) return null;
  const from = toAhc ? "_bhc" : "_ahc";
  const to = toAhc ? "_ahc" : "_bhc";
  if (!key.includes(from)) return key.includes(to) ? key : null;
  const candidate = key.replace(from, to);
  return Object.prototype.hasOwnProperty.call(presets, candidate)
    ? candidate
    : null;
}

/** Display label for a preset. */
export function presetLabel(presets, key) {
  if (!key) return "Custom measure";
  const label = presets?.[key]?.label;
  return typeof label === "string" && label ? label : codeLabel(key);
}

/** Whether a spec produces an approximation (section 2.1 rules). */
export function isApproximationSpec(spec) {
  if (!spec) return false;
  return Boolean(
    spec.equivalence_scale === "smc" ||
      spec.add_liquid_assets ||
      spec.housing_costs === "hbai_plus_mortgage_capital" ||
      spec.threshold_structure === "budget_standard" ||
      spec.threshold_structure === "expenditure_share" ||
      spec.deduct_energy_costs,
  );
}

/** "BHC", "AHC" or "SMC-style" for a spec's housing-cost basis. */
export function housingBasisLabel(spec) {
  switch (spec?.housing_costs) {
    case "hbai":
      return "AHC";
    case "hbai_plus_mortgage_capital":
      return "AHC incl. mortgage capital";
    default:
      return "BHC";
  }
}

/** One-line description of a spec's threshold. */
export function thresholdText(spec) {
  if (!spec) return "";
  // The level the line sits at, so a multiplied line is not called 60%.
  const times = spec.threshold_multiplier ?? 1;
  if (spec.threshold_structure === "budget_standard") {
    const name =
      spec.budget_standard === "destitution"
        ? "destitution income threshold"
        : "Minimum Income Standard";
    const share = isFiniteNumber(spec.budget_share)
      ? `${Math.round(spec.budget_share * times * 100)}% of the `
      : "";
    return `Below ${share}${name}`;
  }
  if (spec.threshold_structure === "expenditure_share") {
    const share = isFiniteNumber(spec.expenditure_share_limit)
      ? `${Math.round(spec.expenditure_share_limit * times * 1000) / 10}%`
      : "a share";
    return `Energy spending above ${share} of income`;
  }
  const share = isFiniteNumber(spec.median_share)
    ? `${Math.round(spec.median_share * times * 1000) / 10}%`
    : "a share";
  const anchor = {
    contemporary: "of the contemporary median",
    fye2025: "of the FYE 2025 median, held fixed in real terms",
    fye2011: "of the FYE 2011 median, held fixed in real terms",
    bundle_year: `of the model median in ${spec.anchor_year ?? "an anchor year"}, held fixed in real terms`,
  }[spec.anchor || "contemporary"];
  return `Below ${share} ${anchor || "of the median"}`;
}
