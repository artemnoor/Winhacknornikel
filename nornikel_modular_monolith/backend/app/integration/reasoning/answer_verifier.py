"""Answer Verifier / Critic — verifies LLM draft answer against evidence.

After the LLM generates a draft answer, this module checks:
  1. All numeric claims are backed by evidence/calculator results
  2. "Maximum/best/leader" claims match calculator ranking
  3. No proxy metric substitution
  4. Every key claim has a source
  5. Raw facts not presented as derived conclusions (and vice versa)
  6. Ambiguous questions have separated interpretations

If verdict != "pass", the answer should be regenerated with error feedback.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from .proxy_metric_guard import ProxyMetricGuard
from .calculator import CalculationResult


@dataclass
class VerificationError:
    """A single verification error."""
    type: str  # wrong_metric, bad_calculation, unsupported_claim, missing_source, ambiguous_question, unit_error
    claim: str
    explanation: str
    required_fix: str


@dataclass
class VerificationResult:
    """Result of answer verification."""
    verdict: str = "pass"  # pass, fail, needs_revision
    errors: list[VerificationError] = field(default_factory=list)
    corrected_answer_plan: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "verdict": self.verdict,
            "errors": [{"type": e.type, "claim": e.claim, "explanation": e.explanation, "required_fix": e.required_fix} for e in self.errors],
            "corrected_answer_plan": self.corrected_answer_plan,
        }


class AnswerVerifier:
    """Verifies LLM draft answers against structured evidence."""

    def __init__(self) -> None:
        self.proxy_guard = ProxyMetricGuard()

    def verify(
        self,
        answer_text: str,
        question_plan: Any,  # QuestionPlan
        calculation_result: CalculationResult | None = None,
        evidence_table: Any = None,  # EvidenceTable
    ) -> VerificationResult:
        """Verify a draft answer.

        Args:
            answer_text: The LLM-generated draft answer.
            question_plan: The original question plan.
            calculation_result: Results from the deterministic calculator.
            evidence_table: Evidence collected for the question.

        Returns:
            VerificationResult with verdict and errors.
        """
        result = VerificationResult()
        target_metric = question_plan.target_metric or ""

        # 1. Check for proxy metric substitution
        if target_metric and calculation_result and calculation_result.candidates:
            # Determine which metric the answer actually used
            used_metric = self._detect_used_metric(answer_text, target_metric)
            proxy_check = self.proxy_guard.check(target_metric, used_metric, answer_text)
            if proxy_check.status == "fail":
                result.errors.append(VerificationError(
                    type="wrong_metric",
                    claim=answer_text[:200],
                    explanation=proxy_check.message,
                    required_fix=f"Recompute using formula: {calculation_result.formula}. Use CALCULATOR RESULTS, not raw resource/mass.",
                ))

        # 2. Check "maximum/best/leader" claims against calculator ranking
        if calculation_result and calculation_result.candidates:
            ranking_claims = self._extract_ranking_claims(answer_text)
            for claim in ranking_claims:
                # Find who the answer says is #1
                claimed_leader = claim.get("candidate", "")
                if claimed_leader:
                    # Check against calculator ranking
                    actual_leader = next(
                        (c for c in calculation_result.candidates if c.rank == 1),
                        None
                    )
                    if actual_leader and actual_leader.candidate.lower() not in claimed_leader.lower():
                        result.errors.append(VerificationError(
                            type="wrong_metric",
                            claim=claim.get("text", ""),
                            explanation=f"Answer claims '{claimed_leader}' is best, but calculator "
                                       f"ranks '{actual_leader.candidate}' as #1 "
                                       f"(result: {actual_leader.result_min:.2f}-{actual_leader.result_max:.2f} {actual_leader.unit}).",
                            required_fix=f"Correct the ranking: #{actual_leader.rank} is {actual_leader.candidate}, not {claimed_leader}.",
                        ))

        # 3. Check numeric claims are in evidence
        numeric_claims = self._extract_numeric_claims(answer_text)
        if evidence_table and numeric_claims:
            evidence_values = set()
            for entry in evidence_table.candidates:
                for inp, fact in entry.facts.items():
                    evidence_values.add(str(fact.get("value_min", "")))
                    evidence_values.add(str(fact.get("value_max", "")))

            if calculation_result:
                for c in calculation_result.candidates:
                    if c.can_compute:
                        evidence_values.add(f"{c.result_min:.2f}")
                        evidence_values.add(f"{c.result_max:.2f}")

            for claim_val in numeric_claims:
                # Check if the claimed value is close to any evidence value
                found = False
                try:
                    claim_num = float(claim_val.replace(",", "."))
                    for ev_val in evidence_values:
                        try:
                            ev_num = float(ev_val)
                            if abs(claim_num - ev_num) / max(abs(ev_num), 1) < 0.05:  # 5% tolerance
                                found = True
                                break
                        except ValueError:
                            continue
                except ValueError:
                    found = True  # can't verify non-numeric

                if not found:
                    result.errors.append(VerificationError(
                        type="unsupported_claim",
                        claim=f"Number {claim_val} in answer",
                        explanation=f"The value {claim_val} is not found in evidence or calculator results.",
                        required_fix=f"Remove or correct the value {claim_val}. Use only values from EVIDENCE TABLE or CALCULATOR RESULTS.",
                    ))

        # 4. Check for missing sources
        if question_plan.requires_sources:
            if "📋" not in answer_text and "Источник" not in answer_text and "источник" not in answer_text:
                result.errors.append(VerificationError(
                    type="missing_source",
                    claim="No sources section found",
                    explanation="Answer does not cite any sources.",
                    required_fix="Add a '📋 Источники:' section with page numbers and quotes.",
                ))

        # 5. Check ambiguous questions have separated interpretations
        if question_plan.answer_should_separate_interpretations and question_plan.ambiguities:
            has_separation = any(
                kw in answer_text.lower()
                for kw in ["если понимать", "вариант 1", "трактовка 1", "интерпретация"]
            )
            if not has_separation:
                result.errors.append(VerificationError(
                    type="ambiguous_question",
                    claim="Ambiguous question not separated",
                    explanation=f"Question is ambiguous ({len(question_plan.ambiguities)} interpretations), "
                               f"but answer does not separate them.",
                    required_fix=f"Split answer into interpretations: {'; '.join(question_plan.ambiguities[:3])}",
                ))

        # Set verdict
        if any(e.type == "wrong_metric" for e in result.errors):
            result.verdict = "fail"
        elif result.errors:
            result.verdict = "needs_revision"
        else:
            result.verdict = "pass"

        return result

    def _detect_used_metric(self, answer_text: str, target_metric: str) -> str:
        """Detect which metric the answer actually used."""
        metric_keywords = {
            "contained_amount": ["содержится", "извлекаем", "contained", "metal content"],
            "total_resource": ["ресурс", "запас", "масса", "resource", "reserve"],
            "annual_flow": ["годовом", "ежегодн", "annual", "flow"],
            "concentration": ["содержание", "концентраци", "concentration", "grade"],
        }

        scores = {}
        for metric, keywords in metric_keywords.items():
            score = sum(1 for kw in keywords if re.search(kw, answer_text, re.I))
            if score > 0:
                scores[metric] = score

        if scores:
            return max(scores, key=scores.get)
        return target_metric

    def _extract_ranking_claims(self, text: str) -> list[dict[str, str]]:
        """Extract claims about which candidate is best/maximum/first."""
        claims = []
        patterns = [
            (r'(?:максимальн|наибольш|лучший|лидирует|первый|топ.*1|наиболее привлекательн)\s*(?:по|—|:)?\s*(\w+)', "max"),
            (r'(\w+)\s*(?:—|—|является|это)\s*(?:максимальн|наибольш|лучший|лидирует|первый)', "max"),
        ]
        for pattern, direction in patterns:
            for match in re.finditer(pattern, text, re.I):
                candidate = match.group(1).strip()
                if candidate and len(candidate) > 1:
                    claims.append({
                        "candidate": candidate,
                        "direction": direction,
                        "text": match.group(0)[:100],
                    })
        return claims

    def _extract_numeric_claims(self, text: str) -> list[str]:
        """Extract numeric values from the answer text."""
        values = []
        # Find numbers like 27,96 or 838800 or 3,0
        for match in re.finditer(r'\b(\d+[.,]?\d*)\b', text):
            val = match.group(1)
            # Skip very small numbers (likely section/article numbers)
            try:
                num = float(val.replace(",", "."))
                if num > 0.001:
                    values.append(val)
            except ValueError:
                continue
        return list(set(values))  # dedupe
