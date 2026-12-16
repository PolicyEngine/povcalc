// The Overview tab's data: headline rates for the four HBAI measures by
// person group, the nation and region breakdown, and the alternative
// measures, each read from summary.json (no microdata needed) with the
// published comparator and its source from reference.json. Withheld and
// approximate cells keep their tier so they are never shown as numbers
// they are not. No policy or statistical value is held here.

import {
  UK_GROUPS,
  collectRecords,
  isFiniteNumber,
  publishedComparator,
  recordSource,
} from "./ukData.js";

/** The four HBAI headline measures, in reading order. */
export const OVERVIEW_HEADLINES = Object.freeze([
  {
    preset: "hbai_relative_bhc",
    kind: "Relative low income",
    basis: "Before housing costs",
    short: "Relative BHC",
  },
  {
    preset: "hbai_relative_ahc",
    kind: "Relative low income",
    basis: "After housing costs",
    short: "Relative AHC",
  },
  {
    preset: "hbai_absolute_bhc",
    kind: "Absolute low income",
    basis: "Before housing costs",
    short: "Absolute BHC",
  },
  {
    preset: "hbai_absolute_ahc",
    kind: "Absolute low income",
    basis: "After housing costs",
    short: "Absolute AHC",
  },
]);

/** Alternative measures shown as labelled approximations. */
export const OVERVIEW_ALTERNATIVES = Object.freeze([
  "smc_style",
  "mis_below",
  "mis_below_75",
  "destitution_income",
  "energy_burden_10pct",
  "lilee_low_income_leg",
]);

const NATION_ORDER = ["ENGLAND", "SCOTLAND", "WALES", "NORTHERN_IRELAND"];

function presetResult(summary, year, preset) {
  const r = summary?.presets?.[String(year)]?.[preset];
  return r && typeof r === "object" && !r.error ? r : null;
}

/** A model cell: {value, tier} with tier reported, approximate or withheld. */
export function modelCell(value, tier) {
  const t = tier || "reported";
  if (t === "withheld") return { value: null, tier: t };
  return { value: isFiniteNumber(value) ? value : null, tier: t };
}

const PEOPLE_KEYS = { all: "poor_thousands", child: "child_poor_thousands" };

/**
 * Headline cards: one per HBAI measure the summary holds, each with the
 * rate, the people below the line and the published rate for every person
 * group, plus the line and median.
 */
export function headlineCards(summary, refData, year, fyLabel) {
  const cards = [];
  for (const m of OVERVIEW_HEADLINES) {
    const r = presetResult(summary, year, m.preset);
    if (!r) continue;
    const tier = r.disclosure?.headline?.tier;
    const groups = UK_GROUPS.map((g) => {
      const pub = publishedComparator(refData, m.preset, year, g.id, fyLabel);
      const cell = modelCell(r[g.key], tier);
      return {
        id: g.id,
        label: g.label,
        ...cell,
        people:
          cell.tier !== "withheld" && PEOPLE_KEYS[g.id]
            ? (r[PEOPLE_KEYS[g.id]] ?? null)
            : null,
        published: pub && isFiniteNumber(pub.value) ? pub.value : null,
        publishedSource: pub ? recordSource(pub) : null,
        gap:
          pub && isFiniteNumber(pub.value) && isFiniteNumber(cell.value)
            ? cell.value - pub.value
            : null,
      };
    });
    cards.push({
      ...m,
      lineWeek: r.line_week ?? null,
      medianWeek: r.median_week ?? null,
      universeThousands: r.universe_thousands ?? null,
      groups,
    });
  }
  return cards;
}

function regionalPublished(refData, preset, code, year) {
  for (const { record } of collectRecords(refData?.benchmarks)) {
    if ((record.preset ?? record.measure) !== preset) continue;
    if (record.breakdown !== "region" || record.code !== code) continue;
    if (String(record.year) !== String(year)) continue;
    if (!isFiniteNumber(record.value)) continue;
    return record;
  }
  return null;
}

/**
 * Nation or region rows: the model rate under each headline measure with
 * its disclosure tier, and the published three-year average for the
 * relative measures where one is pinned.
 */
export function geographyRows(summary, refData, year, kind = "country") {
  const tableKey = kind === "region" ? "by_region" : "by_country";
  const results = Object.fromEntries(
    OVERVIEW_HEADLINES.map((m) => [m.preset, presetResult(summary, year, m.preset)]),
  );
  const codes = new Set();
  for (const r of Object.values(results)) {
    for (const code of Object.keys(r?.[tableKey] || {})) codes.add(code);
  }
  const ordered =
    kind === "region"
      ? [...codes]
      : [...NATION_ORDER.filter((c) => codes.has(c)), ...[...codes].filter((c) => !NATION_ORDER.includes(c))];
  return ordered.map((code) => {
    const cells = {};
    const published = {};
    for (const m of OVERVIEW_HEADLINES) {
      const entry = results[m.preset]?.[tableKey]?.[code];
      cells[m.preset] = entry
        ? modelCell(entry.pct, entry.tier)
        : { value: null, tier: "missing" };
      const rec = regionalPublished(refData, m.preset, code, year);
      if (rec) {
        published[m.preset] = {
          value: rec.value,
          threeYear: Boolean(rec.three_year_average),
          source: recordSource(rec),
        };
      }
    }
    return { code, cells, published };
  });
}

function latestRecord(records, preset) {
  let best = null;
  for (const r of records || []) {
    if ((r.preset ?? r.measure) !== preset) continue;
    if (!isFiniteNumber(r.value)) continue;
    if (r.geography && !["UK", "uk"].includes(r.geography)) continue;
    if (r.group && r.group !== "all") continue;
    if (!best || Number(r.year) > Number(best.year)) best = r;
  }
  return best;
}

function firstSourced(table) {
  for (const byType of Object.values(table || {})) {
    for (const entry of Object.values(byType || {})) {
      const src = recordSource(entry);
      if (src) return src;
    }
  }
  return null;
}

function methodSource(refData, key) {
  return recordSource(refData?.methods?.[key]);
}

/** Where each alternative measure's definition comes from. */
function definitionSource(refData, preset) {
  switch (preset) {
    case "smc_style":
      return methodSource(refData, "smc_median_share");
    case "mis_below":
    case "mis_below_75":
      return firstSourced(refData?.budgets?.mis || refData?.mis?.budgets);
    case "destitution_income":
      return firstSourced(
        refData?.budgets?.destitution || refData?.destitution?.thresholds,
      );
    case "energy_burden_10pct":
    case "lilee_low_income_leg":
      return methodSource(refData, "energy_burden_share");
    default:
      return null;
  }
}

/** Published comparators for the alternative measures (differently defined). */
function alternativePublished(refData, preset) {
  const pools = [refData?.smc?.records, refData?.fuel_poverty?.records];
  for (const pool of pools) {
    const rec = latestRecord(pool, preset);
    if (rec) return rec;
  }
  // Fuel poverty is published by nation: England's LILEE rate.
  const eng = (refData?.fuel_poverty?.records || []).find(
    (r) => (r.preset ?? r.measure) === preset && isFiniteNumber(r.value),
  );
  return eng || null;
}

/**
 * Alternative measures: model rates with the approximation notices the
 * engine attached, the published figure (labelled differently defined)
 * and the source of the definition.
 */
export function alternativeRows(summary, refData, year, presets) {
  const rows = [];
  for (const preset of OVERVIEW_ALTERNATIVES) {
    if (presets && !presets[preset]) continue;
    const r = presetResult(summary, year, preset);
    const tier = r?.disclosure?.headline?.tier;
    const pub = alternativePublished(refData, preset);
    rows.push({
      preset,
      all: modelCell(r?.all_pct, tier),
      child: modelCell(r?.child_pct, tier),
      coveredShare: isFiniteNumber(r?.covered_share) ? r.covered_share : null,
      notices: Array.isArray(r?.notices)
        ? r.notices.filter((n) => !/^Synthetic demonstration/.test(n))
        : [],
      published: pub
        ? {
            value: pub.value,
            unit: pub.unit || "percent",
            period: pub.period || null,
            year: pub.year ?? null,
            geography: pub.geography || null,
            source: recordSource(pub),
          }
        : null,
      definitionSource: definitionSource(refData, preset),
    });
  }
  return rows;
}
