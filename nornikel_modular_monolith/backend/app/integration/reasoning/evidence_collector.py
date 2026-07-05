"""Evidence Collector — gathers structured evidence per candidate.

Given a QuestionPlan (with objects_to_compare and target_metric),
this module collects all relevant numeric facts for each candidate
and checks if the target metric can be computed.

Output: EvidenceTable with one entry per candidate, containing
all available inputs and flags for missing inputs.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Any

from .numeric_facts import NumericFact
from .metric_resolver import MetricResolver


@dataclass
class EvidenceEntry:
    """Evidence for a single candidate object."""
    candidate: str
    facts: dict[str, dict[str, Any]] = field(default_factory=dict)
    # facts = { "base_quantity": {fact_id, value, unit, source}, ... }
    missing_inputs: list[str] = field(default_factory=list)
    can_compute_target_metric: bool = False


@dataclass
class EvidenceTable:
    """Structured evidence table for all candidates."""
    target_metric: str
    required_inputs: list[str]
    candidates: list[EvidenceEntry] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class EvidenceCollector:
    """Collects evidence per candidate for a given question plan."""

    def __init__(self) -> None:
        self.metric_resolver = MetricResolver()

    def collect(
        self,
        question_plan: Any,  # QuestionPlan
        numeric_facts: list[NumericFact],
        structured_tables: list[dict[str, Any]] | None = None,
    ) -> EvidenceTable:
        """Collect evidence for each candidate object.

        Args:
            question_plan: QuestionPlan with objects_to_compare and target_metric.
            numeric_facts: All numeric facts from the document.
            structured_tables: Optional structured tables for table-based evidence.

        Returns:
            EvidenceTable with entries per candidate.
        """
        target_metric = question_plan.target_metric or "total_resource"
        definition = self.metric_resolver.get_metric_definition(target_metric)

        if definition:
            required_inputs = definition.required_inputs
        else:
            # No formula — just collect all facts about the candidates
            required_inputs = []

        # Build a map: subject → list of facts
        facts_by_subject: dict[str, list[NumericFact]] = {}
        for f in numeric_facts:
            subj = f.subject.lower().strip()
            facts_by_subject.setdefault(subj, []).append(f)

        candidates = question_plan.objects_to_compare or []
        evidence_entries: list[EvidenceEntry] = []

        for candidate in candidates:
            entry = EvidenceEntry(candidate=candidate)

            # Find facts about this candidate (case-insensitive)
            cand_lower = candidate.lower().strip()
            candidate_facts = facts_by_subject.get(cand_lower, [])

            # Also check if candidate appears in the subject of any fact
            if not candidate_facts:
                for subj, facts in facts_by_subject.items():
                    if cand_lower in subj or subj in cand_lower:
                        candidate_facts.extend(facts)

            # Map facts to required input slots
            for inp in required_inputs:
                matching_fact = self._find_fact_for_input(candidate_facts, inp)
                if matching_fact:
                    entry.facts[inp] = {
                        "fact_id": matching_fact.fact_id,
                        "value_min": matching_fact.value_min,
                        "value_max": matching_fact.value_max,
                        "value_raw": matching_fact.value_raw,
                        "unit": matching_fact.unit_normalized,
                        "dimension": matching_fact.dimension,
                        "source_page": matching_fact.page,
                        "source_table": matching_fact.table_id,
                        "source_row": matching_fact.row_id,
                    }
                else:
                    entry.missing_inputs.append(inp)

            # If no required inputs (lookup question), collect ALL facts about candidate
            if not required_inputs:
                for f in candidate_facts[:10]:
                    param_name = f.parameter or f.dimension
                    entry.facts[param_name] = {
                        "fact_id": f.fact_id,
                        "value_min": f.value_min,
                        "value_max": f.value_max,
                        "value_raw": f.value_raw,
                        "unit": f.unit_normalized,
                        "dimension": f.dimension,
                        "source_page": f.page,
                        "source_table": f.table_id,
                        "source_row": f.row_id,
                    }

            # Check if we can compute the target metric
            check = self.metric_resolver.check_inputs_available(
                target_metric, entry.facts
            )
            entry.can_compute_target_metric = check["can_compute"]

            evidence_entries.append(entry)

        return EvidenceTable(
            target_metric=target_metric,
            required_inputs=required_inputs,
            candidates=evidence_entries,
        )

    def _find_fact_for_input(
        self, facts: list[NumericFact], input_name: str
    ) -> NumericFact | None:
        """Find a numeric fact that matches the required input.

        Universal mapping:
          base_quantity / annual_throughput → mass dimension
          concentration → concentration dimension
          numerator / denominator / value_a / value_b → any dimension
        """
        dimension_map = {
            "base_quantity": "mass",
            "annual_throughput": "mass",
            "concentration": "concentration",
            "inlet_concentration": "concentration",
            "outlet_concentration": "concentration",
            "capex": "currency",
            "opex": "currency",
        }

        target_dim = dimension_map.get(input_name)

        for f in facts:
            if target_dim:
                if f.dimension == target_dim:
                    return f
            else:
                # For numerator/denominator/value_a/value_b, return first available
                return f

        return None

    def format_evidence_table(self, evidence: EvidenceTable) -> str:
        """Format evidence table as readable text for LLM context."""
        lines = [f"=== EVIDENCE TABLE (target_metric: {evidence.target_metric}) ==="]
        lines.append(f"Required inputs: {', '.join(evidence.required_inputs) or 'none'}")
        lines.append("")

        for entry in evidence.candidates:
            lines.append(f"Candidate: {entry.candidate}")
            if entry.facts:
                for inp, fact in entry.facts.items():
                    val = f"{fact['value_min']}"
                    if fact['value_max'] != fact['value_min']:
                        val += f"-{fact['value_max']}"
                    lines.append(f"  {inp}: {val} {fact.get('unit', '')} "
                                 f"[fact_id={fact['fact_id']}, page={fact.get('source_page', '?')}]")
            if entry.missing_inputs:
                lines.append(f"  ⚠ MISSING: {', '.join(entry.missing_inputs)}")
            if entry.can_compute_target_metric:
                lines.append(f"  ✓ Can compute {evidence.target_metric}")
            else:
                lines.append(f"  ✗ Cannot compute {evidence.target_metric}")
            lines.append("")

        return "\n".join(lines)
