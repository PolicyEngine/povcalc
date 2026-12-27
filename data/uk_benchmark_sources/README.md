# UK benchmark sources

Pinned copies of the published files that `build_uk_reference_data.py` in this
folder transcribes into `povcalc/uk/data/`. The script checks each file against
the SHA-256 below before reading it, and `tests/uk/test_uk_reference.py` checks
that this list, the files and the transcribed JSON agree. Four files are the
exception: the two UK Data Service workbooks and two legislation XMLs are
pinned here by URL and hash only, not committed (see below). No microdata is
used: the UK Data Service files are the published documentation workbooks of
SN 5828, not the licensed dataset.

## UK Data Service files are not redistributed

The two `ukds_sn5828/*.xlsx` workbooks are not committed to this repository:
the [UK Data Service terms](https://ukdataservice.ac.uk/terms-and-conditions/)
require permission to redistribute them, so `.gitignore` excludes them. To
check or rebuild the files they feed (`hbai_medians_and_lines.json` and
`inflation_indices.json` in `povcalc/uk/data/`), download them into
`data/uk_benchmark_sources/ukds_sn5828/` and verify the SHA-256:

```
mkdir -p data/uk_benchmark_sources/ukds_sn5828
cd data/uk_benchmark_sources/ukds_sn5828
curl -fLO https://doc.ukdataservice.ac.uk/doc/5828/mrdoc/excel/5828_hbai_2425_harmonised_dataset_variables_guide.xlsx
curl -fLO https://doc.ukdataservice.ac.uk/doc/5828/mrdoc/excel/5828_hbai_2425_harmonised_dataset_net_absolute_median_household_income_over_time.xlsx
shasum -a 256 *.xlsx
```

Expected SHA-256 (also listed under each file below):

- `5828_hbai_2425_harmonised_dataset_variables_guide.xlsx`: `9b00f770689254e5db876bfafef49219460057123da622f1c27b436b22bd5da6`
- `5828_hbai_2425_harmonised_dataset_net_absolute_median_household_income_over_time.xlsx`: `234bc7866fb4ce74facc7d55c482fb658bb358a2603739bdbb1c113070661d69`

Without them, `--check` and the tests skip those two outputs (and their pins)
with a message, a rebuild leaves the two outputs unchanged, and every other
file is still checked. A missing copy of any other pinned file is an error.

## Legislation files not committed

`legislation/ukpga_2010_9_current.xml` and `legislation/asp_2017_6_current.xml`
are not committed either. They are Crown copyright under the Open Government
Licence, but their legislation.gov.uk commentary IDs (`key-` followed by 32
hex digits) match a Mailgun API key pattern, so GitHub secret scanning rejects
them. They feed `statutory_targets.json`. Fetch them from legislation.gov.uk:

```
cd data/uk_benchmark_sources/legislation
curl -fL -o ukpga_2010_9_current.xml https://www.legislation.gov.uk/ukpga/2010/9/data.xml
curl -fL -o asp_2017_6_current.xml https://www.legislation.gov.uk/asp/2017/6/data.xml
shasum -a 256 ukpga_2010_9_current.xml asp_2017_6_current.xml
```

Expected SHA-256 (also listed under each file below):

- `ukpga_2010_9_current.xml`: `28cae34a8cf4e59228f8f49991149d2fee73fe53df431877d2c10e0e617fb6f4`
- `asp_2017_6_current.xml`: `3fc57bb6afd0ce4279115a627ad167cb7a7d0b105de7d3f55444c2c74e74a430`

These are the latest revised texts as retrieved on 2026-12-13, so a later
revision on legislation.gov.uk may not match the hash; if it does not, the
pinned text has changed and the transcription needs review. Without them,
`--check` and the tests skip `statutory_targets.json` (and the two pins) with a
message, and a rebuild leaves it unchanged.

To rebuild or check the transcribed files:

```
python -I data/uk_benchmark_sources/build_uk_reference_data.py
python -I data/uk_benchmark_sources/build_uk_reference_data.py --check
```

## Files

### `hbai_fye2025/summary-hbai-1994-95-2024-25-tables.ods`

- Title: DWP, Households Below Average Income: an analysis of the UK income distribution, FYE 1995 to FYE 2025, data tables (March 2026), summary tables
- Source: <https://assets.publishing.service.gov.uk/media/69c2902a7e02b81c0d1c7762/hbai-data_tables-2025.zip>
- SHA-256: `52444df217aa299b48d23efa5a9b7c7172d9b02cf8264fd9a0153fdba86a5a53`

### `hbai_fye2025/income-values-and-inequality-measures-hbai-1994-95-2024-25-tables.ods`

- Title: DWP, Households Below Average Income: an analysis of the UK income distribution, FYE 1995 to FYE 2025, data tables (March 2026), income values and inequality measures
- Source: <https://assets.publishing.service.gov.uk/media/69c2902a7e02b81c0d1c7762/hbai-data_tables-2025.zip>
- SHA-256: `c52b86356fe9c415a04582a5a47518a27cec0ef03ef8a5e2dab4b345be5ab16d`

### `hbai_fye2025/population-hbai-detailed-breakdown-2024-25-tables.ods`

- Title: DWP, Households Below Average Income: an analysis of the UK income distribution, FYE 1995 to FYE 2025, data tables (March 2026), population detailed breakdown
- Source: <https://assets.publishing.service.gov.uk/media/69c2902a7e02b81c0d1c7762/hbai-data_tables-2025.zip>
- SHA-256: `b1a30753e79543496007fa588c2968b30ee817c9f079a1e9680c54ce0ca95047`

### `hbai_fye2025/children-hbai-detailed-breakdown-2024-25-tables.ods`

- Title: DWP, Households Below Average Income: an analysis of the UK income distribution, FYE 1995 to FYE 2025, data tables (March 2026), children detailed breakdown
- Source: <https://assets.publishing.service.gov.uk/media/69c2902a7e02b81c0d1c7762/hbai-data_tables-2025.zip>
- SHA-256: `5360d41df0e13aa66e6b540b8d54d5862d04fc2d741b1c05eeb70ff7163458e5`

### `ukds_sn5828/5828_hbai_2425_harmonised_dataset_variables_guide.xlsx`

- Title: DWP, HBAI harmonised dataset FYE 2025 variables guide (UK Data Service SN 5828), Deflators sheet
- Source: <https://doc.ukdataservice.ac.uk/doc/5828/mrdoc/excel/5828_hbai_2425_harmonised_dataset_variables_guide.xlsx> (not redistributed here; download it)
- SHA-256: `9b00f770689254e5db876bfafef49219460057123da622f1c27b436b22bd5da6`

### `ukds_sn5828/5828_hbai_2425_harmonised_dataset_net_absolute_median_household_income_over_time.xlsx`

- Title: DWP, HBAI harmonised dataset (UK Data Service SN 5828), net absolute median household income values over time
- Source: <https://doc.ukdataservice.ac.uk/doc/5828/mrdoc/excel/5828_hbai_2425_harmonised_dataset_net_absolute_median_household_income_over_time.xlsx> (not redistributed here; download it)
- SHA-256: `234bc7866fb4ce74facc7d55c482fb658bb358a2603739bdbb1c113070661d69`

### `ons/d7bt.csv`

- Title: ONS series D7BT (MM23), CPI index 00: all items, 2015=100
- Series: D7BT
- Source: <https://www.ons.gov.uk/generator?format=csv&uri=/economy/inflationandpriceindices/timeseries/d7bt/mm23>
- SHA-256: `fe1d758dfed5205f458062a27097983e266989c8a2d262642b80c4e827a3bfab`

### `ons/l522.csv`

- Title: ONS series L522 (MM23), CPIH index 00: all items, 2015=100
- Series: L522
- Source: <https://www.ons.gov.uk/generator?format=csv&uri=/economy/inflationandpriceindices/timeseries/l522/mm23>
- SHA-256: `9d251036cc9f58b8e867dcc12a137c28dce1b3d27df0b5204331d931b6e25ce5`

### `ons/chaw.csv`

- Title: ONS series CHAW (MM23), RPI all items index, Jan 1987=100
- Series: CHAW
- Source: <https://www.ons.gov.uk/generator?format=csv&uri=/economy/inflationandpriceindices/timeseries/chaw/mm23>
- SHA-256: `4df04c33271b81da8b7271ccbd063cddce7a0148cf5fdea17d5692ee9c540340`

### `ons/kab9.csv`

- Title: ONS series KAB9 (EMP), average weekly earnings, whole economy level, seasonally adjusted total pay excluding arrears
- Series: KAB9
- Source: <https://www.ons.gov.uk/generator?format=csv&uri=/employmentandlabourmarket/peopleinwork/earningsandworkinghours/timeseries/kab9/emp>
- SHA-256: `6794d995870831cf308285c5060771a6667b86020b12c87603319e9e8b5a31dd`

### `legislation/ukpga_2010_9_enacted.xml`

- Title: Child Poverty Act 2010 (c. 9), as enacted
- Source: <https://www.legislation.gov.uk/ukpga/2010/9/enacted>
- SHA-256: `e9bad35d8250b0da557cafdd0429229b824f4a51bca6275d3bf428d2f8b0c1f2`

### `legislation/uksi_2014_3232_made.xml`

- Title: Child Poverty Act 2010 (Persistent Poverty Target) Regulations 2014 (SI 2014/3232), as made
- Source: <https://www.legislation.gov.uk/uksi/2014/3232/made>
- SHA-256: `dc7d089ae26561f5cf06f8430a5562ef1adc7a2a9879f7be1f0790549902f80b`

### `legislation/ukpga_2010_9_current.xml`

- Title: Life Chances Act 2010 (c. 9), latest available text
- Source: <https://www.legislation.gov.uk/ukpga/2010/9> (not committed here; download `https://www.legislation.gov.uk/ukpga/2010/9/data.xml`)
- SHA-256: `28cae34a8cf4e59228f8f49991149d2fee73fe53df431877d2c10e0e617fb6f4`

### `legislation/ukpga_2016_7_section_7_enacted.xml`

- Title: Welfare Reform and Work Act 2016 (c. 7), section 7
- Source: <https://www.legislation.gov.uk/ukpga/2016/7/section/7/enacted>
- SHA-256: `fb24101297dfdc4996f910f52c53d0635e26836edee37ef5455fc40877238fb4`

### `legislation/asp_2017_6_current.xml`

- Title: Child Poverty (Scotland) Act 2017 (asp 6), latest text
- Source: <https://www.legislation.gov.uk/asp/2017/6> (not committed here; download `https://www.legislation.gov.uk/asp/2017/6/data.xml`)
- SHA-256: `3fc57bb6afd0ce4279115a627ad167cb7a7d0b105de7d3f55444c2c74e74a430`
