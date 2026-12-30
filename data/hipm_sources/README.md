# Health benchmark inputs

These files let us rebuild local silver plan prices for 2018 through 2025
without downloading anything or reading survey records. They also document
the health policy schedules used with these prices in the Explorer. Only
Microcosm keeps the older benchmarks.

## Where the files came from

The audit fetched the public files on December 24, 2026. `SHA256SUMS` records
the SHA-256 of each of the 277 compressed files here. The original downloads
of the first 276 were discarded before anyone recorded their checksums.

| File | Source and contents |
| --- | --- |
| `ffm/plans*.csv.gz`, `ffm/rate*.csv.gz` | The audit's reduced extracts of CMS's Exchange Public Use Files for HealthCare.gov states. The plan attributes and rates came from `https://download.cms.gov/marketplace-puf/YEAR/plan-attributes-puf.zip` and `rate-puf.zip` in the same directory. |
| `sbe/plans*.csv.gz`, `sbe/rate*.csv.gz` | The audit's reduced extracts of the State-based Exchange public use files, which CMS publishes from insurers' filings in the SERFF system. The state and year in each filename identify the download in the list below. |
| `dl/sbe_list.txt.gz` | The audit's list of states, years and CMS download links for state exchanges. |
| `dl/gra_raw.csv.gz` | Tables from the CMS geographic rating area pages for each state. They give county names or the first three digits of ZIP codes. |
| `dl/federal_county_areas.csv.gz` | Each county's rating area in the HealthCare.gov states, from the individual medical plan lists ("QHP Landscape") that CMS publishes for each year on data.healthcare.gov, fetched on December 26, 2026. Kalawao County, Hawaii is missing from the 2018 and 2019 lists. Columns: county FIPS code, area, first year, last year. |
| `dl/dd/county.txt.gz` | Census Bureau national county code file with state abbreviations, state and county FIPS codes, county names and class codes. |
| `dl/dd/l13.csv.gz`, `l18.csv.gz`, `l23.csv.gz` | Census Bureau List 1 of core based statistical areas (CBSAs). The Office of Management and Budget defined these areas in February 2013, September 2018 and July 2023. |

The four scripts in `code/` are the original reduction scripts, kept for
reference. `attr.py` and `sbe.py` selected individual silver medical plans
sold on the exchange, using variant 01. `rate.py` and `parserate.py` are two
ways the audit read the federal rate files. The state script also read rates.
The scripts took plan IDs, prices, limits and related plan fields from the
full releases. Some also processed service areas. We omit those files because
selection takes place across each whole rating area.

The remaining inputs were prepared on December 25, 2026.

- `areas.csv` holds the first four columns of the reviewed
  `benchmark_prices.csv`. They identify 4,975 priced areas by year, level,
  state FIPS and local code. The 2025 Connecticut part of CBSA 47930 has no
  matching county price and uses the state price. It has no row here.
- `rating_area_fixes.json` records the audit's county name matches and the
  counties whose area the CMS pages don't settle, with a source for each.
  CMS divides Massachusetts and Los Angeles County by ZIP code. We give each
  of those counties the area where the largest share of its residents live.
- `schedules.json` gives a source for each block of policy values and for
  the survey-weighted monthly price at age 40. The three individual limits
  in `csr` correspond to the two income cutoffs in `rules.csr_pct` and the
  full legal limit.

## Terms and limits

The reduced files are ours, not CMS data: CMS isn't responsible for them. Its
[user agreement](http://www.cms.gov/CCIIO/Resources/Data-Resources/marketplace-puf.html)
asks for this citation: Centers for Medicare & Medicaid Services, Health
Insurance Exchange Public Use Files (Plan Attributes PUF and Rate PUF), plan
years 2018 to 2025.

HealthCare.gov's plan lists give each county's rating area for each year in the
states that used it, except Kalawao County, Hawaii in 2018 and 2019. For that
county and for states with their own exchange, the areas come from
the current CMS pages, with the changes in `rating_area_fixes.json`. A state
exchange that moved a county during these years without a change in its number
of areas could escape us.

## Rebuild and check

Run these commands from the repository root with the project environment.

```sh
python scripts/build_hipm_benchmarks.py
python scripts/build_hipm_benchmarks.py --check
```

Both commands verify the compressed inputs. The first writes
`povcalc/data/hipm_area_prices.json` and `povcalc/data/hipm_benchmarks.json`.
The second compares both files byte for byte without writing. Keep the
existing benchmark file in place. The script copies its original fields
listed in `carried_over`, including the old state averages and age curves,
which these inputs cannot reproduce. `--check` therefore doesn't verify those
fields. The script copies the recorded `aca_silver_40_monthly_index` from
`schedules.json` to each year’s `aca_silver_40_monthly` without opening
any survey files.

To verify the index independently, run one income year at a time. For example,
the following command uses the 2025 CPS ASEC ZIP for income year 2024 in
the usual povcalc cache. Set `POVCALC_CPS_CACHE` to use another cache.

```sh
python scripts/build_hipm_benchmarks.py --index 2024
```

This checks the public area codes and compares the weighted mean with the
recorded price to the cent. It does not download or write survey data.

Each rating area gets the second cheapest distinct plan by age-40 price
(or the only plan). New York and Vermont use the single-adult price. Each
county gets its area's benchmark. A state or its part of a CBSA gets the
highest county price. We try the oldest CBSA list
first. The first output column, `age21_monthly`, is the age-40 price divided by
1.278, the federal age factor for 40, in every state except New York and
Vermont. States with their own age curve therefore have a different actual
price at 21. The same plan's annual limits for one person and for the family
follow. The family amount comes from the figure marked "per group".
