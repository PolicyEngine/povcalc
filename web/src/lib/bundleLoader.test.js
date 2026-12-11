import assert from "node:assert/strict";
import { test } from "node:test";
import { gzipSync } from "node:zlib";

import { fetchGzipJson } from "../engine/povEngine.js";
import { bundleState, loadBundleYears } from "./bundleLoader.js";

// App.jsx loads each year with fetchGzipJson and these handlers.
function tracker() {
  const bundles = {};
  const errors = {};
  return {
    bundles,
    errors,
    handlers: {
      onStart: (year) => {
        errors[year] = null;
      },
      onLoaded: (year, bundle) => {
        bundles[year] = bundle;
      },
      onFailed: (year, err) => {
        errors[year] = String(err?.message || err);
      },
    },
  };
}

const fetchYear = (year) => fetchGzipJson(`/data/units_${year}.json.gz`);

test("a failed bundle download is recorded and a retry loads it", async (t) => {
  const requests = [];
  t.mock.method(globalThis, "fetch", async (url) => {
    requests.push(url);
    if (url.includes("units_2025") && requests.length === 1) {
      return new Response("unavailable", { status: 500 });
    }
    const year = Number(url.match(/units_(\d+)/)[1]);
    return new Response(gzipSync(JSON.stringify({ reference_year: year })));
  });
  const { bundles, errors, handlers } = tracker();
  assert.equal(bundleState(2025, bundles, errors), "loading");

  await loadBundleYears([2025, 2024], fetchYear, handlers);
  // Loading has finished, so 2025 reads as failed, never as still loading.
  assert.match(errors[2025], /HTTP 500/);
  assert.equal(bundleState(2025, bundles, errors), "failed");
  assert.equal(bundleState(2024, bundles, errors), "ready");

  // The retry fetches only the missing year and loads it.
  const missing = [2025, 2024].filter((year) => !bundles[year]);
  assert.deepEqual(missing, [2025]);
  await loadBundleYears(missing, fetchYear, handlers);
  assert.equal(bundleState(2025, bundles, errors), "ready");
  assert.equal(bundles[2025].reference_year, 2025);
  assert.deepEqual(
    requests.map((url) => url.match(/units_(\d+)/)[1]),
    ["2025", "2024", "2025"],
  );
});

test("a cancelled load reports neither a bundle nor a failure", async () => {
  let cancelled = false;
  const seen = [];
  await loadBundleYears(
    [2025, 2024],
    async (year) => {
      seen.push(`fetch ${year}`);
      cancelled = true;
      throw new Error("aborted");
    },
    {
      isCancelled: () => cancelled,
      onLoaded: (year) => seen.push(`loaded ${year}`),
      onFailed: (year) => seen.push(`failed ${year}`),
    },
  );
  assert.deepEqual(seen, ["fetch 2025"]);

  cancelled = false;
  const loaded = [];
  await loadBundleYears(
    [2025],
    async () => {
      cancelled = true;
      return {};
    },
    { isCancelled: () => cancelled, onLoaded: (year) => loaded.push(year) },
  );
  assert.deepEqual(loaded, []);
});
