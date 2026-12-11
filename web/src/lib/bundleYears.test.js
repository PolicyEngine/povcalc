import assert from "node:assert/strict";
import { readdirSync, readFileSync } from "node:fs";
import { join, relative } from "node:path";
import { test } from "node:test";
import { fileURLToPath } from "node:url";

import { loadBundleYears } from "./bundleLoader.js";
import { BUNDLE_YEARS, bundleUrl, MICROCOSM_YEARS } from "./bundleYears.js";
import { YEARS } from "./variantPresets.js";

test("bundleUrl builds each listed year's URL", () => {
  for (const year of YEARS) {
    assert.equal(
      bundleUrl("/poverty/", "cps", year, "v1"),
      `/poverty/data/units_${year}.json.gz?v=v1`,
    );
  }
  for (const year of MICROCOSM_YEARS) {
    assert.equal(
      bundleUrl("/", "microcosm", year, "v1"),
      `/data/units_microcosm_${year}.json.gz?v=v1`,
    );
  }
});

test("bundleUrl refuses a year or dataset without a bundle", () => {
  for (const [dataset, year] of [
    ["cps", 2026],
    ["cps", 2017],
    ["cps", "2025"],
    ["cps", 2025.5],
    ["cps", null],
    ["microcosm", 2023],
    ["microcosm", 2026],
    ["taxsim", 2025],
    ["toString", 2025],
    ["__proto__", 2025],
    ["constructor", 2025],
    [["cps"], 2018],
    [{ toString: () => "cps" }, 2018],
    [new String("cps"), 2018],
  ]) {
    assert.throws(() => bundleUrl("/", dataset, year, "v1"), RangeError);
  }
});

test("the year lists can't change at run time", () => {
  for (const list of [YEARS, MICROCOSM_YEARS]) {
    assert.ok(Object.isFrozen(list));
    assert.throws(() => list.push(2026), TypeError);
  }
  assert.ok(Object.isFrozen(BUNDLE_YEARS));
  assert.deepEqual(Object.keys(BUNDLE_YEARS), ["cps", "microcosm"]);
});

test("loadBundleYears reports an unlisted year as a failed download", async () => {
  const requested = [];
  const loaded = {};
  const failed = {};
  // App.jsx builds each fetch from bundleUrl inside fetchYear.
  await loadBundleYears(
    [2025, 2026, 2024],
    (year) => {
      const url = bundleUrl("/", "cps", year, "v1");
      requested.push(url);
      return { year };
    },
    {
      onLoaded: (year, bundle) => {
        loaded[year] = bundle;
      },
      onFailed: (year, err) => {
        failed[year] = err.message;
      },
    },
  );
  assert.deepEqual(requested, [
    "/data/units_2025.json.gz?v=v1",
    "/data/units_2024.json.gz?v=v1",
  ]);
  assert.deepEqual(Object.keys(loaded), ["2024", "2025"]);
  assert.deepEqual(failed, { 2026: "No cps bundle for 2026" });
});

// A tripwire for the fetch lines App.jsx had before bundleUrl, which a merge
// could bring back. It reads text, so it catches a data/units_ path written
// as one string; bundleUrl's own check is what refuses an unlisted year.
const BUNDLE_PATH = /data\/units_/;
const SOURCE = /\.(?:[cm]?js|jsx|[cm]?ts|tsx)$/;
const TEST_FILE = /\.test\.(?:[cm]?js|jsx|[cm]?ts|tsx)$/;

test("only bundleUrl builds microdata bundle URLs", () => {
  for (const old of [
    "`${base}data/units_${yr}.json.gz?v=${DATA_VERSION}`,",
    "`${base}data/units_microcosm_${yr}.json.gz?v=${DATA_VERSION}`,",
  ]) {
    assert.match(old, BUNDLE_PATH);
  }
  const src = fileURLToPath(new URL("..", import.meta.url));
  const found = [];
  const entries = readdirSync(src, { recursive: true, withFileTypes: true });
  for (const entry of entries) {
    const { name } = entry;
    if (!entry.isFile() || !SOURCE.test(name) || TEST_FILE.test(name)) {
      continue;
    }
    const path = join(entry.parentPath, entry.name);
    if (BUNDLE_PATH.test(readFileSync(path, "utf8"))) {
      found.push(relative(src, path));
    }
  }
  assert.deepEqual(found, []);
});
