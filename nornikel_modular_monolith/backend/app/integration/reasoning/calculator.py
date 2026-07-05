"""Deterministic Calculator — computes derived metrics without LLM.

All arithmetic, ranking, unit conversion, and formula evaluation
is done in Python code, NOT by the LLM. The LLM only explains the results.

Supported operations:
  - base_quantity * concentration / 100  (contained_amount, annual_flow)
  - numerator / denominator              (ratio)
  - value_a - value_b                    (difference)
  - part / total * 100                   (share)
  - capex + opex                         (total_cost)
  - (inlet - outlet) / inlet * 100       (removal_efficiency)

Also:
  - Unit conversion (%, g/t, ppm, mg/kg → %; t, kt, Mt → kg)
  - Range computation (min-max propagation)
  - Candidate ranking by computed metric
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any

from .metric_resolver import MetricResolver, convert_concentration_to_percent, normalize_unit
from .numeric_facts import NumericFact, DerivedFact
from .evidence_collector import EvidenceTable


@dataclass
class CandidateResult:
    """Result of computing a metric for one candidate."""
    candidate: str
    result_min: float
    result_max: float
    unit: str
    formula: str
    input_fact_ids: list[str] = field(default_factory=list)
    calculation_steps: list[str] = field(default_factory=list)
    rank: int = 0
    can_compute: bool = True
    missing_inputs: list[str] = field(default_factory=list)


@dataclass
class CalculationResult:
    """Full result of a calculation for all candidates."""
    metric: str
    formula: str
    candidates: list[CandidateResult] = field(default_factory=list)
    comparison_direction: str | None = None  # "max", "min", "rank"

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class DeterministicCalculator:
    """Computes derived metrics deterministically (no LLM arithmetic)."""

    def __init__(self) -> None:
        self.metric_resolver = MetricResolver()

    def calculate(
        self,
        evidence: EvidenceTable,
        comparison_direction: str | None = None,
    ) -> CalculationResult:
        """Calculate the target metric for all candidates.

        Args:
            evidence: EvidenceTable from the evidence collector.
            comparison_direction: "max", "min", "rank", or None.

        Returns:
            CalculationResult with per-candidate results and ranking.
        """
        metric = evidence.target_metric
        definition = self.metric_resolver.get_metric_definition(metric)
        formula = definition.formula if definition else "none"

        results: list[CandidateResult] = []

        for entry in evidence.candidates:
            if entry.can_compute_target_metric and entry.facts:
                result = self._compute_candidate(metric, entry.candidate, entry.facts, formula)
            else:
                result = CandidateResult(
                    candidate=entry.candidate,
                    result_min=0.0, result_max=0.0, unit="",
                    formula=formula,
                    can_compute=False,
                    missing_inputs=entry.missing_inputs,
                )
            results.append(result)

        # Rank candidates by result (descending for max, ascending for min)
        computable = [r for r in results if r.can_compute]
        if comparison_direction in ("max", "rank"):
            computable.sort(key=lambda r: r.result_min, reverse=True)
        elif comparison_direction == "min":
            computable.sort(key=lambda r: r.result_min)

        for idx, r in enumerate(computable, start=1):
            r.rank = idx

        return CalculationResult(
            metric=metric,
            formula=formula,
            candidates=results,
            comparison_direction=comparison_direction,
        )

    def _compute_candidate(
        self,
        metric: str,
        candidate: str,
        facts: dict[str, dict[str, Any]],
        formula: str,
    ) -> CandidateResult:
        """Compute the metric for a single candidate."""
        steps: list[str] = []
        input_ids: list[str] = []

        if metric in ("contained_amount", "annual_flow"):
            # formula: base_quantity * concentration / 100
            base = facts.get("base_quantity") or facts.get("annual_throughput")
            conc = facts.get("concentration")

            if not base or not conc:
                return CandidateResult(
                    candidate=candidate,
                    result_min=0, result_max=0, unit="",
                    formula=formula,
                    can_compute=False,
                    missing_inputs=[k for k in ["base_quantity", "concentration"] if k not in facts],
                )

            # Normalize base quantity to kg
            base_min_kg, base_unit = normalize_unit(base["value_min"], base.get("unit", "t"), "mass")
            base_max_kg, _ = normalize_unit(base["value_max"], base.get("unit", "t"), "mass")
            input_ids.extend([base["fact_id"], conc["fact_id"]])

            # Normalize concentration to percent
            conc_min_pct = convert_concentration_to_percent(conc["value_min"], conc.get("unit", "%"))
            conc_max_pct = convert_concentration_to_percent(conc["value_max"], conc.get("unit", "%"))

            # Compute: base_kg * conc% / 100
            result_min = base_min_kg * conc_min_pct / 100
            result_max = base_max_kg * conc_max_pct / 100

            steps.append(f"base_quantity: {base['value_min']}-{base['value_max']} {base.get('unit','')} → {base_min_kg}-{base_max_kg} kg")
            steps.append(f"concentration: {conc['value_min']}-{conc['value_max']} {conc.get('unit','')} → {conc_min_pct}-{conc_max_pct}%")
            steps.append(f"result = {base_min_kg} × {conc_min_pct}% / 100 = {result_min} kg")
            steps.append(f"result = {base_max_kg} × {conc_max_pct}% / 100 = {result_max} kg")

            return CandidateResult(
                candidate=candidate,
                result_min=result_min,
                result_max=result_max,
                unit="kg",
                formula=formula,
                input_fact_ids=input_ids,
                calculation_steps=steps,
            )

        elif metric == "ratio":
            num = facts.get("numerator")
            den = facts.get("denominator")
            if not num or not den:
                return CandidateResult(candidate=candidate, result_min=0, result_max=0, unit="", formula=formula, can_compute=False)

            input_ids.extend([num["fact_id"], den["fact_id"]])
            result_min = num["value_min"] / den["value_max"] if den["value_max"] != 0 else 0
            result_max = num["value_max"] / den["value_min"] if den["value_min"] != 0 else 0

            steps.append(f"numerator: {num['value_min']}-{num['value_max']}")
            steps.append(f"denominator: {den['value_min']}-{den['value_max']}")
            steps.append(f"result = {result_min} to {result_max}")

            return CandidateResult(candidate=candidate, result_min=result_min, result_max=result_max, unit="ratio", formula=formula, input_fact_ids=input_ids, calculation_steps=steps)

        elif metric == "difference":
            a = facts.get("value_a")
            b = facts.get("value_b")
            if not a or not b:
                return CandidateResult(candidate=candidate, result_min=0, result_max=0, unit="", formula=formula, can_compute=False)

            input_ids.extend([a["fact_id"], b["fact_id"]])
            result_min = a["value_min"] - b["value_max"]
            result_max = a["value_max"] - b["value_min"]

            steps.append(f"value_a: {a['value_min']}-{a['value_max']}")
            steps.append(f"value_b: {b['value_min']}-{b['value_max']}")
            steps.append(f"result = {result_min} to {result_max}")

            return CandidateResult(candidate=candidate, result_min=result_min, result_max=result_max, unit=a.get("unit", ""), formula=formula, input_fact_ids=input_ids, calculation_steps=steps)

        elif metric == "share":
            part = facts.get("part")
            total = facts.get("total")
            if not part or not total:
                return CandidateResult(candidate=candidate, result_min=0, result_max=0, unit="", formula=formula, can_compute=False)

            input_ids.extend([part["fact_id"], total["fact_id"]])
            result_min = part["value_min"] / total["value_max"] * 100 if total["value_max"] != 0 else 0
            result_max = part["value_max"] / total["value_min"] * 100 if total["value_min"] != 0 else 0

            steps.append(f"part: {part['value_min']}-{part['value_max']}")
            steps.append(f"total: {total['value_min']}-{total['value_max']}")
            steps.append(f"result = {result_min}% to {result_max}%")

            return CandidateResult(candidate=candidate, result_min=result_min, result_max=result_max, unit="%", formula=formula, input_fact_ids=input_ids, calculation_steps=steps)

        elif metric == "total_cost":
            capex = facts.get("capex")
            opex = facts.get("opex")
            if not capex or not opex:
                return CandidateResult(candidate=candidate, result_min=0, result_max=0, unit="", formula=formula, can_compute=False)

            input_ids.extend([capex["fact_id"], opex["fact_id"]])
            result_min = capex["value_min"] + opex["value_min"]
            result_max = capex["value_max"] + opex["value_max"]

            steps.append(f"CAPEX: {capex['value_min']}-{capex['value_max']}")
            steps.append(f"OPEX: {opex['value_min']}-{opex['value_max']}")
            steps.append(f"total = {result_min} to {result_max}")

            return CandidateResult(candidate=candidate, result_min=result_min, result_max=result_max, unit=capex.get("unit", ""), formula=formula, input_fact_ids=input_ids, calculation_steps=steps)

        elif metric == "removal_efficiency":
            inlet = facts.get("inlet_concentration")
            outlet = facts.get("outlet_concentration")
            if not inlet or not outlet:
                return CandidateResult(candidate=candidate, result_min=0, result_max=0, unit="", formula=formula, can_compute=False)

            input_ids.extend([inlet["fact_id"], outlet["fact_id"]])
            result_min = (inlet["value_min"] - outlet["value_max"]) / inlet["value_min"] * 100 if inlet["value_min"] != 0 else 0
            result_max = (inlet["value_max"] - outlet["value_min"]) / inlet["value_max"] * 100 if inlet["value_max"] != 0 else 0

            steps.append(f"inlet: {inlet['value_min']}-{inlet['value_max']}")
            steps.append(f"outlet: {outlet['value_min']}-{outlet['value_max']}")
            steps.append(f"efficiency = {result_min}% to {result_max}%")

            return CandidateResult(candidate=candidate, result_min=result_min, result_max=result_max, unit="%", formula=formula, input_fact_ids=input_ids, calculation_steps=steps)

        else:
            # No formula — just report available facts
            return CandidateResult(
                candidate=candidate,
                result_min=0, result_max=0, unit="",
                formula="none",
                can_compute=False,
                missing_inputs=["no_formula"],
            )

    def format_calculation_results(self, result: CalculationResult) -> str:
        """Format calculation results as readable text for LLM context."""
        lines = [f"=== CALCULATOR RESULTS (metric: {result.metric}) ==="]
        lines.append(f"Formula: {result.formula}")
        if result.comparison_direction:
            lines.append(f"Direction: {result.comparison_direction}")
        lines.append("")

        for c in result.candidates:
            if c.can_compute:
                rank_str = f"[rank #{c.rank}]" if c.rank > 0 else ""
                val = f"{c.result_min:.2f}"
                if c.result_max != c.result_min:
                    val += f" – {c.result_max:.2f}"
                lines.append(f"  {c.candidate}: {val} {c.unit} {rank_str}")
                for step in c.calculation_steps:
                    lines.append(f"    {step}")
                lines.append(f"    input_facts: {', '.join(c.input_fact_ids)}")
            else:
                lines.append(f"  {c.candidate}: ⚠ CANNOT COMPUTE — missing: {', '.join(c.missing_inputs)}")
            lines.append("")

        return "\n".join(lines)
