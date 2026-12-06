"""povcalc: Composable US poverty measurement, verification, and decomposition."""

from .asec import (
    ASEC_RELEASES,
    MicrodataAudit,
    assemble_asec_microdata,
    load_asec_microdata,
    verify_microdata_identities,
)
from .decompose import (
    compute_marginal_element_effects,
    compute_opm_to_spm_bridge,
    compute_shapley_opm_to_spm,
    compute_trend_divergence,
)
from .engine import (
    compute_resources,
    compute_thresholds,
    evaluate_inflation_index_sweep,
    evaluate_measure,
)
from .export import (
    build_web_unit_bundle,
    generate_python_snippet,
    generate_stata_do,
    write_web_unit_bundle,
)
from .reference import (
    REFERENCE_YEARS,
    inflation_factor,
    load_ce_components,
    load_fpl_guidelines,
    load_inflation_indices,
    load_opm_threshold_matrices,
    load_ppm_benchmarks,
    load_spm_base_thresholds,
    lookup_fpl_guidelines,
    lookup_opm_thresholds,
)
from .spec import PRESETS, PovertyMeasure

__all__ = [
    "ASEC_RELEASES",
    "MicrodataAudit",
    "PRESETS",
    "PovertyMeasure",
    "REFERENCE_YEARS",
    "assemble_asec_microdata",
    "build_web_unit_bundle",
    "compute_marginal_element_effects",
    "compute_opm_to_spm_bridge",
    "compute_resources",
    "compute_shapley_opm_to_spm",
    "compute_thresholds",
    "compute_trend_divergence",
    "evaluate_inflation_index_sweep",
    "evaluate_measure",
    "generate_python_snippet",
    "generate_stata_do",
    "inflation_factor",
    "load_asec_microdata",
    "load_ce_components",
    "load_fpl_guidelines",
    "load_inflation_indices",
    "load_opm_threshold_matrices",
    "load_ppm_benchmarks",
    "load_spm_base_thresholds",
    "lookup_fpl_guidelines",
    "lookup_opm_thresholds",
    "verify_microdata_identities",
    "write_web_unit_bundle",
]
