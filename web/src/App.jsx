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

const QUICK_PRESETS = [
  { label: "OPM", apply: () => defaultSpecForBase("opm") },
  {
    label: "OPM+ (In-Kind)",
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
  { label: "SPM", apply: () => defaultSpecForBase("spm") },
  {
    label: "Anchored SPM (CPI-U)",
    apply: () => ({
      ...defaultSpecForBase("spm"),
      anchor_year: 2021,
      inflation_index: "cpi_u",
    }),
  },
  {
    label: "Anchored SPM (PCE)",
    apply: () => ({
      ...defaultSpecForBase("spm"),
      anchor_year: 2021,
      inflation_index: "pce",
    }),
  },
  {
    label: "SPM No Geoadj (NGA)",
    apply: () => ({
      ...defaultSpecForBase("spm"),
      geographic_adjustment: false,
    }),
  },
  {
    label: "SPM No MOOP",
    apply: () => ({
      ...defaultSpecForBase("spm"),
      include_moop: false,
    }),
  },
  {
    label: "130% FPL (SNAP)",
    apply: () => ({
      ...defaultSpecForBase("fpl"),
      multiplier: 1.3,
    }),
  },
  {
    label: "200% FPL",
    apply: () => ({
      ...defaultSpecForBase("fpl"),
      multiplier: 2.0,
    }),
  },
  { label: "Pilot PPM", apply: () => defaultSpecForBase("ppm") },
];

function fmtDelta(v) {
  const s = v >= 0 ? "+" : "";
  return `${s}${v.toFixed(2)} pp`;
}

export default function App() {
  const [tab, setTab] = useState("explorer");
  const [year, setYear] = useState(2025);
  const [summary, setSummary] = useState(null);
  const [refData, setRefData] = useState(null);
  const [bundles, setBundles] = useState({});
  const [loadingYear, setLoadingYear] = useState(null);
  const [error, setError] = useState(null);

  // Live Explorer state
  const [spec, setSpec] = useState(() => defaultSpecForBase("spm"));
  const [codeTab, setCodeTab] = useState("python");
  const [copied, setCopied] = useState(false);

  // Deconstructor tab state
  const [decompMode, setDecompMode] = useState("shapley");
  const [decompAge, setDecompAge] = useState("all");
  const [trendPair, setTrendPair] = useState("2021_to_2025");

  // Inflation tab state
  const [infBase, setInfBase] = useState("opm");
  const [infFilter, setInfFilter] = useState("all");

  // Load summary + reference + 2025 unit bundle on mount
  useEffect(() => {
    let cancelled = false;
    Promise.all([
      fetch("/data/summary.json").then((r) => r.json()),
      fetch("/data/reference.json").then((r) => r.json()),
    ])
      .then(([sum, ref]) => {
        if (!cancelled) {
          setSummary(sum);
          setRefData(ref);
        }
      })
      .catch((err) => {
        if (!cancelled) setError(String(err));
      });
    return () => {
      cancelled = true;
    };
  }, []);

  // Load selected year bundle on demand
  useEffect(() => {
    if (bundles[year]) return;
    let cancelled = false;
    setLoadingYear(year);
    fetchGzipJson(`/data/units_${year}.json.gz`)
      .then((b) => {
        if (!cancelled) {
          setBundles((prev) => ({ ...prev, [year]: b }));
          setLoadingYear(null);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(String(err));
          setLoadingYear(null);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [year, bundles]);

  const loadAllYears = () => {
    YEARS.forEach((yr) => {
      if (!bundles[yr]) {
        fetchGzipJson(`/data/units_${yr}.json.gz`)
          .then((b) => setBundles((prev) => ({ ...prev, [yr]: b })))
          .catch((err) => setError(String(err)));
      }
    });
  };

  // Live calculation on active year (<5 ms)
  const liveResult = useMemo(() => {
    if (!bundles[year] || !refData) return null;
    return evaluateBundle(bundles[year], refData, spec);
  }, [bundles, refData, spec, year]);

  // Live 5-year series for loaded years
  const liveSeries = useMemo(() => {
    if (!refData) return YEARS.map(() => null);
    return YEARS.map((yr) =>
      bundles[yr] ? evaluateBundle(bundles[yr], refData, spec).all_pct : null,
    );
  }, [bundles, refData, spec]);

  const loadedYearCount = YEARS.filter((yr) => Boolean(bundles[yr])).length;

  const updateToggle = (key, value) => {
    setSpec((prev) => {
      const next = { ...prev, [key]: value };
      // If an SPM-only toggle is enabled, automatically ensure SPM unit
      if (
        value === true &&
        [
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
        ].includes(key)
      ) {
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

  const codeText = useMemo(() => {
    return codeTab === "python"
      ? generatePythonSnippetFromSpec(spec, year)
      : generateStataSnippetFromSpec(spec, year);
  }, [codeTab, spec, year]);

  const handleCopy = () => {
    navigator.clipboard?.writeText(codeText);
    setCopied(true);
    setTimeout(() => setCopied(false), 1400);
  };

  if (error) {
    return (
      <div className="app-shell">
        <div className="card">
          <h2>Failed to load data</h2>
          <p>{error}</p>
        </div>
      </div>
    );
  }

  if (!summary || !refData) {
    return (
      <div className="app-shell">
        <div className="card">
          <h2>Loading povcalc microdata workbench…</h2>
        </div>
      </div>
    );
  }

  const yrStr = String(year);
  const officialOpm = summary.presets[yrStr].opm;
  const officialSpm = summary.presets[yrStr].spm;
  const allIndices = Object.entries(refData.inflation_indices);

  return (
    <div className="app-shell">
      <header className="header">
        <div className="brand">
          <h1>
            povcalc <span className="badge">CPS ASEC 2021–2025 · 0-diff verified</span>
          </h1>
          <p>
            On-the-fly US poverty measurement workbench: OPM, SPM, HHS FPL, Pilot PPM,
            OPM→SPM decompositions, and 24 BLS/BEA inflation indices.
          </p>
        </div>
        <nav className="nav-tabs">
          {[
            ["explorer", "Poverty Explorer"],
            ["deconstructor", "OPM → SPM Deconstructor"],
            ["inflation", "24 Inflation Indices"],
            ["ppm_audit", "Pilot PPM & 0-Diff Audit"],
          ].map(([id, label]) => (
            <button
              key={id}
              className={`nav-tab ${tab === id ? "active" : ""}`}
              onClick={() => setTab(id)}
            >
              {label}
            </button>
          ))}
        </nav>
      </header>

      {/* ==================== TAB 1: LIVE EXPLORER ==================== */}
      {tab === "explorer" && (
        <div className="explorer-grid">
          <aside className="card">
            <div className="control-group">
              <h3>Reference Year & Quick Presets</h3>
              <div className="pill-row">
                {YEARS.map((yr) => (
                  <button
                    key={yr}
                    className={`pill ${year === yr ? "active" : ""}`}
                    onClick={() => setYear(yr)}
                  >
                    {yr}
                  </button>
                ))}
              </div>
              <div className="pill-row">
                {QUICK_PRESETS.map((p) => (
                  <button
                    key={p.label}
                    className="pill secondary"
                    onClick={() => setSpec(p.apply())}
                  >
                    {p.label}
                  </button>
                ))}
              </div>
            </div>

            <div className="control-group">
              <h3>Unit & Threshold Construction</h3>
              <div className="field-row">
                <label>Resource unit</label>
                <select
                  value={spec.unit}
                  onChange={(e) => {
                    const u = e.target.value;
                    setSpec((prev) =>
                      u === "opm"
                        ? {
                            ...defaultSpecForBase(
                              prev.threshold_base === "fpl" ? "fpl" : "opm",
                            ),
                            anchor_year: prev.anchor_year,
                            inflation_index: prev.inflation_index,
                            multiplier: prev.multiplier,
                          }
                        : { ...prev, unit: "spm", universe: "all" },
                    );
                  }}
                >
                  <option value="opm">OPM family (FTYPE 3→1)</option>
                  <option value="spm">SPM unit (pools cohabitors/foster)</option>
                </select>
              </div>
              <div className="field-row">
                <label>Threshold base</label>
                <select
                  value={spec.threshold_base}
                  onChange={(e) => updateToggle("threshold_base", e.target.value)}
                >
                  <option value="opm">Census OPM (48-cell)</option>
                  <option value="spm">BLS/Census SPM (FCSUti)</option>
                  <option value="fpl">HHS FPL (48+DC / AK / HI)</option>
                  <option value="ppm">Pilot PPM (TFP + FMR + ACA/Medicare)</option>
                </select>
              </div>
              <div className="field-row">
                <label>Threshold multiplier</label>
                <select
                  value={String(spec.multiplier)}
                  onChange={(e) => updateToggle("multiplier", Number(e.target.value))}
                >
                  <option value="0.5">50% (Deep poverty)</option>
                  <option value="1">100% (Standard)</option>
                  <option value="1.3">130% (SNAP gross)</option>
                  <option value="1.38">138% (ACA Medicaid)</option>
                  <option value="1.5">150%</option>
                  <option value="1.85">185% (WIC)</option>
                  <option value="2">200%</option>
                </select>
              </div>
              <div className="field-row">
                <label>Anchor threshold year</label>
                <select
                  value={spec.anchor_year === null ? "none" : String(spec.anchor_year)}
                  onChange={(e) =>
                    updateToggle(
                      "anchor_year",
                      e.target.value === "none" ? null : Number(e.target.value),
                    )
                  }
                >
                  <option value="none">Contemporaneous (unanchored)</option>
                  {YEARS.map((yr) => (
                    <option key={yr} value={String(yr)}>
                      Anchor to {yr}
                    </option>
                  ))}
                </select>
              </div>
              {spec.anchor_year !== null && (
                <div className="field-row">
                  <label>Inflation index (24)</label>
                  <select
                    value={spec.inflation_index}
                    onChange={(e) => updateToggle("inflation_index", e.target.value)}
                  >
                    {allIndices.map(([k, info]) => (
                      <option key={k} value={k}>
                        {info.label}
                      </option>
                    ))}
                  </select>
                </div>
              )}
              {(spec.threshold_base === "spm" || spec.threshold_base === "ppm") && (
                <>
                  <div className="toggle-grid" style={{ marginTop: 8 }}>
                    <label className="toggle-item">
                      <input
                        type="checkbox"
                        checked={spec.geographic_adjustment}
                        onChange={(e) =>
                          updateToggle("geographic_adjustment", e.target.checked)
                        }
                      />
                      Geographic adj.
                    </label>
                    {spec.threshold_base === "spm" && (
                      <label className="toggle-item">
                        <input
                          type="checkbox"
                          checked={spec.tenure_adjustment}
                          onChange={(e) =>
                            updateToggle("tenure_adjustment", e.target.checked)
                          }
                        />
                        Tenure split
                      </label>
                    )}
                  </div>
                  <div className="field-row">
                    <label>Equivalence scale</label>
                    <select
                      value={spec.equivalence_scale}
                      onChange={(e) =>
                        updateToggle("equivalence_scale", e.target.value)
                      }
                    >
                      <option value="default">Official SPM 3-parameter</option>
                      <option value="nas">1995 NAS (A + 0.7K)^0.7</option>
                    </select>
                  </div>
                </>
              )}
            </div>

            <div className="control-group">
              <h3>In-Kind Transfers (SPM Units)</h3>
              <div className="toggle-grid">
                {[
                  ["include_snap", "SNAP"],
                  ["include_housing", "Housing subsidies"],
                  ["include_school_lunch", "School lunch"],
                  ["include_liheap", "LIHEAP energy"],
                  ["include_wic", "WIC"],
                  ["include_broadband", "Broadband (2021–24)"],
                ].map(([k, lbl]) => (
                  <label className="toggle-item" key={k}>
                    <input
                      type="checkbox"
                      checked={spec[k]}
                      onChange={(e) => updateToggle(k, e.target.checked)}
                    />
                    {lbl}
                  </label>
                ))}
              </div>
            </div>

            <div className="control-group">
              <h3>Taxes, Credits & Expenses</h3>
              <div className="toggle-grid">
                {[
                  ["include_eitc", "+ EITC"],
                  ["include_actc", "+ Refundable CTC"],
                  ["include_other_credits", "+ 2021 EIP/CDCC"],
                  ["include_fedtax_bc", "− Fed tax (pre-cred)"],
                  ["include_sttax", "− State income tax"],
                  ["include_fica", "− FICA payroll"],
                  ["include_work_cc", "− Work / childcare"],
                  ["include_moop", "− Medical (MOOP)"],
                  ["include_child_support_paid", "− Child support paid"],
                ].map(([k, lbl]) => (
                  <label className="toggle-item" key={k}>
                    <input
                      type="checkbox"
                      checked={spec[k]}
                      onChange={(e) => updateToggle(k, e.target.checked)}
                    />
                    {lbl}
                  </label>
                ))}
              </div>
              {spec.include_work_cc && (
                <label className="toggle-item" style={{ marginTop: 6 }}>
                  <input
                    type="checkbox"
                    checked={spec.work_cc_capped}
                    onChange={(e) => updateToggle("work_cc_capped", e.target.checked)}
                  />
                  Cap work/childcare at lowest earner
                </label>
              )}
            </div>

            <div className="control-group">
              <h3>Pilot PPM Resource Flows</h3>
              <div className="toggle-grid">
                <label className="toggle-item">
                  <input
                    type="checkbox"
                    checked={spec.include_ppm_health_benefit}
                    onChange={(e) =>
                      updateToggle("include_ppm_health_benefit", e.target.checked)
                    }
                  />
                  Health ins. benefit
                </label>
                <label className="toggle-item">
                  <input
                    type="checkbox"
                    checked={spec.include_ppm_homeowner_flow}
                    onChange={(e) =>
                      updateToggle("include_ppm_homeowner_flow", e.target.checked)
                    }
                  />
                  Homeowner net flow
                </label>
              </div>
            </div>

            <div className="control-group">
              <h3>Cash Safety-Net Sub-Toggles</h3>
              <div className="toggle-grid">
                {[
                  ["include_ss", "Social Security"],
                  ["include_ssi", "SSI"],
                  ["include_tanf", "TANF / PAW"],
                  ["include_ui", "Unemployment Ins."],
                  ["include_wc", "Workers' Comp"],
                  ["include_csp_received", "Child support rec."],
                ].map(([k, lbl]) => (
                  <label className="toggle-item" key={k}>
                    <input
                      type="checkbox"
                      checked={spec[k]}
                      onChange={(e) => updateToggle(k, e.target.checked)}
                    />
                    {lbl}
                  </label>
                ))}
              </div>
            </div>
          </aside>

          <main>
            <div className="status-bar">
              <span>
                {loadingYear
                  ? `Loading CPS ASEC ${loadingYear} unit bundle…`
                  : liveResult
                    ? `Live microdata evaluation on ${liveResult.n_units.toLocaleString()} ${liveResult.unit_used.toUpperCase()} units in ${liveResult.elapsed_ms} ms (0-diff verified vs Census)`
                    : ""}
              </span>
              {loadedYearCount < YEARS.length && (
                <button className="btn" onClick={loadAllYears}>
                  Load all 5 years ({loadedYearCount}/5 loaded) for live trend
                </button>
              )}
            </div>

            {liveResult && (
              <>
                <div className="kpi-grid">
                  {[
                    ["All Persons", liveResult.all_pct, officialOpm.all_pct, officialSpm.all_pct, true],
                    ["Children (<18)", liveResult.child_pct, officialOpm.child_pct, officialSpm.child_pct, false],
                    ["Working (18–64)", liveResult.working_age_pct, officialOpm.working_age_pct, officialSpm.working_age_pct, false],
                    ["Older (65+)", liveResult.older_adult_pct, officialOpm.older_adult_pct, officialSpm.older_adult_pct, false],
                  ].map(([lbl, val, opmV, spmV, isPrimary]) => (
                    <div className={`kpi ${isPrimary ? "primary" : ""}`} key={lbl}>
                      <div className="kpi-label">{lbl}</div>
                      <div className="kpi-value">{val.toFixed(2)}%</div>
                      <div className="kpi-sub">
                        vs OPM: {fmtDelta(val - opmV)} · vs SPM: {fmtDelta(val - spmV)}
                      </div>
                    </div>
                  ))}
                </div>

                <div className="sub-strip">
                  {[
                    ["Owner (mortgage)", liveResult.owner_with_mortgage_pct],
                    ["Owner (no mortgage)", liveResult.owner_without_mortgage_pct],
                    ["Renter", liveResult.renter_pct],
                    ["Insured", liveResult.insured_pct],
                    ["Uninsured", liveResult.uninsured_pct],
                  ].map(([lbl, v]) => (
                    <div className="sub-box" key={lbl}>
                      <div className="lbl">{lbl}</div>
                      <div className="val">{v.toFixed(2)}%</div>
                    </div>
                  ))}
                </div>
              </>
            )}

            <div className="card">
              <div className="toolbar">
                <div>
                  <h2>2021–2025 Trajectory vs. Official OPM & Official SPM</h2>
                  <p className="subtle" style={{ marginBottom: 0 }}>
                    {loadedYearCount === 5
                      ? "All 5 years loaded — toggle any setting on the left to watch the full 2021–2025 series move live."
                      : `Showing ${loadedYearCount}/5 loaded years for your custom specification (click "Load all 5 years" above for the full live trajectory).`}
                  </p>
                </div>
              </div>
              <TrendChart
                years={YEARS}
                series={[
                  {
                    name: "Official OPM",
                    color: "#64748b",
                    dashed: true,
                    values: YEARS.map((yr) => summary.presets[String(yr)].opm.all_pct),
                  },
                  {
                    name: "Official SPM",
                    color: "#2563eb",
                    dashed: true,
                    values: YEARS.map((yr) => summary.presets[String(yr)].spm.all_pct),
                  },
                  {
                    name: "Your Custom Measure",
                    color: "#0f766e",
                    values: liveSeries,
                  },
                ]}
              />
            </div>

            <div className="card">
              <div className="toolbar">
                <h2 style={{ margin: 0 }}>Reproducible Code Export (RY{year})</h2>
                <div className="pill-row" style={{ marginBottom: 0 }}>
                  <button
                    className={`pill ${codeTab === "python" ? "active" : ""}`}
                    onClick={() => setCodeTab("python")}
                  >
                    Python
                  </button>
                  <button
                    className={`pill ${codeTab === "stata" ? "active" : ""}`}
                    onClick={() => setCodeTab("stata")}
                  >
                    Stata (.do)
                  </button>
                  <button className="btn" onClick={handleCopy}>
                    {copied ? "Copied!" : "Copy"}
                  </button>
                </div>
              </div>
              <pre className="code-box">{codeText}</pre>
            </div>
          </main>
        </div>
      )}

      {/* ==================== TAB 2: OPM -> SPM DECONSTRUCTOR ==================== */}
      {tab === "deconstructor" && (
        <div>
          <div className="card">
            <div className="toolbar">
              <div className="pill-row" style={{ marginBottom: 0 }}>
                {[
                  ["shapley", "Shapley Attribution (Order-Independent)"],
                  ["waterfall", "10-Step Sequential Bridge"],
                  ["trend", "Over-Time Trend Divergence (ΔSPM − ΔOPM)"],
                  ["marginal", "Table 5 Marginal Element Effects"],
                ].map(([id, lbl]) => (
                  <button
                    key={id}
                    className={`pill ${decompMode === id ? "active" : ""}`}
                    onClick={() => setDecompMode(id)}
                  >
                    {lbl}
                  </button>
                ))}
              </div>
              <div className="pill-row" style={{ marginBottom: 0 }}>
                {decompMode === "trend" ? (
                  [
                    ["2021_to_2025", "2021 → 2025"],
                    ["2022_to_2025", "2022 → 2025 (Post-ARPA)"],
                  ].map(([k, lbl]) => (
                    <button
                      key={k}
                      className={`pill ${trendPair === k ? "active" : ""}`}
                      onClick={() => setTrendPair(k)}
                    >
                      {lbl}
                    </button>
                  ))
                ) : (
                  YEARS.map((yr) => (
                    <button
                      key={yr}
                      className={`pill ${year === yr ? "active" : ""}`}
                      onClick={() => setYear(yr)}
                    >
                      {yr}
                    </button>
                  ))
                )}
              </div>
            </div>
            <div className="pill-row" style={{ marginBottom: 0 }}>
              {[
                ["all", "All Persons"],
                ["child", "Children (<18)"],
                ["working_age", "Working-Age (18–64)"],
                ["older_adult", "Older Adults (65+)"],
              ].map(([k, lbl]) => (
                <button
                  key={k}
                  className={`pill ${decompAge === k ? "active" : ""}`}
                  onClick={() => setDecompAge(k)}
                >
                  {lbl}
                </button>
              ))}
            </div>
          </div>

          {decompMode === "shapley" && (() => {
            const sh = summary.shapley_opm_to_spm[yrStr];
            const field = `${decompAge}_pp`;
            const items = sh.components.map((c) => ({
              label: c.label,
              value: c[field],
            }));
            return (
              <div className="card">
                <h2>
                  {year} Order-Independent Shapley Decomposition: OPM (
                  {sh.opm_pct[decompAge].toFixed(2)}%) → SPM (
                  {sh.spm_pct[decompAge].toFixed(2)}%) · Total gap:{" "}
                  {fmtDelta(sh.total_gap_pp[decompAge])}
                </h2>
                <p className="subtle">
                  Domain shift (OPM family → SPM unit) plus exact 64-coalition Shapley values
                  across all six resource and threshold dimensions. Sums identically to SPM − OPM.
                </p>
                <DivergingBarChart items={items} />
                <table className="data-table" style={{ marginTop: 14 }}>
                  <thead>
                    <tr>
                      <th>Component</th>
                      <th className="num">All (pp)</th>
                      <th className="num">Child &lt;18 (pp)</th>
                      <th className="num">Working 18–64 (pp)</th>
                      <th className="num">Older 65+ (pp)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {sh.components.map((c) => (
                      <tr key={c.key}>
                        <td>{c.label}</td>
                        <td className={`num ${c.all_pp >= 0 ? "pos" : "neg"}`}>{fmtDelta(c.all_pp)}</td>
                        <td className={`num ${c.child_pp >= 0 ? "pos" : "neg"}`}>{fmtDelta(c.child_pp)}</td>
                        <td className={`num ${c.working_age_pp >= 0 ? "pos" : "neg"}`}>{fmtDelta(c.working_age_pp)}</td>
                        <td className={`num ${c.older_adult_pp >= 0 ? "pos" : "neg"}`}>{fmtDelta(c.older_adult_pp)}</td>
                      </tr>
                    ))}
                    <tr style={{ fontWeight: 700 }}>
                      <td>Total SPM − OPM gap</td>
                      <td className="num">{fmtDelta(sh.total_gap_pp.all)}</td>
                      <td className="num">{fmtDelta(sh.total_gap_pp.child)}</td>
                      <td className="num">{fmtDelta(sh.total_gap_pp.working_age)}</td>
                      <td className="num">{fmtDelta(sh.total_gap_pp.older_adult)}</td>
                    </tr>
                  </tbody>
                </table>
              </div>
            );
          })()}

          {decompMode === "waterfall" && (() => {
            const br = summary.opm_to_spm_bridges[yrStr];
            const deltaKey = `delta_${decompAge}_pp`;
            const items = br.steps.slice(1).map((s) => ({
              label: s.label,
              value: s[deltaKey],
            }));
            return (
              <div className="card">
                <h2>{year} 10-Step Sequential Bridge: OPM → OPM+ → SPM</h2>
                <p className="subtle">
                  Starts at exact Census OPM (0 diffs) and lands on exact Census SPM (0 diffs),
                  splitting MOOP from work/childcare and threshold level from tenure and geography.
                </p>
                <DivergingBarChart items={items} />
                <table className="data-table" style={{ marginTop: 14 }}>
                  <thead>
                    <tr>
                      <th>Step</th>
                      <th className="num">All (%)</th>
                      <th className="num">Δ All (pp)</th>
                      <th className="num">Child &lt;18 (%)</th>
                      <th className="num">Older 65+ (%)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {br.steps.map((s, idx) => (
                      <tr key={s.key}>
                        <td>{s.label}</td>
                        <td className="num">{s.all_pct.toFixed(2)}%</td>
                        <td className={`num ${idx === 0 ? "" : s.delta_all_pp >= 0 ? "pos" : "neg"}`}>
                          {idx === 0 ? "—" : fmtDelta(s.delta_all_pp)}
                        </td>
                        <td className="num">{s.child_pct.toFixed(2)}%</td>
                        <td className="num">{s.older_adult_pct.toFixed(2)}%</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
          })()}

          {decompMode === "trend" && (() => {
            const td = summary.trend_divergence[trendPair];
            const field = `${decompAge}_pp`;
            const items = td.drivers.map((d) => ({ label: d.label, value: d[field] }));
            return (
              <div className="card">
                <h2>
                  Over-Time Divergence ({td.from_year} → {td.to_year}): ΔOPM ={" "}
                  {fmtDelta(td.opm_change_pp[decompAge])} vs. ΔSPM ={" "}
                  {fmtDelta(td.spm_change_pp[decompAge])} · Net Divergence ={" "}
                  {fmtDelta(td.divergence_pp[decompAge])}
                </h2>
                <p className="subtle">
                  Shapley difference-in-differences explaining why Official SPM and Official OPM
                  moved in opposite directions over {td.from_year}–{td.to_year}.
                </p>
                <DivergingBarChart items={items} />
                <table className="data-table" style={{ marginTop: 14 }}>
                  <thead>
                    <tr>
                      <th>Divergence Driver</th>
                      <th className="num">All (pp)</th>
                      <th className="num">Child &lt;18 (pp)</th>
                      <th className="num">Working 18–64 (pp)</th>
                      <th className="num">Older 65+ (pp)</th>
                    </tr>
                  </thead>
                  <tbody>
                    {td.drivers.map((d) => (
                      <tr key={d.key}>
                        <td>{d.label}</td>
                        <td className={`num ${d.all_pp >= 0 ? "pos" : "neg"}`}>{fmtDelta(d.all_pp)}</td>
                        <td className={`num ${d.child_pp >= 0 ? "pos" : "neg"}`}>{fmtDelta(d.child_pp)}</td>
                        <td className={`num ${d.working_age_pp >= 0 ? "pos" : "neg"}`}>{fmtDelta(d.working_age_pp)}</td>
                        <td className={`num ${d.older_adult_pp >= 0 ? "pos" : "neg"}`}>{fmtDelta(d.older_adult_pp)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            );
          })()}

          {decompMode === "marginal" && (() => {
            const rows = summary.marginal_element_effects[yrStr];
            const field = `effect_${decompAge}_pp`;
            const sorted = [...rows].sort((a, b) => a[field] - b[field]);
            return (
              <div className="card">
                <h2>{year} Marginal Element Effects on Official SPM (Census Table 5 Style)</h2>
                <p className="subtle">
                  Change in SPM poverty rate from including each element alone, holding every other
                  component fixed (negative = reduces poverty; positive = increases poverty).
                </p>
                <DivergingBarChart
                  items={sorted.map((r) => ({ label: r.label, value: r[field] }))}
                />
              </div>
            );
          })()}
        </div>
      )}

      {/* ==================== TAB 3: 24 INFLATION INDICES ==================== */}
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
          <div className="card">
            <div className="toolbar">
              <div>
                <h2>
                  {year} {infBase === "opm" ? "OPM" : "Anchored SPM"} Uprated from 2021 Across{" "}
                  {filtered.length} BLS/BEA Inflation Indices
                </h2>
                <p className="subtle" style={{ marginBottom: 0 }}>
                  Teal = CPI-U (official OPM benchmark), Blue = aggregate indices (C-CPI-U, BEA PCE,
                  GDP Deflator, FCSUti-CPI, CPI-W), Gray = CPI-U basket sub-indices.
                </p>
              </div>
              <div className="pill-row" style={{ marginBottom: 0 }}>
                <button
                  className={`pill ${infBase === "opm" ? "active" : ""}`}
                  onClick={() => setInfBase("opm")}
                >
                  OPM (2021 base)
                </button>
                <button
                  className={`pill ${infBase === "spm" ? "active" : ""}`}
                  onClick={() => setInfBase("spm")}
                >
                  Anchored SPM (2021 base)
                </button>
                <button
                  className={`pill ${infFilter === "all" ? "active" : ""}`}
                  onClick={() => setInfFilter("all")}
                >
                  All 24
                </button>
                <button
                  className={`pill ${infFilter === "aggregate" ? "active" : ""}`}
                  onClick={() => setInfFilter("aggregate")}
                >
                  Aggregate (8)
                </button>
                {YEARS.slice(1).map((yr) => (
                  <button
                    key={yr}
                    className={`pill ${year === yr ? "active" : ""}`}
                    onClick={() => setYear(yr)}
                  >
                    {yr}
                  </button>
                ))}
              </div>
            </div>
            <HorizontalBarChart
              highlightKey="cpi_u"
              items={sorted.map((r) => ({
                key: r.inflation_index,
                label: `${refData.inflation_indices[r.inflation_index].label}`,
                value: r.all_pct,
                category: r.category,
              }))}
            />
            <table className="data-table" style={{ marginTop: 14 }}>
              <thead>
                <tr>
                  <th>Index</th>
                  <th>Official Series ID</th>
                  <th className="num">2021→{year} Factor</th>
                  <th className="num">All (%)</th>
                  <th className="num">Child &lt;18 (%)</th>
                  <th className="num">Older 65+ (%)</th>
                </tr>
              </thead>
              <tbody>
                {sorted.map((r) => (
                  <tr key={r.inflation_index}>
                    <td>{refData.inflation_indices[r.inflation_index].label}</td>
                    <td><code>{r.official_id}</code></td>
                    <td className="num">{r.inflation_factor.toFixed(4)}×</td>
                    <td className="num"><strong>{r.all_pct.toFixed(2)}%</strong></td>
                    <td className="num">{r.child_pct.toFixed(2)}%</td>
                    <td className="num">{r.older_adult_pct.toFixed(2)}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        );
      })()}

      {/* ==================== TAB 4: PILOT PPM & 0-DIFF AUDIT ==================== */}
      {tab === "ppm_audit" && (() => {
        const p = summary.presets[yrStr];
        const opm = p.opm;
        const spm = p.spm;
        const ppm = p.ppm_pilot;
        const rows = [
          ["All Persons", opm.all_pct, spm.all_pct, ppm.all_pct],
          ["Children (<18)", opm.child_pct, spm.child_pct, ppm.child_pct],
          ["Working-Age (18–64)", opm.working_age_pct, spm.working_age_pct, ppm.working_age_pct],
          ["Older Adults (65+)", opm.older_adult_pct, spm.older_adult_pct, ppm.older_adult_pct],
          ["Owners (with mortgage)", opm.owner_with_mortgage_pct, spm.owner_with_mortgage_pct, ppm.owner_with_mortgage_pct],
          ["Owners (no mortgage)", opm.owner_without_mortgage_pct, spm.owner_without_mortgage_pct, ppm.owner_without_mortgage_pct],
          ["Renters", opm.renter_pct, spm.renter_pct, ppm.renter_pct],
          ["Insured", opm.insured_pct, spm.insured_pct, ppm.insured_pct],
          ["Uninsured", opm.uninsured_pct, spm.uninsured_pct, ppm.uninsured_pct],
        ];
        return (
          <div>
            <div className="card">
              <div className="toolbar">
                <div>
                  <h2>{year} Pilot Principal Poverty Measure (PPM) vs. OPM & SPM</h2>
                  <p className="subtle" style={{ marginBottom: 0 }}>
                    Public-use CPS ASEC implementation of the 2023 NASEM / Hyson, Korenman, & Ellen
                    policy-based standard (USDA Thrifty Food Plan + HUD/NLIHC 2BR FMR + CMS ACA Silver
                    & Medicare benchmarks + implicit homeowner net flow).
                  </p>
                </div>
                <div className="pill-row" style={{ marginBottom: 0 }}>
                  {YEARS.map((yr) => (
                    <button
                      key={yr}
                      className={`pill ${year === yr ? "active" : ""}`}
                      onClick={() => setYear(yr)}
                    >
                      {yr}
                    </button>
                  ))}
                </div>
              </div>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Population Subgroup</th>
                    <th className="num">Official OPM</th>
                    <th className="num">Official SPM</th>
                    <th className="num">Pilot PPM</th>
                    <th className="num">PPM − SPM</th>
                  </tr>
                </thead>
                <tbody>
                  {rows.map(([lbl, vOpm, vSpm, vPpm]) => (
                    <tr key={lbl}>
                      <td>{lbl}</td>
                      <td className="num">{vOpm.toFixed(2)}%</td>
                      <td className="num">{vSpm.toFixed(2)}%</td>
                      <td className="num"><strong>{vPpm.toFixed(2)}%</strong></td>
                      <td className={`num ${vPpm - vSpm >= 0 ? "pos" : "neg"}`}>
                        {fmtDelta(vPpm - vSpm)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="card">
              <h2>
                Row-by-Row Microdata Audit ({summary.total_person_rows_verified.toLocaleString()}{" "}
                Person-Rows · All Core Identities = 0 Mismatches)
              </h2>
              <p className="subtle">
                Every person-level income sum, FTYPE 3→1 primary family merge, FRELU18 cap, 48-cell
                OPM threshold lookup, OPM status, SPM tax/resource identity, and SPM status verified
                against Census CPS ASEC public-use files.
              </p>
              <table className="data-table">
                <thead>
                  <tr>
                    <th>Ref Year</th>
                    <th className="num">Persons</th>
                    <th className="num">OPM Units</th>
                    <th className="num">SPM Units</th>
                    <th className="num">FTOTVAL Diffs</th>
                    <th className="num">OPM Poor Diffs</th>
                    <th className="num">SPM Res Diffs</th>
                    <th className="num">SPM Poor Diffs</th>
                    <th className="num">$1 Break-Even</th>
                  </tr>
                </thead>
                <tbody>
                  {YEARS.map((yr) => {
                    const a = summary.microdata_audits[String(yr)];
                    return (
                      <tr key={yr}>
                        <td><strong>{yr}</strong> (ASEC {a.survey_year})</td>
                        <td className="num">{a.n_persons.toLocaleString()}</td>
                        <td className="num">{a.n_opm_units.toLocaleString()}</td>
                        <td className="num">{a.n_spm_units.toLocaleString()}</td>
                        <td className="num neg">{a.opm_ftotval_vs_raw21_mismatches}</td>
                        <td className="num neg">{a.opm_poor_mismatches}</td>
                        <td className="num neg">{a.spm_resources_mismatches}</td>
                        <td className="num neg">{a.spm_poor_mismatches}</td>
                        <td className="num">{a.person_ptotval_breakeven_count}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </div>
        );
      })()}
    </div>
  );
}
