// Which country's workbench the page shows, and how to move between them.
// The country is URL state: ``?country=uk`` opens the UK workbench and any
// other URL (no parameter, or an unknown value) opens the US App exactly as
// before, so every existing US link keeps working. Switching saves the
// current query under the country being left and restores the last query
// of the country being opened, through a full navigation: the two apps
// share no React state.

export const COUNTRIES = Object.freeze(["us", "uk"]);
export const COUNTRY_LABELS = Object.freeze({
  us: "United States",
  uk: "United Kingdom",
});
const STORAGE_PREFIX = "povcalc:lastQuery:";

/** "uk" when the query's ``country`` parameter is ``uk``, else "us". */
export function countryFromSearch(search) {
  let params;
  try {
    params = new URLSearchParams(search || "");
  } catch {
    return "us";
  }
  const value = (params.get("country") || "").trim().toLowerCase();
  return value === "uk" ? "uk" : "us";
}

/** The sessionStorage key holding a country's last query string. */
export function lastQueryKey(country) {
  return `${STORAGE_PREFIX}${country}`;
}

// Storage can be missing (SSR, tests) or throw (Safari private browsing,
// blocked cookies); the switch then works without restoring a query.
function safeGet(storage, key) {
  try {
    return storage?.getItem(key) ?? null;
  } catch {
    return null;
  }
}

function safeSet(storage, key, value) {
  try {
    storage?.setItem(key, value);
  } catch {
    // Nothing to restore next time; the switch still navigates.
  }
}

function defaultStorage() {
  try {
    return typeof sessionStorage === "undefined" ? null : sessionStorage;
  } catch {
    return null;
  }
}

/** Saves ``search`` as ``country``'s last query. */
export function saveLastQuery(country, search, storage = defaultStorage()) {
  safeSet(storage, lastQueryKey(country), search || "");
}

/** ``country``'s saved query, or null. */
export function readLastQuery(country, storage = defaultStorage()) {
  return safeGet(storage, lastQueryKey(country));
}

function normalise(search) {
  if (!search) return "";
  return search.startsWith("?") ? search : `?${search}`;
}

// A saved query is restored only when it opens the country it was saved
// for: the UK URL always carries country=uk and the US URL never does.
function queryFor(country, saved) {
  const query = normalise(saved);
  if (country === "uk") {
    return countryFromSearch(query) === "uk" ? query : "?country=uk";
  }
  if (!query || countryFromSearch(query) === "uk") return "";
  const params = new URLSearchParams(query);
  if (params.has("country")) {
    params.delete("country");
    const rest = params.toString();
    return rest ? `?${rest}` : "";
  }
  return query;
}

/**
 * The URL that opens ``country`` from ``location`` ({pathname, search,
 * hash}). Saves the current query under the country being left. Returns
 * null when ``location`` already shows ``country``.
 */
export function switchCountryUrl(
  location,
  country,
  storage = defaultStorage(),
) {
  const target = country === "uk" ? "uk" : "us";
  const search = location?.search || "";
  const current = countryFromSearch(search);
  if (current === target) return null;
  saveLastQuery(current, search, storage);
  const pathname = location?.pathname || "/";
  return `${pathname}${queryFor(target, readLastQuery(target, storage))}`;
}

/** Navigates the window to ``country`` (a full page load). */
export function navigateToCountry(
  country,
  win = typeof window === "undefined" ? null : window,
  storage = defaultStorage(),
) {
  if (!win) return null;
  const url = switchCountryUrl(win.location, country, storage);
  if (url) win.location.assign(url);
  return url;
}
