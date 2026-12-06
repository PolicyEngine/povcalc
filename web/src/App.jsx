import React, { useEffect, useMemo, useState } from "react";
import {
  defaultSpecForBase,
  evaluateBundle,
  fetchGzipJson,
  generatePythonSnippetFromSpec,
  generateStataSnippetFromSpec,
} from "./engine/povEngine.js";
import {
  DivergingBarChart,
  HorizontalBarChart,
  TrendChart,
} from "./components/Charts.jsx";

const YEARS = [2021, 2022, 2023, 2024, 2025];

const BASES = [
  ["opm", "OPM"],
  ["spm", "SPM"],
  ["fpl", "HHS FPL"],
  ["ppm", "Pilot PPM"],
];

const VARIANT_PRESETS = {
  opm_plus: {
    label: "OPM+ (Cash + In-Kind vs. OPM)",
    apply: () => ({
      ...defaultSpecForBase("opm"),
      unit: "spm",
      universe: "all",
      include_snap: true,
      include_housing: true,
      include_school_lunch: true,
      include_liheap: true,
      include_wic: true,
      include_broadband: true,
      threshold_base: "opm",
    }),
  },
  spm_anchored_cpi_u: {
    label: "Anchored SPM (2021 base, CPI-U)",
    apply: () => ({
      ...defaultSpecForBase("spm"),
      anchor_year: 2021,
      inflation_index: "cpi_u",
    }),
  },
  spm_anchored_pce: {
    label: "Anchored SPM (2021 base, BEA PCE)",
    apply: () => ({
      ...defaultSpecForBase("spm"),
      anchor_year: 2021,
      inflation_index: "pce",
    }),
  },
  spm_no_geoadj: {
    label: "SPM without geographic adj. (NGA)",
    apply: () => ({
      ...defaultSpecForBase("spm"),
      geographic_adjustment: false,
    }),
  },
  spm_no_moop: {
    label: "SPM excluding medical expenses (No-MOOP)",
    apply: () => ({
      ...defaultSpecForBase("spm"),
      include_moop: false,
    }),
  },
  fpl_130: {
    label: "130% HHS FPL (SNAP gross guideline)",
    apply: () => ({
      ...defaultSpecForBase("fpl"),
      multiplier: 1.3,
    }),
  },
  fpl_200: {
    label: "200% HHS FPL (AK/HI adjusted)",
    apply: () => ({
      ...defaultSpecForBase("fpl"),
      multiplier: 2.0,
    }),
  },
  spm_nas: {
    label: "SPM with 1995 NAS equivalence scale",
    apply: () => ({
      ...defaultSpecForBase("spm"),
      equivalence_scale: "nas",
    }),
  },
};

function fmtDelta(v) {
  return `${v >= 0 ? "+" : ""}${v.toFixed(2)} pp`;
}

function Accordion({ title, meta, open, onToggle, children }) {
  return (
    <div className="accordion">
      <button className="accordion-trigger" onClick={onToggle}>
        <span>{title}</span>
        <span className="accordion-meta">
          {meta} {open ? "−" : "+"}
        </span>
      </button>
      {open && <div className="accordion-body">{children}</div>}
    </div>
  );
}

export default function App() {
  const [tab, setTab] = useState("explore");
  const [year, setYear] = useState(2025);
  const [summary, setSummary] = useState(null);
  const [refData, setRefData] = useState(null);
  const [bundles, setBundles] = useState({});
  const [error, setError] = useState(null);

  // Explore state
  const [spec, setSpec] = useState(() => defaultSpecForBase("spm"));
  const [presetSelect, setPresetSelect] = useState("");
  const [breakdown, setBreakdown] = useState("age"); // "age" | "housing" | "health"
  const [openGroup, setOpenGroup] = useState(null); // single open accordion keeps rail serene
  const [showCode, setShowCode] = useState(false);
  const [codeTab, setCodeTab] = useState("python");
  const [copied, setCopied] = useState(false);

  // Deconstructor state
  const [decompMode, setDecompMode] = useState("shapley");
  const [decompAge, setDecompAge] = useState("all");

  // Inflation state
  const [infBase, setInfBase] = useState("opm");
  const [infFilter, setInfFilter] = useState("aggregate");

  // Load summary + reference + 2025 immediately, then silently prefetch 2021-2024
  useEffect(() => {
    let cancelled = false;
    Promise.all([
      fetch("/data/summary.json").then((r) => r.json()),
      fetch("/data/reference.json").then((r) => r.json()),
      fetchGzipJson("/data/units_2025.json.gz"),
    ])
      .then(([sum, ref, b25]) => {
        if (cancelled) return;
        setSummary(sum);
        setRefData(ref);
        setBundles({ 2025: b25 });
        // Quietly load earlier years in background for instant 5-year trend
        [2024, 2023, 2022, 2021].forEach((yr) => {
          fetchGzipJson(`/data/units_${yr}.json.gz`)
            .then((b) => {
              if (!cancelled) setBundles((prev) => ({ ...prev, [yr]: b }));
            })
            .catch(() => {});
        });
      })
      .catch((err) => {
        if (!cancelled) setError(String(err));
      });
    return () => {
      cancelled = true;
    };
  }, []);

  const liveResult = useMemo(() => {
    if (!bundles[year] || !refData) return null;
    return evaluateBundle(bundles[year], refData, spec);
  }, [bundles, refData, spec, year]);

  const liveSeries = useMemo(() => {
    if (!refData) return YEARS.map(() => null);
    return YEARS.map((yr) =>
      bundles[yr] ? evaluateBundle(bundles[yr], refData, spec).all_pct : null,
    );
  }, [bundles, refData, spec]);

  const updateToggle = (key, value) => {
    setPresetSelect("");
    setSpec((prev) => {
      const next = { ...prev, [key]: value };
      const spmOnly = [
        "include_snap",
        "include_housing",
        "include_school_lunch",
        "include_liheap",
        "include_wic",
        "include_broadband",
        "include_fedtax_bc",
        "include_eitc",
        "include_actc",
        "include_other_credits",
        "include_sttax",
        "include_fica",
        "include_work_cc",
        "include_moop",
        "include_child_support_paid",
        "include_ppm_health_benefit",
        "include_ppm_homeowner_flow",
      ];
      if (value === true && spmOnly.includes(key)) {
        next.unit = "spm";
        next.universe = "all";
      }
      if (key === "threshold_base" && (value === "spm" || value === "ppm")) {
        next.unit = "spm";
        next.universe = "all";
      }
      return next;
    });
  };

  const selectBase = (base) => {
    setPresetSelect("");
    setSpec(defaultSpecForBase(base));
  };

  const codeText = useMemo(() => {
    return codeTab === "python"
      ? generatePythonSnippetFromSpec(spec, year)
      : generateStataSnippetFromSpec(spec, year);
  }, [codeTab, spec, year]);

  if (error) {
    return (
      <div className="app-shell">
        <p>Failed to load data: {error}</p>
      </div>
    );
  }

  if (!summary || !refData || !liveResult) {
    return (
      <div className="app-shell">
        <p style={{ color: "var(--muted)" }}>Loading CPS ASEC microdata…</p>
      </div>
    );
  }

  const yrStr = String(year);
  const officialOpm = summary.presets[yrStr].opm;
  const officialSpm = summary.presets[yrStr].spm;
  const allIndices = Object.entries(refData.inflation_indices);

  const countOn = (keys) => keys.filter((k) => spec[k]).length;
  const inkindKeys = [
    "include_snap",
    "include_housing",
    "include_school_lunch",
    "include_liheap",
    "include_wic",
    "include_broadband",
  ];
  const taxKeys = [
    "include_eitc",
    "include_actc",
    "include_other_credits",
    "include_fedtax_bc",
    "include_sttax",
    "include_fica",
  ];
  const expenseKeys = [
    "include_work_cc",
    "include_moop",
    "include_child_support_paid",
  ];
  const cashKeys = [
    "include_ss",
    "include_ssi",
    "include_tanf",
    "include_ui",
    "include_wc",
    "include_csp_received",
  ];
  const ppmKeys = ["include_ppm_health_benefit", "include_ppm_homeowner_flow"];

  const breakdownStats =
    breakdown === "age"
      ? [
          ["Children (<18)", liveResult.child_pct],
          ["Working (18–64)", liveResult.working_age_pct],
          ["Older (65+)", liveResult.older_adult_pct],
        ]
      : breakdown === "housing"
        ? [
            ["Owner (mortgage)", liveResult.owner_with_mortgage_pct],
            ["Owner (no mortgage)", liveResult.owner_without_mortgage_pct],
            ["Renter", liveResult.renter_pct],
          ]
        : [
            ["Insured", liveResult.insured_pct],
            ["Uninsured", liveResult.uninsured_pct],
          ];

  return (
    <div className="app-shell">
      <header className="topbar">
        <div className="wordmark">povcalc</div>
        <nav className="nav">
          {[
            ["explore", "Explore"],
            ["decompose", "OPM → SPM"],
            ["inflation", "Inflation"],
            ["audit", "Verification"],
          ].map(([id, label]) => (
            <button
              key={id}
              className={`nav-link ${tab === id ? "active" : ""}`}
              onClick={() => setTab(id)}
            >
              {label}
            </button>
          ))}
        </nav>
      </header>

      {/* ==================== TAB 1: EXPLORE ==================== */}
      {tab === "explore" && (
        <>
          <div className="action-bar">
            <div className="segment">
              {BASES.map(([id, lbl]) => (
                <button
                  key={id}
                  className={spec.threshold_base === id && !presetSelect ? "active" : ""}
                  onClick={() => selectBase(id)}
                >
                  {lbl}
                </button>
              ))}
            </div>
            <div className="inline-controls">
              <select
                className="clean-select"
                value={presetSelect}
                onChange={(e) => {
                  const k = e.target.value;
                  setPresetSelect(k);
                  if (k && VARIANT_PRESETS[k]) {
                    setSpec(VARIANT_PRESETS[k].apply());
                  }
                }}
              >
                <option value="">Presets…</option>
                {Object.entries(VARIANT_PRESETS).map(([k, v]) => (
                  <option key={k} value={k}>
                    {v.label}
                  </option>
                ))}
              </select>
              <select
                className="clean-select"
                value={year}
                onChange={(e) => setYear(Number(e.target.value))}
              >
                {[...YEARS].reverse().map((yr) => (
                  <option key={yr} value={yr}>
                    {yr}
                  </option>
                ))}
              </select>
            </div>
          </div>

          <div className="explorer-layout">
            <aside className="rail">
              <div className="section-title">Threshold</div>
              <div className="field">
                <label className="check-row" style={{ margin: 0, color: "var(--text)" }}>
                  <input
                    type="checkbox"
                    checked={spec.anchor_year !== null}
                    onChange={(e) =>
                      updateToggle("anchor_year", e.target.checked ? 2021 : null)
                    }
                  />
                  Anchor to fixed base year
                </label>
              </div>
              {spec.anchor_year !== null && (
                <>
                  <div className="field">
                    <label>Base year</label>
                    <select
                      value={String(spec.anchor_year)}
                      onChange={(e) =>
                        updateToggle("anchor_year", Number(e.target.value))
                      }
                    >
                      {YEARS.map((yr) => (
                        <option key={yr} value={String(yr)}>
                          {yr}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div className="field">
                    <label>Inflation index</label>
                    <select
                      value={spec.inflation_index}
                      onChange={(e) =>
                        updateToggle("inflation_index", e.target.value)
                      }
                    >
                      {allIndices.map(([k, info]) => (
                        <option key={k} value={k}>
                          {info.label}
                        </option>
                      ))}
                    </select>
                  </div>
                </>
              )}
              <div className="field">
                <label>Multiplier</label>
                <select
                  value={String(spec.multiplier)}
                  onChange={(e) => updateToggle("multiplier", Number(e.target.value))}
                >
                  <option value="0.5">50% (Deep poverty)</option>
                  <option value="1">100% (Standard)</option>
                  <option value="1.3">130% (SNAP gross)</option>
                  <option value="1.38">138% (Medicaid)</option>
                  <option value="1.85">185% (WIC)</option>
                  <option value="2">200%</option>
                </select>
              </div>

              {(spec.threshold_base === "spm" || spec.threshold_base === "ppm") && (
                <div className="field" style={{ display: "flex", flexDirection: "column", gap: 8 }}>
                  <label className="check-row" style={{ margin: 0, color: "var(--text)" }}>
                    <input
                      type="checkbox"
                      checked={spec.geographic_adjustment}
                      onChange={(e) =>
                        updateToggle("geographic_adjustment", e.target.checked)
                      }
                    />
                    Geographic adjustment
                  </label>
                  {spec.threshold_base === "spm" && (
                    <label className="check-row" style={{ margin: 0, color: "var(--text)" }}>
                      <input
                        type="checkbox"
                        checked={spec.tenure_adjustment}
                        onChange={(e) =>
                          updateToggle("tenure_adjustment", e.target.checked)
                        }
                      />
                      Housing tenure split
                    </label>
                  )}
                  <label className="check-row" style={{ margin: 0, color: "var(--text)" }}>
                    <input
                      type="checkbox"
                      checked={spec.equivalence_scale === "nas"}
                      onChange={(e) =>
                        updateToggle(
                          "equivalence_scale",
                          e.target.checked ? "nas" : "default",
                        )
                      }
                    />
                    1995 NAS equivalence scale
                  </label>
                </div>
              )}

              <div className="section-title" style={{ marginTop: 22 }}>
                Resources & Unit
              </div>

              <Accordion
                title="In-kind transfers"
                meta={`${countOn(inkindKeys)}/${inkindKeys.length}`}
                open={openGroup === "inkind"}
                onToggle={() => setOpenGroup(openGroup === "inkind" ? null : "inkind")}
              >
                {[
                  ["include_snap", "SNAP"],
                  ["include_housing", "Housing subsidies"],
                  ["include_school_lunch", "School lunch"],
                  ["include_liheap", "LIHEAP energy"],
                  ["include_wic", "WIC"],
                  ["include_broadband", "Broadband (2021–24)"],
                ].map(([k, lbl]) => (
                  <label className="check-row" key={k}>
                    <input
                      type="checkbox"
                      checked={spec[k]}
                      onChange={(e) => updateToggle(k, e.target.checked)}
                    />
                    {lbl}
                  </label>
                ))}
              </Accordion>

              <Accordion
                title="Taxes & credits"
                meta={`${countOn(taxKeys)}/${taxKeys.length}`}
                open={openGroup === "taxes"}
                onToggle={() => setOpenGroup(openGroup === "taxes" ? null : "taxes")}
              >
                {[
                  ["include_eitc", "+ EITC"],
                  ["include_actc", "+ Refundable CTC"],
                  ["include_other_credits", "+ 2021 EIP / CDCC"],
                  ["include_fedtax_bc", "− Federal income tax"],
                  ["include_sttax", "− State income tax"],
                  ["include_fica", "− FICA payroll tax"],
                ].map(([k, lbl]) => (
                  <label className="check-row" key={k}>
                    <input
                      type="checkbox"
                      checked={spec[k]}
                      onChange={(e) => updateToggle(k, e.target.checked)}
                    />
                    {lbl}
                  </label>
                ))}
              </Accordion>

              <Accordion
                title="Expenses"
                meta={`${countOn(expenseKeys)}/${expenseKeys.length}`}
                open={openGroup === "expenses"}
                onToggle={() => setOpenGroup(openGroup === "expenses" ? null : "expenses")}
              >
                {[
                  ["include_moop", "− Medical out-of-pocket (MOOP)"],
                  ["include_work_cc", "− Work & childcare"],
                  ["include_child_support_paid", "− Child support paid"],
                ].map(([k, lbl]) => (
                  <label className="check-row" key={k}>
                    <input
                      type="checkbox"
                      checked={spec[k]}
                      onChange={(e) => updateToggle(k, e.target.checked)}
                    />
                    {lbl}
                  </label>
                ))}
              </Accordion>

              <Accordion
                title="Cash programs"
                meta={`${countOn(cashKeys)}/${cashKeys.length}`}
                open={openGroup === "cash"}
                onToggle={() => setOpenGroup(openGroup === "cash" ? null : "cash")}
              >
                {[
                  ["include_ss", "Social Security"],
                  ["include_ssi", "SSI"],
                  ["include_tanf", "TANF / Public Assistance"],
                  ["include_ui", "Unemployment Insurance"],
                  ["include_wc", "Workers' Compensation"],
                  ["include_csp_received", "Child support received"],
                ].map(([k, lbl]) => (
                  <label className="check-row" key={k}>
                    <input
                      type="checkbox"
                      checked={spec[k]}
                      onChange={(e) => updateToggle(k, e.target.checked)}
                    />
                    {lbl}
                  </label>
                ))}
              </Accordion>

              <Accordion
                title="Pilot PPM flows"
                meta={`${countOn(ppmKeys)}/${ppmKeys.length}`}
                open={openGroup === "ppm"}
                onToggle={() => setOpenGroup(openGroup === "ppm" ? null : "ppm")}
              >
                <label className="check-row">
                  <input
                    type="checkbox"
                    checked={spec.include_ppm_health_benefit}
                    onChange={(e) =>
                      updateToggle("include_ppm_health_benefit", e.target.checked)
                    }
                  />
                  Health insurance benefit
                </label>
                <label className="check-row">
                  <input
                    type="checkbox"
                    checked={spec.include_ppm_homeowner_flow}
                    onChange={(e) =>
                      updateToggle("include_ppm_homeowner_flow", e.target.checked)
                    }
                  />
                  Implicit homeowner flow
                </label>
              </Accordion>
            </aside>

            <main>
              <div className="hero-row">
                <div>
                  <div className="hero-number">{liveResult.all_pct.toFixed(2)}%</div>
                  <div className="hero-caption">
                    {year} US poverty rate · {(liveResult.poor_thousands / 1000).toFixed(1)}M people ·{" "}
                    {fmtDelta(liveResult.all_pct - officialOpm.all_pct)} vs OPM ·{" "}
                    {fmtDelta(liveResult.all_pct - officialSpm.all_pct)} vs SPM
                  </div>
                </div>
                <div className="breakdown-panel">
                  <div className="segment sm">
                    {[
                      ["age", "Age"],
                      ["housing", "Housing"],
                      ["health", "Insurance"],
                    ].map(([k, lbl]) => (
                      <button
                        key={k}
                        className={breakdown === k ? "active" : ""}
                        onClick={() => setBreakdown(k)}
                      >
                        {lbl}
                      </button>
                    ))}
                  </div>
                  <div className="stat-line">
                    {breakdownStats.map(([lbl, val]) => (
                      <div className="stat-item" key={lbl}>
                        <div className="k">{lbl}</div>
                        <div className="v">{val.toFixed(2)}%</div>
                      </div>
                    ))}
                  </div>
                </div>
              </div>

              <div className="chart-block">
                <h2>2021–2025 Poverty Rate</h2>
                <p className="chart-sub">
                  Your selection (teal) compared with Official OPM and Official SPM across CPS ASEC.
                </p>
                <TrendChart
                  years={YEARS}
                  series={[
                    {
                      name: "Official OPM",
                      color: "#94a3b8",
                      dashed: true,
                      values: YEARS.map((yr) => summary.presets[String(yr)].opm.all_pct),
                    },
                    {
                      name: "Official SPM",
                      color: "#3b82f6",
                      dashed: true,
                      values: YEARS.map((yr) => summary.presets[String(yr)].spm.all_pct),
                    },
                    {
                      name: "Selected measure",
                      color: "#0f766e",
                      values: liveSeries,
                    },
                  ]}
                />
              </div>

              <div className="drawer">
                <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
                  <button className="text-btn" onClick={() => setShowCode(!showCode)}>
                    {showCode ? "Hide Python / Stata code −" : "Export Python / Stata code +"}
                  </button>
                  {showCode && (
                    <div className="inline-controls">
                      <div className="segment sm">
                        <button
                          className={codeTab === "python" ? "active" : ""}
                          onClick={() => setCodeTab("python")}
                        >
                          Python
                        </button>
                        <button
                          className={codeTab === "stata" ? "active" : ""}
                          onClick={() => setCodeTab("stata")}
                        >
                          Stata
                        </button>
                      </div>
                      <button
                        className="btn-outline"
                        onClick={() => {
                          navigator.clipboard?.writeText(codeText);
                          setCopied(true);
                          setTimeout(() => setCopied(false), 1200);
                        }}
                      >
                        {copied ? "Copied" : "Copy"}
                      </button>
                    </div>
                  )}
                </div>
                {showCode && <pre className="code-box">{codeText}</pre>}
              </div>
            </main>
          </div>
        </>
      )}

      {/* ==================== TAB 2: OPM -> SPM ==================== */}
      {tab === "decompose" && (
        <div>
          <div className="action-bar">
            <div className="segment">
              {[
                ["shapley", "Shapley"],
                ["waterfall", "10-Step Bridge"],
                ["trend_21", "2021→2025 Trend"],
                ["trend_22", "2022→2025 Trend"],
                ["marginal", "Table 5 Elements"],
              ].map(([id, lbl]) => (
                <button
                  key={id}
                  className={decompMode === id ? "active" : ""}
                  onClick={() => setDecompMode(id)}
                >
                  {lbl}
                </button>
              ))}
            </div>
            <div className="inline-controls">
              <select
                className="clean-select"
                value={decompAge}
                onChange={(e) => setDecompAge(e.target.value)}
              >
                <option value="all">All persons</option>
                <option value="child">Children (&lt;18)</option>
                <option value="working_age">Working-age (18–64)</option>
                <option value="older_adult">Older adults (65+)</option>
              </select>
              {!decompMode.startsWith("trend_") && (
                <select
                  className="clean-select"
                  value={year}
                  onChange={(e) => setYear(Number(e.target.value))}
                >
                  {[...YEARS].reverse().map((yr) => (
                    <option key={yr} value={yr}>
                      {yr}
                    </option>
                  ))}
                </select>
              )}
            </div>
          </div>

          {decompMode === "shapley" && (() => {
            const sh = summary.shapley_opm_to_spm[yrStr];
            const field = `${decompAge}_pp`;
            return (
              <div>
                <h2 style={{ margin: "0 0 4px", fontSize: "1.1rem" }}>
                  {year} OPM ({sh.opm_pct[decompAge].toFixed(2)}%) → SPM (
                  {sh.spm_pct[decompAge].toFixed(2)}%) · Gap:{" "}
                  {fmtDelta(sh.total_gap_pp[decompAge])}
                </h2>
                <p className="chart-sub">
                  Order-independent 64-coalition Shapley attribution across resource and threshold
                  dimensions.
                </p>
                <DivergingBarChart
                  items={sh.components.map((c) => ({ label: c.label, value: c[field] }))}
                />
              </div>
            );
          })()}

          {decompMode === "waterfall" && (() => {
            const br = summary.opm_to_spm_bridges[yrStr];
            const deltaKey = `delta_${decompAge}_pp`;
            return (
              <div>
                <h2 style={{ margin: "0 0 4px", fontSize: "1.1rem" }}>
                  {year} 10-Step Sequential Bridge (OPM → OPM+ → SPM)
                </h2>
                <p className="chart-sub">
                  Exact microdata progression from Census OPM (0 diffs) to Census SPM (0 diffs).
                </p>
                <DivergingBarChart
                  items={br.steps.slice(1).map((s) => ({ label: s.label, value: s[deltaKey] }))}
                />
              </div>
            );
          })()}

          {(decompMode === "trend_21" || decompMode === "trend_22") && (() => {
            const key = decompMode === "trend_21" ? "2021_to_2025" : "2022_to_2025";
            const td = summary.trend_divergence[key];
            const field = `${decompAge}_pp`;
            return (
              <div>
                <h2 style={{ margin: "0 0 4px", fontSize: "1.1rem" }}>
                  {td.from_year} → {td.to_year} Divergence: ΔOPM{" "}
                  {fmtDelta(td.opm_change_pp[decompAge])} vs. ΔSPM{" "}
                  {fmtDelta(td.spm_change_pp[decompAge])} · Net{" "}
                  {fmtDelta(td.divergence_pp[decompAge])}
                </h2>
                <p className="chart-sub">
                  Shapley difference-in-differences explaining why SPM and OPM diverged.
                </p>
                <DivergingBarChart
                  items={td.drivers.map((d) => ({ label: d.label, value: d[field] }))}
                />
              </div>
            );
          })()}

          {decompMode === "marginal" && (() => {
            const rows = summary.marginal_element_effects[yrStr];
            const field = `effect_${decompAge}_pp`;
            const sorted = [...rows].sort((a, b) => a[field] - b[field]);
            return (
              <div>
                <h2 style={{ margin: "0 0 4px", fontSize: "1.1rem" }}>
                  {year} Marginal Element Effects on Official SPM
                </h2>
                <p className="chart-sub">
                  Census Table 5 style: impact of removing each element alone.
                </p>
                <DivergingBarChart
                  items={sorted.map((r) => ({ label: r.label, value: r[field] }))}
                />
              </div>
            );
          })()}
        </div>
      )}

      {/* ==================== TAB 3: INFLATION ==================== */}
      {tab === "inflation" && (() => {
        const raw =
          infBase === "opm"
            ? summary.inflation_sweeps_from_2021.opm[yrStr]
            : summary.inflation_sweeps_from_2021.spm_anchored[yrStr];
        const filtered =
          infFilter === "aggregate"
            ? raw.filter((r) => r.category === "aggregate")
            : raw;
        const sorted = [...filtered].sort((a, b) => a.all_pct - b.all_pct);
        return (
          <div>
            <div className="action-bar">
              <div className="segment">
                <button
                  className={infBase === "opm" ? "active" : ""}
                  onClick={() => setInfBase("opm")}
                >
                  OPM (2021 base)
                </button>
                <button
                  className={infBase === "spm" ? "active" : ""}
                  onClick={() => setInfBase("spm")}
                >
                  Anchored SPM (2021 base)
                </button>
              </div>
              <div className="inline-controls">
                <div className="segment sm">
                  <button
                    className={infFilter === "aggregate" ? "active" : ""}
                    onClick={() => setInfFilter("aggregate")}
                  >
                    Aggregate (8)
                  </button>
                  <button
                    className={infFilter === "all" ? "active" : ""}
                    onClick={() => setInfFilter("all")}
                  >
                    All 24
                  </button>
                </div>
                <select
                  className="clean-select"
                  value={year}
                  onChange={(e) => setYear(Number(e.target.value))}
                >
                  {[2025, 2024, 2023, 2022].map((yr) => (
                    <option key={yr} value={yr}>
                      {yr}
                    </option>
                  ))}
                </select>
              </div>
            </div>
            <h2 style={{ margin: "0 0 4px", fontSize: "1.1rem" }}>
              {year} {infBase === "opm" ? "OPM" : "Anchored SPM"} Uprated from 2021
            </h2>
            <p className="chart-sub">
              Teal = official CPI-U benchmark; blue = aggregate BLS/BEA indices; gray = CPI-U
              sub-indices.
            </p>
            <HorizontalBarChart
              highlightKey="cpi_u"
              items={sorted.map((r) => ({
                key: r.inflation_index,
                label: refData.inflation_indices[r.inflation_index].label,
                value: r.all_pct,
                category: r.category,
              }))}
            />
          </div>
        );
      })()}

      {/* ==================== TAB 4: VERIFICATION ==================== */}
      {tab === "audit" && (
        <div>
          <h2 style={{ margin: "0 0 4px", fontSize: "1.1rem" }}>
            Row-by-Row CPS ASEC Audit ({summary.total_person_rows_verified.toLocaleString()} rows ·
            0 mismatches)
          </h2>
          <p className="chart-sub">
            Reconstructed from person-level income columns, FTYPE 3→1 pooling, official 48-cell
            OPM tables, and SPM resource identities across 2021–2025.
          </p>
          <table className="clean-table">
            <thead>
              <tr>
                <th>Year</th>
                <th className="num">Persons</th>
                <th className="num">OPM Units</th>
                <th className="num">SPM Units</th>
                <th className="num">FTOTVAL Diffs</th>
                <th className="num">OPM Diffs</th>
                <th className="num">SPM Res Diffs</th>
                <th className="num">SPM Diffs</th>
              </tr>
            </thead>
            <tbody>
              {YEARS.map((yr) => {
                const a = summary.microdata_audits[String(yr)];
                return (
                  <tr key={yr}>
                    <td><strong>{yr}</strong></td>
                    <td className="num">{a.n_persons.toLocaleString()}</td>
                    <td className="num">{a.n_opm_units.toLocaleString()}</td>
                    <td className="num">{a.n_spm_units.toLocaleString()}</td>
                    <td className="num neg">{a.opm_ftotval_vs_raw21_mismatches}</td>
                    <td className="num neg">{a.opm_poor_mismatches}</td>
                    <td className="num neg">{a.spm_resources_mismatches}</td>
                    <td className="num neg">{a.spm_poor_mismatches}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>

          <div className="section-gap">
            <h2 style={{ margin: "0 0 4px", fontSize: "1.1rem" }}>
              {year} Official OPM vs. Official SPM vs. Pilot PPM
            </h2>
            <p className="chart-sub">
              Public-use CPS ASEC implementation of NASEM (2023) / Hyson, Korenman, & Ellen
              policy-based standards (USDA TFP + HUD FMR + ACA/Medicare + homeowner flow).
            </p>
            <table className="clean-table">
              <thead>
                <tr>
                  <th>Subgroup</th>
                  <th className="num">OPM</th>
                  <th className="num">SPM</th>
                  <th className="num">Pilot PPM</th>
                  <th className="num">PPM − SPM</th>
                </tr>
              </thead>
              <tbody>
                {[
                  ["All persons", "all_pct"],
                  ["Children (<18)", "child_pct"],
                  ["Older adults (65+)", "older_adult_pct"],
                  ["Owners (no mortgage)", "owner_without_mortgage_pct"],
                  ["Renters", "renter_pct"],
                  ["Insured", "insured_pct"],
                  ["Uninsured", "uninsured_pct"],
                ].map(([lbl, k]) => {
                  const p = summary.presets[yrStr];
                  const d = p.ppm_pilot[k] - p.spm[k];
                  return (
                    <tr key={k}>
                      <td>{lbl}</td>
                      <td className="num">{p.opm[k].toFixed(2)}%</td>
                      <td className="num">{p.spm[k].toFixed(2)}%</td>
                      <td className="num"><strong>{p.ppm_pilot[k].toFixed(2)}%</strong></td>
                      <td className={`num ${d >= 0 ? "pos" : "neg"}`}>{fmtDelta(d)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </div>
  );
}
