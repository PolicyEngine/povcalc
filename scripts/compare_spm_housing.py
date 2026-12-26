"""Compare public-use subsidy assumptions with Census SEHSD-WP2026-17.

Run with uv run python -m scripts.compare_spm_housing. Use only verified,
cached CPS ASEC archives. Print aggregates for the 2019 changes in Table 2
and the corrected group and national rates in Tables 3 and 4.
"""

import zipfile

import numpy as np
import pandas as pd

from povcalc import PRESETS, load_asec_microdata
from povcalc.asec import default_asec_zip_path, find_zip_member
from povcalc.engine import (
    TENURE_CODE_TO_KEY,
    _component_basket_2a2c,
    compute_resources,
    compute_thresholds,
)
from povcalc.housing import _tenant_payment
from povcalc.reference import (
    census_geoadj_housing_shares,
    load_ce_components,
    load_spm_base_thresholds,
    recover_acs_rent_index,
)


def table_2(df):
    """Masks and Census's printed differences in pp (Z rounds to zero).

    https://www2.census.gov/library/working-papers/2026/demo/sehsd-wp2026-17.pdf
    https://www2.census.gov/programs-surveys/cps/datasets/2020/march/ASEC2020ddl_pub_full.pdf
    """
    year = int(df.reference_year.iat[0])
    yy = (year + 1) % 100
    with zipfile.ZipFile(default_asec_zip_path(year)) as archive:
        with archive.open(find_zip_member(archive, f"pppub{yy}.csv")) as f:
            people = pd.read_csv(
                f,
                usecols=[
                    "PH_SEQ",
                    "P_SEQ",
                    "SPM_FAMTYPE",
                    "PRCITSHP",
                    "A_HGA",
                    "WEXP",
                    "PRDISFLG",
                ],
            )
        with archive.open(find_zip_member(archive, f"hhpub{yy}.csv")) as f:
            households = pd.read_csv(f, usecols=["H_SEQ", "GEREG", "GTCBSAST"])
    df = df.join(
        people.set_index(["PH_SEQ", "P_SEQ"]),
        on=["PH_SEQ", "P_SEQ"],
        validate="1:1",
    )
    df = df.join(households.set_index("H_SEQ"), on="PH_SEQ", validate="m:1")
    assert df[["SPM_FAMTYPE", "GEREG"]].notna().all().all()
    # Note 3 counts each race alone regardless of Hispanic origin. Only the
    # separate non-Hispanic White row uses povcalc's exclusive race groups.
    race = df.PRDTRACE
    assert race.between(1, 26).all()
    # The work and disability sections repeat the 18–64 total. Score it once.
    working_age = df.A_AGE.between(18, 64)
    older = df.A_AGE >= 25
    return {
        "All": (df.A_AGE >= 0, -0.1),
        "Male": (df.A_SEX == 1, -0.1),
        "Female": (df.A_SEX == 2, 0),
        "Under 18": (df.A_AGE < 18, -0.1),
        "18–64": (working_age, -0.1),
        "65+": (df.A_AGE >= 65, 0),
        "Married": (df.SPM_FAMTYPE == 1, -0.2),
        "Cohabiting": (df.SPM_FAMTYPE == 2, -0.1),
        "Female reference": (df.SPM_FAMTYPE == 3, 0.2),
        "Male reference": (df.SPM_FAMTYPE == 4, -0.3),
        "Unrelated": (df.SPM_FAMTYPE == 5, 0.4),
        "White alone": (race == 1, -0.1),
        "White non-Hispanic": (df.is_white_nh == 1, 0),
        "Black alone": (race == 2, 0.3),
        "Asian alone": (race == 4, -0.5),
        "AIAN alone": (race == 3, 0.8),
        "Multiple races": (race >= 6, 0.1),
        "Hispanic (any race)": (df.is_hispanic == 1, -0.4),
        "Native-born": (df.PRCITSHP.between(1, 3), 0),
        "Foreign-born": (df.PRCITSHP.between(4, 5), -0.5),
        "Naturalized": (df.PRCITSHP == 4, -0.4),
        "Noncitizen": (df.PRCITSHP == 5, -0.6),
        "25+": (older, -0.1),
        "No diploma": (older & df.A_HGA.between(31, 38), -0.1),
        "High school": (older & (df.A_HGA == 39), -0.1),
        "Some college": (older & df.A_HGA.between(40, 42), -0.1),
        "Bachelor’s+": (older & (df.A_HGA >= 43), -0.1),
        "Mortgage": (df.SPM_TENMORTSTATUS == 1, -0.1),
        "No mortgage or rent free": (df.SPM_TENMORTSTATUS == 2, -0.3),
        "Renters": (df.SPM_TENMORTSTATUS == 3, 0.1),
        "Metro": (df.GTMETSTA == 1, -0.2),
        "Principal city": (df.GTCBSAST == 1, -0.1),
        "Metro outside city": (df.GTCBSAST == 2, -0.2),
        "Nonmetro": (df.GTMETSTA == 2, 0.5),
        "Northeast": (df.GEREG == 1, -0.3),
        "Midwest": (df.GEREG == 2, 0.2),
        "South": (df.GEREG == 3, 0.1),
        "West": (df.GEREG == 4, -0.4),
        "Private insurance": (df.PRIV == 1, -0.2),
        "Public only": ((df.COV == 1) & (df.PRIV != 1), 0.2),
        "Uninsured": (df.COV != 1, -0.1),
        "Workers": (working_age & df.WEXP.between(1, 12), -0.2),
        "Full-time year-round": (working_age & (df.WEXP == 1), -0.2),
        "Other workers": (working_age & df.WEXP.between(2, 12), -0.1),
        "Nonworkers": (working_age & (df.WEXP == 13), 0.1),
        "Disability": (working_age & (df.PRDISFLG == 1), 0.6),
        "No disability": (working_age & (df.PRDISFLG == 2), -0.2),
    }


# Table 3, pp. 9-10, in the same order as Table 2. Count ages 18-64 once.
TABLE_3 = {
    2023: (
        12.7,
        12.3,
        13.2,
        13.5,
        12.1,
        14.0,
        7.9,
        13.1,
        23.6,
        14.9,
        22.4,
        11.5,
        8.7,
        18.3,
        13.5,
        18.8,
        13.1,
        20.6,
        11.2,
        21.1,
        15.2,
        26.6,
        11.9,
        30.5,
        15.9,
        10.6,
        5.8,
        5.7,
        11.3,
        23.6,
        12.9,
        16.1,
        11.0,
        11.8,
        11.8,
        9.8,
        13.5,
        14.8,
        5.9,
        25.4,
        25.8,
        6.9,
        4.0,
        14.6,
        30.9,
        22.6,
        11.2,
    ),
    2024: (
        13.0,
        12.3,
        13.6,
        13.4,
        12.2,
        15.1,
        7.7,
        12.9,
        24.7,
        16.1,
        22.7,
        11.5,
        8.8,
        20.6,
        12.1,
        19.9,
        13.6,
        20.3,
        11.6,
        20.3,
        15.8,
        24.6,
        12.3,
        30.4,
        16.5,
        11.2,
        6.1,
        6.1,
        11.9,
        23.1,
        13.1,
        16.3,
        11.3,
        12.1,
        12.5,
        9.4,
        14.0,
        14.6,
        6.1,
        26.2,
        26.5,
        7.0,
        4.1,
        14.9,
        30.9,
        22.6,
        11.3,
    ),
}


def compare(year):
    df = load_asec_microdata(year)
    spec = PRESETS["spm_consistent_2026"]
    resources = compute_resources(df, PRESETS["spm"])
    original = resources < df.SPM_POVTHRESHOLD.to_numpy()
    corrected = compute_thresholds(df, spec)[0]
    revised = (
        df.SPM_RESOURCES
        - df.SPM_CAPHOUSESUB
        + df.corrected_housing_subsidy
        + df.corrected_other_resources
    ).to_numpy()
    np.testing.assert_array_equal(corrected, df.corrected_spm_threshold)
    np.testing.assert_allclose(
        compute_resources(df, spec), revised, rtol=0, atol=1e-8
    )
    tenure = df.SPM_TENMORTSTATUS
    rent = recover_acs_rent_index(df.SPM_GEOADJ, tenure, year)
    scale = df.SPM_EQUIVSCALE.to_numpy() * rent
    shares = census_geoadj_housing_shares(year)
    bases = load_spm_base_thresholds()[year]
    old = (
        tenure.map(
            {t: bases[t] * shares[k] for t, k in TENURE_CODE_TO_KEY.items()}
        ).to_numpy()
        * scale
    )
    # Reproduce the earlier estimates A-D with unrounded housing shares.
    basket = _component_basket_2a2c(year, spec)
    total = tenure.map(basket["total_by_tenure"]).to_numpy()
    housing = total - basket["non_housing_4p"]
    share = housing / total
    threshold = np.round(
        total * df.SPM_EQUIVSCALE.to_numpy() * (share * rent + (1 - share))
    )
    new = housing * scale
    benefit = df.SPM_CAPHOUSESUB.to_numpy()
    payment = _tenant_payment(
        df.rec_spm_totval.to_numpy(),
        df.SPM_NUMKIDS.to_numpy(),
        df.SPM_HAGE.to_numpy(),
        df.SPM_MEDXPNS.to_numpy(),
    )
    full = np.minimum(np.maximum(benefit, 0), np.maximum(old - new, 0))
    bound = np.where(benefit + payment >= old, full, 0)
    recapped = np.minimum(full, np.maximum(benefit + payment - new, 0))
    unit = ~df.SPM_ID.duplicated().to_numpy() & (benefit > 0)
    print(
        year,
        "positive / cut at old cap / cut at new cap only",
        unit.sum(),
        (unit & (bound > 0)).sum(),
        (unit & (bound == 0) & (recapped > 0)).sum(),
    )
    flags = np.array(
        [
            resources < threshold,
            resources - full < threshold,
            resources - bound < threshold,
            resources - recapped < threshold,
            revised < corrected,
        ],
        dtype=float,
    )
    weight = df.weight.to_numpy()
    rates = flags @ weight / weight.sum() * 100
    published = np.average(original, weights=weight) * 100
    if year == 2019:
        # A close match supports the choice of payment proxy. It is not a
        # cutoff for classifying units or calculating any of the estimates.
        simple = load_ce_components()["census_housing_cap"][
            "adjusted_fraction"
        ] * np.maximum(df.rec_spm_totval.to_numpy(), 0)
        print(
            "Subsidy exceeds reconstructed housing need",
            (unit & (benefit > old)).sum(),
        )
        for label, proxy in [("Census proxy", payment), ("flat", simple)]:
            within = np.abs(old - benefit - proxy) <= 10
            print(
                label, "within $10 of implied payment", (unit & within).sum()
            )
    if year == 2019 or year in TABLE_3:
        print("|Group|Census|A|B|C|D|Extract|")
        print("|---|---:|---:|---:|---:|---:|---:|")
        differences = []
        groups = table_2(df)
        changes = flags - original if year == 2019 else flags
        targets = TABLE_3.get(year, [target for _, target in groups.values()])
        for (name, (mask, _)), target in zip(
            groups.items(), targets, strict=True
        ):
            w = weight * mask.to_numpy()
            change = changes @ w / w.sum() * 100
            differences.append(abs(change - target))
            print(
                f"|{name}|{target:+.1f}|"
                + "|".join(f"{v:+.2f}" for v in change)
                + "|"
            )
        print(
            len(groups),
            "groups, mean absolute gap (pp)",
            np.mean(differences, axis=0).round(4),
        )
    return published, rates


if __name__ == "__main__":
    print("A fixed subsidy, B full fall, C old cap only, D old and new caps")
    # SEHSD-WP2026-17 Table 4, corrected series for all people.
    census_rates = dict(enumerate((11.7, 9.1, 7.7, 12.1, 12.7, 13.0), 2019))
    results = {year: compare(year) for year in census_rates}
    print("|Year|Published CPS|A|B|C|D|Extract|Census corrected|")
    print("|---|---:|---:|---:|---:|---:|---:|---:|")
    errors = []
    for year, (published, rates) in results.items():
        target = census_rates[year]
        print(
            f"|{year}|{published:.4f}|"
            + "|".join(f"{v:.4f}" for v in rates)
            + f"|{target:.1f}|"
        )
        errors.append(abs(rates - target))
    print("Maximum absolute annual gap (pp)", np.max(errors, axis=0).round(4))
