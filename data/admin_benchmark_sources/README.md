# Administrative benchmark sources

Copies of the sources whose publishers replace them in place. `scripts/build_admin_benchmarks.py` reads these files, checks each against the SHA-256 pinned in its `SOURCES` table, and builds Table 7 from them, so a rebuild does not depend on what the publisher serves that day.

| File | Publisher URL | Notes |
|---|---|---|
| `wisummary-11.xlsx` | https://www.fns.usda.gov/sites/default/files/resource-files/wisummary-11.xlsx | USDA Food and Nutrition Administration (formerly FNS), WIC Program Participation and Costs, data as of November 13, 2026 |
| `24wicfood-costs-11.xlsx` | https://www.fns.usda.gov/sites/default/files/resource-files/24wicfood-costs-11.xlsx | USDA Food and Nutrition Administration (formerly FNS), WIC food cost by state agency, data as of November 13, 2026 |
| `cncost-11.xlsx` | https://www.fns.usda.gov/sites/default/files/resource-files/cncost-11.xlsx | USDA Food and Nutrition Administration (formerly FNS), Federal Cost of School Food Programs, data as of November 13, 2026 |
| `36slmonthly-11.xlsx` | https://www.fns.usda.gov/sites/default/files/resource-files/36slmonthly-11.xlsx | USDA Food and Nutrition Administration (formerly FNS), National School Lunch Program, data as of November 13, 2026 |
| `irs_eitc_statistics_passage.txt` | https://www.irs.gov/credits-deductions/individuals/earned-income-tax-credit/earned-income-tax-credit-statistics | The passage of the IRS page the builder parses, as `passage_eitc_stats` extracts it |

The workbooks are the publishers' files byte for byte, downloaded 9 December 2026. The passage file holds the extracted passage plus one trailing newline; its pin covers the passage without that newline, and `.gitattributes` keeps it LF. These are U.S. government works.

`python scripts/build_admin_benchmarks.py --check --live` rebuilds from the publishers' current files instead, downloading them fresh even with `--cache`. The weekly job in `.github/workflows/benchmarks.yml` runs it. It fails if a source cannot be read or parsed, or if any value in the rebuilt benchmark files changes, whether or not Table 7 prints it. It only warns when a publisher replaced a file but the rebuilt files are identical. To update a source, replace its file here, update its pin, rebuild, and review the changed figures in the paper.
