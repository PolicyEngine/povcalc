// The trend chart's 2009-2017 rates and the years where a line breaks. Every
// rate, break and note comes from summary.json's historical_series key, which
// scripts/build_all_artifacts.py writes. This file holds no break year: a new
// line_break entry in the data moves the chart, the table and the CSV.
import {
  usesAnyInkind,
  usesAnyTax,
  usesHarmonizedCe,
} from "../engine/povEngine.js";

/** "2009–2025" for a list of years, "2025" for a single one. */
export function yearSpan(years) {
  const first = Math.min(...years);
  const last = Math.max(...years);
  return first === last ? String(first) : `${first}–${last}`;
}

// The price index does nothing without a base year, so two specs that differ
// only there give the same measure.
function sameMeasure(a, b) {
  const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
  if (!a.anchor_year && !b.anchor_year) keys.delete("inflation_index");
  return [...keys].every((k) => (a[k] ?? null) === (b[k] ?? null));
}

/**
 * The historical measure ``spec`` continues, or null when the years before
 * 2018 have no rate for it. ``presetSpecs`` lists each preset's summary
 * location and spec: [[section, key], spec]. Matching on the spec, not the
 * preset's name, also catches a reader who reaches the same measure through
 * the controls.
 */
export function historicalMeasure(history, spec, presetSpecs) {
  if (!history) return null;
  for (const [key, { continues }] of Object.entries(history.measures)) {
    if (!continues) continue;
    const preset = presetSpecs.find(
      ([[section, name]]) => section === continues[0] && name === continues[1],
    );
    if (preset && sameMeasure(spec, preset[1])) return key;
  }
  return null;
}

// Census's SPM local price adjustment changes with its method, so official
// or guideline thresholds that use it are not the official or guideline
// thresholds the rule names.
function cashAgainstOfficialOrGuideline(spec) {
  return (
    ["orshansky_food_multiplier", "administrative_guideline"].includes(
      spec.threshold_structure,
    ) &&
    spec.geographic_adjustment !== "acs_rent_index" &&
    !usesAnyInkind(spec) &&
    !usesAnyTax(spec) &&
    !spec.deduct_medical_oop &&
    !spec.deduct_work_and_childcare &&
    !spec.deduct_child_support_paid &&
    !spec.include_health_insurance_benefit &&
    !spec.include_health_insurance_need
  );
}

// The conditions trend_comparability.json names under custom_measures.breaks.
const CONDITIONS = {
  yearly_threshold_from_spending_components: (spec, methods) =>
    !spec.anchor_year && usesHarmonizedCe(spec, methods),
  cash_income_against_official_or_guideline_thresholds: (spec) =>
    cashAgainstOfficialOrGuideline(spec),
};

/**
 * Whether ``spec`` takes each year's threshold from the ones Census published,
 * so that a correction to those thresholds bears on its line.
 */
export function usesPublishedSpmThresholds(spec, methods) {
  return (
    spec.threshold_structure === "component_basket" &&
    !spec.anchor_year &&
    !usesHarmonizedCe(spec, methods)
  );
}

// An unfamiliar condition breaks the line: a gap we can't rule out beats a
// joined line we can't defend.
function customBreakApplies(rule, spec, methods) {
  if (rule.applies_when) {
    return CONDITIONS[rule.applies_when]?.(spec, methods) ?? true;
  }
  if (rule.applies_unless) {
    return !(CONDITIONS[rule.applies_unless]?.(spec, methods) ?? false);
  }
  return true;
}

function lineBreak(entry, notes) {
  return {
    from: entry.from_year,
    to: entry.to_year,
    label: entry.label,
    notes,
    effects: entry.published_effects ?? [],
    sources: entry.sources ?? [],
  };
}

/** Where the line of one of the historical measures breaks. */
export function measureBreaks(history, measure) {
  if (!history || !measure) return [];
  return history.comparability.breaks
    .filter((b) => b.line_break && b.measures.includes(measure))
    .map((b) => lineBreak(b, [b.note, b.measure_notes?.[measure]].filter(Boolean)));
}

/** Where a custom measure's line breaks. */
export function customBreaks(history, spec, methods) {
  if (!history) return [];
  const { breaks, custom_measures: custom } = history.comparability;
  return custom.breaks
    .filter((rule) => customBreakApplies(rule, spec, methods))
    .map((rule) => {
      const shared = breaks.find((b) => b.id === rule.id) ?? {};
      const label = rule.label ?? shared.label ?? "Changed method";
      return lineBreak({ ...shared, ...rule, label }, [rule.note]);
    });
}

/**
 * Lay the chart's series out over the years it shows. Each series arrives
 * with ``values`` for ``years``; one with a historical ``measure`` and
 * ``field`` also gets its earlier rates, and the span then reaches back to
 * them. ``shownYears`` limits a chart that has no earlier rates.
 */
export function layOutTrend(history, series, years, shownYears = years) {
  const past = (s, year) =>
    s.measure && s.field
      ? history?.series[String(year)]?.[s.measure]?.[s.field] ?? null
      : null;
  const early = (history?.reference_years ?? []).filter(
    (year) => !years.includes(year) && series.some((s) => past(s, year) != null),
  );
  const span = [...early, ...shownYears].sort((a, b) => a - b);
  return {
    years: span,
    series: series.map((s) => ({
      ...s,
      breaks: s.breaks ?? [],
      values: span.map((year) =>
        years.includes(year) ? s.values[years.indexOf(year)] ?? null : past(s, year),
      ),
    })),
  };
}

const crosses = (from, to, b) => from <= b.from && b.to <= to;

/**
 * Split a series into runs no break interrupts, dropping missing years. Two
 * neighbouring points also part when the years between them hold a break, so
 * a year that failed to load can't join the two sides.
 */
export function unbrokenRuns(years, values, breaks = []) {
  const runs = [];
  let last = null;
  years.forEach((year, index) => {
    const value = values[index];
    if (value == null || Number.isNaN(value)) return;
    const point = { year, index, value };
    if (last && !breaks.some((b) => crosses(last.year, year, b))) {
      runs.at(-1).push(point);
    } else {
      runs.push([point]);
    }
    last = point;
  });
  return runs;
}

// The breaks a reader can see in one series: rates on both sides.
function visibleBreaks(series, years) {
  const shown = years.filter((_, i) => series.values[i] != null);
  if (!shown.length) return [];
  return series.breaks.filter((b) => crosses(shown[0], shown.at(-1), b));
}

const LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ";

export const joinNames = (names) =>
  names.length < 2 ? names.join("") : `${names.slice(0, -1).join(", ")} and ${names.at(-1)}`;

/**
 * The chart's breaks in year order, each with the letter that marks it on
 * the chart, the table and the note. ``only`` names the lines that break
 * when another line runs through.
 */
export function trendBreaks({ years, series }) {
  const found = new Map();
  for (const s of series) {
    for (const b of visibleBreaks(s, years)) {
      const key = `${b.from}-${b.to}`;
      const entry = found.get(key) ?? {
        from: b.from, to: b.to, label: b.label, effects: b.effects,
        notes: [], sources: [], lines: [], measures: [],
      };
      // Census's note covers a custom line that breaks beside an official one.
      if (s.measure || !entry.notes.length) {
        entry.notes = [...new Set([...entry.notes, ...b.notes])];
      }
      entry.sources = [...new Set([...entry.sources, ...b.sources])];
      entry.lines.push(s.name);
      entry.measures.push(s.measure ?? null);
      found.set(key, entry);
    }
  }
  return [...found.values()]
    .sort((a, b) => a.from - b.from || a.to - b.to)
    .map(({ effects, measures, ...entry }, i) => {
      const through = series.some((s) => {
        const shown = years.filter((_, j) => s.values[j] != null);
        return !entry.lines.includes(s.name) && shown.length > 0 &&
          crosses(shown[0], shown.at(-1), entry);
      });
      const official = measures.every((m) => m === "opm") ? "opm" : "spm";
      return {
        ...entry,
        letter: LETTERS[i],
        only: through ? joinNames(entry.lines) : null,
        effect: effects.find((e) => e.measure === official) ?? null,
      };
    });
}

/**
 * The changes that don't break a line but bear on the years it shows. A
 * custom line shares what touches every measure, which is the survey, and,
 * with ``publishedThresholds``, any correction to Census's thresholds.
 */
export function trendCautions(history, { years, series }) {
  if (!history) return [];
  const { breaks, year_notes: yearNotes } = history.comparability;
  const all = Object.keys(history.measures);
  const sharesThresholds = (s, entry) =>
    !s.measure && s.publishedThresholds && entry.kind === "threshold_correction";
  const applies = (s, entry) => {
    const shown = years.filter((_, i) => s.values[i] != null);
    if (!shown.length || !entry.covers(shown[0], shown.at(-1))) return false;
    return s.measure
      ? entry.measures.includes(s.measure)
      : all.every((m) => entry.measures.includes(m)) || sharesThresholds(s, entry);
  };
  return [
    ...breaks.filter((b) => !b.line_break).map((b) => ({
      ...b,
      order: b.from_year,
      when: yearSpan([b.from_year, b.to_year]),
      covers: (first, last) => crosses(first, last, { from: b.from_year, to: b.to_year }),
    })),
    ...yearNotes.map((n) => ({
      ...n,
      order: n.year,
      when: String(n.year),
      covers: (first, last) =>
        n.year <= last && first <= (n.through_year ?? n.year),
    })),
  ]
    .map((entry) => ({ entry, lines: series.filter((s) => applies(s, entry)) }))
    .filter(({ lines }) => lines.length > 0)
    .sort((a, b) => a.entry.order - b.entry.order)
    .map(({ entry: { id, when, label, note, sources, ...entry }, lines }) => ({
      id, when, label, sources,
      note: lines.some((s) => sharesThresholds(s, entry))
        ? `${note} Your measure builds on the same thresholds.`
        : note,
    }));
}

/** "2020, 2022 to 2025": the years in words, leaving out any that are missing. */
export function yearList(years) {
  const spans = [];
  for (const year of years) {
    if (spans.length && year === spans.at(-1).at(-1) + 1) spans.at(-1).push(year);
    else spans.push([year]);
  }
  return spans.map((span) => yearSpan(span).replace("–", " to ")).join(", ");
}

const quote = (value) => `"${String(value).replaceAll('"', '""')}"`;

/**
 * The chart's data as CSV: one row for each unbroken run, so a chart drawn
 * from the file has the same gaps, and a note on each row after a break.
 * ``extraRows`` are [name, value per year]; ``notes`` are [name, years, text].
 */
export function trendCsv({ years, series }, { extraRows = [], notes = [] } = {}) {
  const lines = [["Series", "Comparable years", ...years, "Note"].join(",")];
  for (const s of series) {
    const runs = unbrokenRuns(years, s.values, s.breaks);
    if (!runs.length) {
      lines.push([quote(s.name), "", ...years.map(() => ""), ""].join(","));
    }
    runs.forEach((run, i) => {
      const byYear = new Map(run.map((p) => [p.year, p.value]));
      const crossed = i === 0
        ? []
        : s.breaks.filter((b) => crosses(runs[i - 1].at(-1).year, run[0].year, b));
      const note = crossed
        .map((b) => `Don't compare with earlier years. ${b.label}: ${b.notes.join(" ")}`)
        .join(" ");
      lines.push([
        quote(s.name),
        quote(yearList(run.map((p) => p.year))),
        ...years.map((y) => (byYear.has(y) ? byYear.get(y).toFixed(2) : "")),
        note && quote(note),
      ].join(","));
    });
  }
  for (const [name, values] of extraRows) {
    lines.push([name, "", ...values.map((v) => (v ? quote(v) : "")), ""].join(","));
  }
  for (const [name, when, text] of notes) {
    lines.push(
      [quote(name), when && quote(when.replace("–", " to ")), ...years.map(() => ""), quote(text)].join(","),
    );
  }
  return lines.join("\n");
}
