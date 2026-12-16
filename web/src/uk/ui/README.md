# UK UI primitives

```js
import { StoryStep, Takeaway, BarList, StatusChip } from "../ui/index.js";
```

Rules that apply to everything here:

- **No hooks.** Every primitive is a pure function. Hooks live only in `UkApp.jsx`. Anything that toggles is a native element (`<details>`) or takes `value` + `onChange`.
- **No CSS or SVG imports in JS.** `ui.css` is loaded once by `uk/index.jsx`. Put your own styles in `components/<Tab>.css`: the glob loads it.
- **No numeric literals for sizes or policy values.** Sizes come from CSS classes and `Icon` sizes (`xs sm md lg xl`). The only inline style allowed is a computed CSS variable, as the bars below use (`--v`, a 0 to 1 fraction).
- **Icons are keys** from `icons.js` (`icon="children"`). They are decorative (`aria-hidden`) unless `Icon` gets a `label`. An icon-only button is `IconButton` with `label`.
- **Values arrive formatted** (`fmtPct`, `fmtPp`, `fmtPounds`, `fmtPeople` from `lib/ukData.js`). Numbers only pick bar lengths and directions.
- **Takeaways are built from data.** A builder returns `null` when any value it needs is missing, and `Takeaway` then renders nothing.
- **Never put a caveat only in `title`.** Use an `InfoChip`, a `Disclosure` or a `Note`. Never put an `InfoChip` (or anything focusable) inside a `<button>` or `<a>`.
- **No yellow.** Direction colours mean above or below, not good or bad.
- **No paragraphs.** Every explanation (About this, notes, captions, empty states, errors, callouts) is `IconBullets`: one idea per bullet, a one-line fragment with an icon, no closing full stop. Titles and subtitles are short label fragments.
- **Every number says where it comes from.** `SourceTag` (below): "PolicyEngine" for model estimates, "PolicyEngine (approximation)" for approximations, "Official" for published statistics. Column headers are "PolicyEngine", "Official" and "PolicyEngine minus official" (`SOURCE_HEADERS`), never "Model" or "Published".

## Story and copy

```jsx
<Takeaway chips={<Chip icon="year">{fyLabel}</Chip>}>
  {sentence /* string or null; null renders nothing */}
</Takeaway>
<Takeaway size="sm">{sentence}</Takeaway>  {/* in-card version, no badge */}

<StoryStep n={1} kicker="How many" icon="stepHowMany" title="Four headline measures"
  id="uk-ov-headline" subtitle="optional one line" actions={<SubTabs … />}>
  …cards…
</StoryStep>
{/* Leave out n for an un-numbered section (icon badge instead of a number). */}

<IconBullets compact items={…} />          {/* plain icon, inherits font size: callouts, popovers, notes */}
proseItems(presetDescription, "about")      // data prose (descriptions, engine notices) -> bullet items, one per clause

<IconBullets columns="2" items={[
  { key: "rel", icon: "relative", text: "Relative: below 60% of this year's median" },
  { key: "abs", icon: "absolute", text: "Absolute: the line held fixed in real terms" },
]} />
```

The tab root keeps its class (`uk-overview`, …). `uk.css` gives those roots, and any `.uk-story`, a column with `--uk-gap-story` (56px) between steps. Inside a step, cards are spaced by `--uk-gap-card` (24px).

## Number sources

```jsx
<SourceTag kind="pe" />                                       {/* teal pill, cpu icon: "PolicyEngine" */}
<SourceTag kind="official">latest</SourceTag>                 {/* children (a value or period) follow the label */}
<SourceTag kind="pe-approx" />                                {/* "PolicyEngine (approximation)" */}
<SourceTag kind="official" publisher="DWP HBAI, March 2026" /> {/* grey pill, landmark icon; publisher in the tooltip */}
<SourceTag kind="official" publisher={pub} compact />         {/* "PE" / "Official" for table cells */}
<SourceKey kinds={["pe", "official"]} publisher="DWP HBAI" /> {/* the pair, under a title */}
<Legend items={sourceLegendItems({ publisher: "DWP HBAI" })} />
<StatTile … source="pe" />  <StatTile … source={{ kind: "official", publisher }} />
<ChartCard … sources={{ kinds: ["pe", "official"], publisher }} />
SOURCE_HEADERS // { pe: "PolicyEngine", official: "Official", gap: "PolicyEngine minus official" }
```

## Statuses, chips and sources

```jsx
<StatusChip status="approximation" />
<StatusChip status="noPublished">{projection ? undefined : "No official figure"}</StatusChip>
<StatusChip status="legOnly" tip={v.gapText} />       {/* tip makes it an InfoChip */}
<StatusChip status="buildTime">{origin}</StatusChip>  {/* children replace the label */}
```

Statuses: `pass passed failed flag explained unexplained context notComparable notComputed differentlyDefined referenceOnly approximation legOnly projection noPublished finalTarget interimTarget repealed inForce official fixedLine floatingLine withheld pending buildTime live` (also exported as `STATUS_KEYS`).

```jsx
<InfoChip icon="about" tip="Couple with no children">Line £x a week</InfoChip>
<DeltaChip value={gap} text={fmtPp(gap)} label={`vs official ${fmtPct(pub)}`} title="PolicyEngine minus official" />
<SourceChip record={comparator} />                         {/* "DWP HBAI, March 2026" ↗, full title on hover */}
<SourceChip source={{ title, url }} prefix="Source: " label="optional override" />
<Chip icon="year">{fyLabel}</Chip>                         {/* static chip; tones: neutral accent info success danger warning safeguard */}
<Badge tone="neutral" icon="info">text</Badge>
```

`StatusPill` is kept only for old markup. Use `StatusChip` in new code.

## Numbers and bars

```jsx
<StatGrid columns="4">                 {/* "auto" | "2" | "3" | "4" */}
  <StatTile icon="deepPoverty" label="Below half the line" title="one-line definition"
    value={fmtPct(x)} sub="of people" size="sm"
    delta={gap} deltaText={fmtPp(gap)} deltaLabel="vs official" source="pe"
    footer={<StatusChip status="projection" />} badge={<ApproxBadge />} />
</StatGrid>
{/* size: sm | md | lg | xl (the Explore hero) */}

<BarList ariaLabel="Rate by age group" max={maxRate} highlightKey="all" markerLabel="Official"
  onSelect={setKey} selectedKey={key}   /* optional: labels become toggle buttons */
  rows={[{ key: "child", label: "Children", icon: groupIcon("child"), value: 29.3,
           valueText: "29.3%", marker: 31, markerText: "Official 31.0%",
           chips: <DeltaChip … />, sub: "hint", muted: false, title: "full name" }]} />

<DivergingList ariaLabel="Effect of removing each element" max={maxAbs}
  rows={[{ key, label, icon, value: delta, valueText: fmtPp(delta, 2) }]} />

<BridgeChart ariaLabel="Relative BHC to relative AHC"
  start={{ label: steps[0].label, value: steps[0].rate, valueText: fmtPct(steps[0].rate, 2) }}
  steps={steps.slice(1).map((s) => ({ key: s.label, label: s.label, delta: s.delta,
    deltaText: fmtPp(s.delta, 2), valueText: fmtPct(s.rate, 2) }))}
  end={{ label: "End: …", value: last.rate, valueText: fmtPct(last.rate, 2) }} />
{/* start bar, every step as a floating segment, end bar. Labels wrap. max defaults to the largest running rate. */}

<ProgressToTarget label="Relative low income" icon="relative" title="full preset label"
  value={v.model} valueText={fmtPct(v.model)} target={v.target} targetText={fmtPct(v.target)}
  max={maxAcrossRows} delta={v.gap} deltaText={`${fmtPp(v.gap)} above the target level`}
  chips={<><StatusChip status="finalTarget" /><Chip icon="year">by FYE 2031</Chip></>} />

<GapBar value={r.gap} limit={r.reviewThreshold} max={sectionMax}
  title={`${fmtPp(r.gap)}, review at ±${fmtPp(r.reviewThreshold)}`} />
```

## Facts and filters

```jsx
<FactGrid items={[
  { key: "uk", icon: "engineUk", label: "policyengine-uk", value: versions.policyengine_uk },
  { key: "build", icon: "build", label: "Build", value: build, mono: true },
  { key: "sha", icon: "checksum", label: "Checksum", value: <StatusChip status="passed">Verified</StatusChip> },
]} />   {/* items with a null value are skipped */}

<FilterPills ariaLabel="Dimension" value={dimension} onChange={onDimension}
  options={[{ id: "all", label: "All", icon: "benchmark", count: 42 }]} />
```

## Cards and layout

```jsx
<Card accent>…</Card>            {/* intro card: teal left rule and soft gradient. flush: no padding */}

<ChartCard id="uk-ov-geo" icon="geography" title="Relative AHC 60% by nation" level={2}
  subtitle="one line" badge={<StatusChip status="fixedLine" tip={…} />}
  actions={<SubTabs … />} legend={<Legend items={[{ label: "Raises the rate", color: "var(--uk-dir-up)", shape: "bar" }]} />}
  takeaway={sentence}                    /* Takeaway size="sm" under the header */
  table={<TableWrap><table className="clean-table uk-table">…</table></TableWrap>}  /* "Show the table" */
  about={<IconBullets items={…} />} aboutTitle="About this chart"
  source={{ title, url }}                /* or sourceRecord={record}; shown once in the foot */
  notes={<Note icon="withheld">…</Note>} watermark>
  <BarList … />
</ChartCard>

<SectionHeader icon="source" title="Reference series" subtitle="…" actions={…} />
<Toolbar ariaLabel="…" start={…} end={…} />
<DetailLayout panel={<DetailPanel icon="inflation" title="CPI" empty="Select an index to see its line and rates.">…</DetailPanel>}>…</DetailLayout>
<Hero …/>                        {/* landing hero (v1); new tabs use Card accent + Takeaway */}
```

## Feedback

```jsx
<Callout tone="safeguard" icon="lineFixed" role="status" title="Private data preview" items={[…]} />  {/* the data banner: calm, never yellow */}
<Callout tone="danger" role="alert" title="Microdata did not download" items={[…]} actions={<Button icon="retry">Retry</Button>} />
<Note icon="licence">One line of muted caption, no full stop</Note>
<EmptyState icon="benchmark" title="No official comparators in the reference data yet" items={[…]} />
<Disclosure compact title="About this page">…</Disclosure>             {/* compact default title: "About this chart" */}
<Disclosure icon="audit" title="Show all checks" preview="12 checks" defaultOpen={failed}>…</Disclosure>
```

## Controls

```jsx
<Button icon="link" variant="outline|primary|ghost|pill" size="sm|md" iconRight="arrowRight">Copy link</Button>
<IconButton icon="edit" label="Edit income" />
<SubTabs ariaLabel="Geography" value={geo} onChange={onGeo} size="sm"
  options={[{ id: "country", label: "Nations", icon: "nation" }, { id: "region", label: "Regions", icon: "region" }]} />
{/* role="group" makes it a picker with aria-pressed (e.g. BHC / AHC toggle) */}
<ChoiceChip icon="relative" active={on} onClick={…} title="full preset label">60%</ChoiceChip>
<PillSelect variant="light" icon="allPeople" label="Group" ariaLabel="Person group" value={g} onValueChange={setG} options={[{ value, label }]} />
<LinkCard icon="tabExplore" title="Build a measure" description="…" href="?country=uk&tab=explore" onClick={() => onOpenTab("explore")} />
<TableWrap><table className="clean-table uk-table">…</table></TableWrap>
<RowLabel icon="children" hint="aged 0 to 15">Children</RowLabel>
<MetaList items={[{ icon: "year", label: "Period", value: "FYE 2025" }]} />
```

## Shell pieces (used by `UkApp.jsx` only)

`PeMark({ className, title })` is the inline PolicyEngine square mark in `currentColor`. `UkFooter()` is the one-row UK footer, and `FOOTER_LINKS` holds its links. `TabBar` is the primary tab row. Do not reuse its `pov-nav-link` class.

## Helpers (`story.js`, `icons.js`)

```js
presetMeta(refData, "hbai_relative_bhc") // { key, family, basis, share, shareText, anchor, anchorText, universe, geography, short: "Relative BHC 60%" }
shortMeasureLabel(refData, key)          // the short label; put presetLabel(presets, key) in title
shortSource({ title, url })              // "DWP HBAI, March 2026"
listPhrase(["a", "b", "c"])              // "a, b and c"
largestBy(rows, (r) => r.delta)          // row with the largest |value|, or null
directionOf(x)                           // "up" | "down" | "flat"

presetIcon(key) familyIcon(id) groupIcon(id) basisIcon(hc) breakdownIcon(id) decompIcon(mode)
indexIcon(index) statusIcon(status) dimensionIcon(dim) wizardStepIcon(i) codeIcon(code) dataModeIcon(mode)
```

Icon keys: see `UK_ICONS` in `icons.js`. Tabs: `TAB_ICONS[tabId]`. If a concept is missing, import the lucide component in your own file and pass `icon={Component}`. Do not edit `icons.js`.
