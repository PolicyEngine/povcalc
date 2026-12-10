# Inflation index sources

Copies of published inflation index tables that PolicyEngine Chronicle does not yet hold. `scripts/build_bls_fcsuti_index.py` reads them, checks each against the SHA-256 pinned in the script, and writes the series into `povcalc/data/inflation_indices.json`, so a rebuild does not depend on what the publisher serves that day.

| File | Publisher URL | Notes |
|---|---|---|
| `bls_spm_chart_2025data_table.html` | https://www.bls.gov/pir/spm/spm_chart_2025data.htm | BLS Price and Index Number Research, Research Poverty Thresholds: the page's one table, "Year-over-Year Inflation Rate: All Items CPI-U, All Items C-CPI-U and FCSUti: 2002–2025 (2013=100)". Page last modified September 24, 2026. |

The table file holds the bytes of the page's `<table>` element exactly as served on 10 December 2026, from `<table` through `</table>`, with BLS's mixed line endings; `.gitattributes` keeps them unconverted. BLS refused a scripted request that sent only a browser User-Agent (HTTP 403) and served the page to one that sent a web browser's full set of request headers; two fetches that day returned identical pages (SHA-256 `0623cc2dbb1a7f81f9293e08a2466ecf133e15d34ca80c8cf928ebb6c2080fef` for the whole page). These are U.S. government works.

To update the series, replace the table file with the page's current table, update `SNAPSHOT_SHA256`, `RETRIEVED` and `PAGE_MODIFIED` in the script, run it, and review the changed rates in the paper's Table 4.
