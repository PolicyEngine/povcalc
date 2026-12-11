// Downloads microdata bundles year by year. A year that fails to download is
// reported, so the page can mark it unavailable and offer a retry instead of
// waiting for a bundle that will never arrive.
export async function loadBundleYears(
  years,
  fetchYear,
  { isCancelled = () => false, onStart, onLoaded, onFailed } = {},
) {
  for (const year of years) {
    if (isCancelled()) return;
    onStart?.(year);
    let bundle;
    try {
      bundle = await fetchYear(year);
    } catch (err) {
      if (!isCancelled()) onFailed?.(year, err);
      continue;
    }
    if (!isCancelled()) onLoaded?.(year, bundle);
  }
}

/** Whether a year's bundle is "ready", "failed" or still "loading". */
export function bundleState(year, bundles, errors) {
  if (bundles[year]) return "ready";
  if (errors[year]) return "failed";
  return "loading";
}
