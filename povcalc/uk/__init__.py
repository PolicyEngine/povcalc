"""povcalc.uk: composable UK poverty measurement on Microcosm UK bundles.

Imported as ``povcalc.uk``; ``import povcalc`` does not import it. The UK
package imports nothing from the US modules.

The grammar (:mod:`povcalc.uk.spec`) and the engine
(:mod:`povcalc.uk.engine`) load eagerly. Names from the bundle, reference,
decomposition and export modules load on first access, so the package
imports whichever of those modules are present.
"""

from __future__ import annotations

from importlib import import_module
from typing import Any

from .engine import (
    compute_uk_resources,
    compute_uk_thresholds,
    evaluate_uk_inflation_index_sweep,
    evaluate_uk_measure,
    weighted_median,
)
from .spec import UK_BUNDLE_YEARS, UK_PRESETS, UKPovertyMeasure

#: Lazily imported names and the submodule that defines each.
_LAZY = {
    "load_uk_bundle": "bundle",
    "validate_uk_bundle": "bundle",
    "verify_uk_bundle_identities": "bundle",
    "load_uk_reference": "reference",
    "compute_bhc_to_ahc_bridge": "decompose",
    "compute_shapley_hbai_to_smc": "decompose",
    "compute_tax_benefit_waterfall": "decompose",
    "compute_uk_marginal_element_effects": "decompose",
    "compute_uk_trend_divergence": "decompose",
    "generate_uk_python_snippet": "export",
    "generate_uk_stata_do": "export",
}

__all__ = [
    "UKPovertyMeasure",
    "UK_BUNDLE_YEARS",
    "UK_PRESETS",
    "compute_bhc_to_ahc_bridge",
    "compute_shapley_hbai_to_smc",
    "compute_tax_benefit_waterfall",
    "compute_uk_marginal_element_effects",
    "compute_uk_resources",
    "compute_uk_thresholds",
    "compute_uk_trend_divergence",
    "evaluate_uk_inflation_index_sweep",
    "evaluate_uk_measure",
    "generate_uk_python_snippet",
    "generate_uk_stata_do",
    "load_uk_bundle",
    "load_uk_reference",
    "validate_uk_bundle",
    "verify_uk_bundle_identities",
    "weighted_median",
]


def __getattr__(name: str) -> Any:
    module = _LAZY.get(name)
    if module is None:
        raise AttributeError(f"module 'povcalc.uk' has no attribute {name!r}")
    value = getattr(import_module(f"{__name__}.{module}"), name)
    globals()[name] = value
    return value


def __dir__() -> list[str]:
    return sorted(set(globals()) | set(_LAZY))
