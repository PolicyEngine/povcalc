import assert from "node:assert/strict";
import { test } from "node:test";

import {
  countryFromSearch,
  lastQueryKey,
  navigateToCountry,
  readLastQuery,
  saveLastQuery,
  switchCountryUrl,
} from "./country.js";

function memoryStorage(initial = {}) {
  const data = { ...initial };
  return {
    data,
    getItem: (k) => (k in data ? data[k] : null),
    setItem: (k, v) => {
      data[k] = String(v);
    },
  };
}

test("countryFromSearch reads only country=uk as the UK", () => {
  assert.equal(countryFromSearch(""), "us");
  assert.equal(countryFromSearch(undefined), "us");
  assert.equal(countryFromSearch("?preset=spm&year=2024"), "us");
  assert.equal(countryFromSearch("?country=uk"), "uk");
  assert.equal(countryFromSearch("country=UK"), "uk");
  assert.equal(countryFromSearch("?preset=x&country=uk"), "uk");
  // Unknown values fall back to the US app.
  assert.equal(countryFromSearch("?country=fr"), "us");
  assert.equal(countryFromSearch("?country="), "us");
  assert.equal(countryFromSearch("?country=us"), "us");
});

test("switching to the UK saves the US query and opens ?country=uk", () => {
  const storage = memoryStorage();
  const url = switchCountryUrl(
    { pathname: "/poverty/", search: "?preset=spm&year=2023" },
    "uk",
    storage,
  );
  assert.equal(url, "/poverty/?country=uk");
  assert.equal(storage.data[lastQueryKey("us")], "?preset=spm&year=2023");
});

test("switching back to the US restores its last query with no country", () => {
  const storage = memoryStorage({
    [lastQueryKey("us")]: "?preset=spm&year=2023",
  });
  const url = switchCountryUrl(
    { pathname: "/", search: "?country=uk&preset=hbai_relative_bhc" },
    "us",
    storage,
  );
  assert.equal(url, "/?preset=spm&year=2023");
  assert.ok(!url.includes("country"));
  assert.equal(
    storage.data[lastQueryKey("uk")],
    "?country=uk&preset=hbai_relative_bhc",
  );
});

test("a US URL never carries the country parameter", () => {
  const storage = memoryStorage();
  assert.equal(
    switchCountryUrl({ pathname: "/", search: "?country=uk" }, "us", storage),
    "/",
  );
  // A corrupted saved US query that names the UK is not restored.
  storage.setItem(lastQueryKey("us"), "?country=uk&year=2024");
  assert.equal(
    switchCountryUrl({ pathname: "/", search: "?country=uk" }, "us", storage),
    "/",
  );
  storage.setItem(lastQueryKey("us"), "?country=fr&year=2024");
  assert.equal(
    switchCountryUrl({ pathname: "/", search: "?country=uk" }, "us", storage),
    "/?year=2024",
  );
});

test("the UK's last query is restored only when it opens the UK", () => {
  const storage = memoryStorage({
    [lastQueryKey("uk")]: "?country=uk&preset=smc_style&tab=decompose",
  });
  assert.equal(
    switchCountryUrl({ pathname: "/", search: "" }, "uk", storage),
    "/?country=uk&preset=smc_style&tab=decompose",
  );
  storage.setItem(lastQueryKey("uk"), "?preset=spm");
  assert.equal(
    switchCountryUrl({ pathname: "/", search: "" }, "uk", storage),
    "/?country=uk",
  );
});

test("switching to the country already shown returns null", () => {
  const storage = memoryStorage();
  assert.equal(
    switchCountryUrl({ pathname: "/", search: "" }, "us", storage),
    null,
  );
  assert.equal(
    switchCountryUrl({ pathname: "/", search: "?country=uk" }, "uk", storage),
    null,
  );
  assert.deepEqual(storage.data, {});
});

test("storage that throws or is missing still switches", () => {
  const broken = {
    getItem() {
      throw new Error("blocked");
    },
    setItem() {
      throw new Error("blocked");
    },
  };
  assert.equal(
    switchCountryUrl({ pathname: "/", search: "?year=2024" }, "uk", broken),
    "/?country=uk",
  );
  assert.equal(
    switchCountryUrl({ pathname: "/", search: "?country=uk" }, "us", null),
    "/",
  );
  saveLastQuery("us", "?a=1", broken);
  assert.equal(readLastQuery("us", broken), null);
});

test("navigateToCountry assigns the switched URL", () => {
  const assigned = [];
  const win = {
    location: {
      pathname: "/",
      search: "?year=2022",
      assign: (u) => assigned.push(u),
    },
  };
  const storage = memoryStorage();
  assert.equal(navigateToCountry("uk", win, storage), "/?country=uk");
  assert.deepEqual(assigned, ["/?country=uk"]);
  assert.equal(navigateToCountry("us", win, storage), null);
  assert.equal(assigned.length, 1);
  assert.equal(navigateToCountry("uk", null, storage), null);
});
