import React from "react";

/**
 * Which data the page shows, worked out from the files that loaded:
 * - "local": the gitignored data/uk/local folder (dev only);
 * - "published": real bundles listed in reference.json;
 * - "aggregates": a real-data summary, live toggles on synthetic bundles;
 * - "synthetic": the committed synthetic build (summary and bundles).
 */
export function dataModeFor({ dataMode, summary, published }) {
  if (dataMode === "local") return "local";
  if (published?.years?.length) return "published";
  if (summary && summary.synthetic === false) return "aggregates";
  return "synthetic";
}

export const DATA_MODE_LABELS = {
  local: "local Microcosm UK data (not published)",
  published: "Microcosm UK bundles",
  aggregates:
    "Microcosm UK aggregates, with live custom measures on synthetic data",
  synthetic: "synthetic demonstration data",
};

/** The persistent banner or badge naming the data behind the figures. */
export function UkDataBanner({ mode }) {
  if (mode === "published") return null;
  if (mode === "local") {
    return (
      <div className="uk-data-badge" role="status">
        <span className="uk-badge uk-badge-local">Local</span> Local Microcosm
        UK data (not published). Do not deploy this build.
      </div>
    );
  }
  if (mode === "aggregates") {
    return (
      <div className="uk-banner" role="status">
        <strong>Synthetic live data.</strong> Live custom measures are running
        on synthetic demonstration data. Figures for the named measures above
        are computed on Microcosm UK.
      </div>
    );
  }
  return (
    <div className="uk-banner" role="status">
      <strong>Synthetic demonstration data.</strong> Every figure on this page,
      named measures included, is computed on synthetic households generated
      to exercise the workbench. They are not estimates of UK poverty. Live
      custom measures are running on synthetic demonstration data.
    </div>
  );
}
