"""Estimate the Census housing cap from public-use SPM unit inputs."""

import numpy as np

from .reference import (
    census_geoadj_housing_shares,
    load_ce_components,
    load_spm_base_thresholds,
    recover_acs_rent_index,
)

TENURE_CODE_TO_KEY = {
    1: "owner_with_mortgage",
    2: "owner_without_mortgage",
    3: "renter",
}


def _tenant_payment(cash, children, head_age, medical):
    """Approximate Census's payment with inputs in both CPS engines."""
    cap = load_ce_components()["census_housing_cap"]
    gross = np.maximum(cash, 0)
    excess = np.maximum(0, medical - cap["medical_floor"] * gross)
    adjusted = (
        gross
        - children * cap["child_deduction"]
        - np.where(
            head_age >= cap["older_head_age"],
            cap["older_deduction"] + excess,
            0,
        )
    )
    return np.maximum(
        gross * cap["gross_fraction"], adjusted * cap["adjusted_fraction"]
    )


def census_housing_inputs(df, corrected=False):
    """Return each source SPM unit's local housing need and tenant payment."""
    year = df["reference_year"].iat[0]
    if corrected:
        row = load_ce_components()["years"][str(year)]
        shares = {
            k: np.floor(v * 1000 + 0.5) / 1000
            for k, v in row["housing_share_of_threshold"].items()
        }
        bases = {
            t: row["published_bls_thresholds_082"][k]
            for t, k in TENURE_CODE_TO_KEY.items()
        }
    else:
        shares = census_geoadj_housing_shares(year)
        bases = load_spm_base_thresholds()[year]
    tenure = df["SPM_TENMORTSTATUS"]
    national = tenure.map(
        {t: bases[t] * shares[k] for t, k in TENURE_CODE_TO_KEY.items()}
    ).to_numpy()
    rent = recover_acs_rent_index(df["SPM_GEOADJ"], tenure, year)
    original = national * (df["SPM_EQUIVSCALE"].to_numpy() * rent)
    payment = _tenant_payment(
        df["rec_spm_totval"].to_numpy(),
        df["SPM_NUMKIDS"].to_numpy(),
        df["SPM_HAGE"].to_numpy(),
        df["SPM_MEDXPNS"].to_numpy(),
    )
    return original, payment
