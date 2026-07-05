"""Metric Resolver — formula registry, unit conversion, required inputs.

Defines a universal registry of metric definitions. Each definition specifies:
  - required_inputs: what raw facts are needed
  - formula: how to compute the derived metric
  - allowed_units: what units are valid for each input
  - unit_conversions: how to convert between unit families
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


@dataclass
class MetricDefinition:
    """Definition of a derivable metric."""
    name: str
    required_inputs: list[str]
    formula: str
    allowed_units: dict[str, list[str]] = field(default_factory=dict)
    output_unit_family: str = "mass"
    description: str = ""


# Universal metric registry — NOT hardcoded to any document
METRIC_REGISTRY: dict[str, MetricDefinition] = {
    "contained_amount": MetricDefinition(
        name="contained_amount",
        required_inputs=["base_quantity", "concentration"],
        formula="base_quantity * concentration / 100",
        allowed_units={
            "base_quantity": ["t", "kt", "Mt", "mln_t", "billion_t", "kg"],
            "concentration": ["%", "g/t", "ppm", "mg/kg"],
        },
        output_unit_family="mass",
        description="Amount of component contained in the base quantity (resource × grade)",
    ),
    "annual_flow": MetricDefinition(
        name="annual_flow",
        required_inputs=["annual_throughput", "concentration"],
        formula="annual_throughput * concentration / 100",
        allowed_units={
            "annual_throughput": ["t", "kt", "Mt", "mln_t", "billion_t", "kg"],
            "concentration": ["%", "g/t", "ppm", "mg/kg"],
        },
        output_unit_family="mass",
        description="Annual flow of component through processing (throughput × grade)",
    ),
    "ratio": MetricDefinition(
        name="ratio",
        required_inputs=["numerator", "denominator"],
        formula="numerator / denominator",
        allowed_units={},
        output_unit_family="dimensionless",
        description="Ratio of two values",
    ),
    "difference": MetricDefinition(
        name="difference",
        required_inputs=["value_a", "value_b"],
        formula="value_a - value_b",
        allowed_units={},
        output_unit_family="same_as_input",
        description="Difference between two values",
    ),
    "share": MetricDefinition(
        name="share",
        required_inputs=["part", "total"],
        formula="part / total * 100",
        allowed_units={},
        output_unit_family="percent",
        description="Share of part in total, as percentage",
    ),
    "total_cost": MetricDefinition(
        name="total_cost",
        required_inputs=["capex", "opex"],
        formula="capex + opex",
        allowed_units={
            "capex": ["USD", "RUB", "EUR", "mln_USD", "mln_RUB"],
            "opex": ["USD", "RUB", "EUR", "mln_USD", "mln_RUB"],
        },
        output_unit_family="currency",
        description="Total cost = CAPEX + OPEX",
    ),
    "removal_efficiency": MetricDefinition(
        name="removal_efficiency",
        required_inputs=["inlet_concentration", "outlet_concentration"],
        formula="(inlet_concentration - outlet_concentration) / inlet_concentration * 100",
        allowed_units={
            "inlet_concentration": ["mg/L", "g/L", "ppm", "%"],
            "outlet_concentration": ["mg/L", "g/L", "ppm", "%"],
        },
        output_unit_family="percent",
        description="Removal efficiency = (inlet - outlet) / inlet × 100",
    ),
}


# Unit conversion factors (to a base unit within each family)
_MASS_CONVERSIONS = {
    "kg": 1.0,
    "t": 1_000.0,
    "kt": 1_000_000.0,
    "Mt": 1_000_000_000.0,
    "mln_t": 1_000_000_000.0,  # million tonnes = Mt
    "billion_t": 1_000_000_000_000.0,
    "mln_t_": 1_000_000_000.0,
}

_CONCENTRATION_CONVERSIONS = {
    "%": 1.0,           # already in percent
    "g/t": 0.0001,      # g/t = 1g per 1000g = 0.0001 = 0.01%
    "ppm": 0.0001,      # ppm ≈ 0.0001%
    "mg/kg": 0.0001,    # mg/kg = ppm ≈ 0.0001%
}


def normalize_unit(value: float, unit: str, target_family: str = "mass") -> tuple[float, str]:
    """Normalize a value to the base unit of its family.

    Returns (normalized_value, normalized_unit).
    """
    unit = unit.strip().lower().replace(" ", "")

    if target_family == "mass":
        for u, factor in _MASS_CONVERSIONS.items():
            if unit == u.lower():
                return value * factor, "kg"
        # Try fuzzy match
        for u, factor in _MASS_CONVERSIONS.items():
            if u.lower() in unit or unit in u.lower():
                return value * factor, "kg"
        return value, unit

    if target_family == "concentration":
        for u, factor in _CONCENTRATION_CONVERSIONS.items():
            if unit == u.lower():
                return value * factor, "%"
        for u, factor in _CONCENTRATION_CONVERSIONS.items():
            if u.lower() in unit or unit in u.lower():
                return value * factor, "%"
        return value, unit

    return value, unit


def convert_concentration_to_percent(value: float, unit: str) -> float:
    """Convert any concentration unit to percent.

    % → value (already percent)
    g/t → value * 0.0001 (1 g/t = 0.0001 = 0.01%)
    ppm → value * 0.0001
    mg/kg → value * 0.0001
    """
    unit = unit.strip().lower()
    for u, factor in _CONCENTRATION_CONVERSIONS.items():
        if unit == u or u in unit or unit in u:
            return value * factor
    return value  # assume already percent


class MetricResolver:
    """Resolves which metrics are needed and how to compute them."""

    def __init__(self) -> None:
        self.registry = METRIC_REGISTRY

    def get_metric_definition(self, metric_name: str) -> MetricDefinition | None:
        """Get the definition for a metric."""
        return self.registry.get(metric_name)

    def check_inputs_available(
        self,
        metric_name: str,
        available_facts: dict[str, Any],
    ) -> dict[str, Any]:
        """Check if all required inputs are available for a metric.

        Returns:
            {
                "can_compute": bool,
                "available_inputs": [...],
                "missing_inputs": [...],
            }
        """
        definition = self.registry.get(metric_name)
        if not definition:
            return {"can_compute": False, "available_inputs": [], "missing_inputs": []}

        available = []
        missing = []
        for inp in definition.required_inputs:
            if inp in available_facts and available_facts[inp] is not None:
                available.append(inp)
            else:
                missing.append(inp)

        return {
            "can_compute": len(missing) == 0,
            "available_inputs": available,
            "missing_inputs": missing,
        }

    def is_proxy_metric(self, target_metric: str, used_metric: str) -> bool:
        """Check if `used_metric` is a proxy (simpler substitute) for `target_metric`.

        A proxy metric is a required input that's being used INSTEAD of the
        derived metric. For example, using `total_resource` (base_quantity)
        instead of `contained_amount` (which requires resource × concentration).
        """
        definition = self.registry.get(target_metric)
        if not definition:
            return False

        # If used_metric is a required input for target_metric but is NOT
        # the target_metric itself, it's a proxy
        if used_metric != target_metric and used_metric in definition.required_inputs:
            return True

        return False
