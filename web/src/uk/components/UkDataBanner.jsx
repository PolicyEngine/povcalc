import React from "react";
import { Callout } from "../ui/index.js";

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

// Banner copy per mode: an icon title and icon bullets, written for a
// reader who has never heard of Microcosm UK.
const BANNERS = {
  local: {
    icon: "lineFixed",
    title: "Private data preview",
    className: "uk-data-badge uk-banner-local",
    items: [
      { key: "data", icon: "dataSource", text: "Real UK survey data (Microcosm UK), loaded from this computer only" },
      { key: "withheld", icon: "withheld", text: "Not published: needs PolicyEngine sign-off before release" },
      { key: "public", icon: "gate", text: "The public version uses synthetic data instead" },
      { key: "build", icon: "buildTime", text: "Builds strip this data automatically" },
      { key: "deploy", icon: "warning", text: "Do not deploy this preview build" },
    ],
  },
  aggregates: {
    icon: "dataSynthetic",
    title: "Mixed data: real named measures, synthetic live measures",
    className: "uk-banner uk-banner-aggregates",
    items: [
      { key: "named", icon: "dataSource", text: "Named measures: computed on Microcosm UK" },
      { key: "live", icon: "live", text: "Live custom measures: run on synthetic demonstration data" },
    ],
  },
  synthetic: {
    icon: "dataSynthetic",
    title: "Synthetic demonstration data",
    className: "uk-banner uk-banner-synthetic",
    items: [
      { key: "all", icon: "dataSynthetic", text: "Every PolicyEngine figure, named measures included: computed on synthetic households" },
      { key: "published", icon: "published", text: "Figures tagged Official or Published: real, from the source named" },
      { key: "purpose", icon: "allControls", text: "Generated to exercise the workbench" },
      { key: "not", icon: "notComparable", text: "Not estimates of UK poverty" },
      { key: "live", icon: "live", text: "Live custom measures: run on synthetic demonstration data" },
    ],
  },
};

/**
 * The persistent banner naming the data behind the figures, on every
 * tab. A privacy safeguard: calm (no yellow), never dismissible, never
 * collapsed. Real published bundles need no banner.
 */
export function UkDataBanner({ mode }) {
  const banner = BANNERS[mode];
  if (!banner) return null;
  return (
    <Callout
      tone="safeguard"
      icon={banner.icon}
      role="status"
      title={banner.title}
      items={banner.items}
      className={banner.className}
    />
  );
}
