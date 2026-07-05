"""Proxy Metric Guard — prevents metric substitution.

If the question asks for `contained_amount` (derived: resource × concentration),
the system must NOT answer using only `total_resource` (a raw input).

This module checks:
  1. What metric the question actually asked for (from QuestionPlan)
  2. What metric the answer/LLM actually used
  3. If they differ and the used metric is a proxy → flag as error
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .metric_resolver import MetricResolver


@dataclass
class ProxyCheckResult:
    """Result of proxy metric check."""
    proxy_metric_warning: bool = False
    requested_metric: str = ""
    used_metric: str = ""
    status: str = "pass"  # pass, fail
    message: str = ""


class ProxyMetricGuard:
    """Guards against using a proxy metric instead of the requested one."""

    def __init__(self) -> None:
        self.metric_resolver = MetricResolver()

    def check(
        self,
        requested_metric: str,
        used_metric: str,
        answer_text: str = "",
    ) -> ProxyCheckResult:
        """Check if the answer used a proxy metric.

        Args:
            requested_metric: The metric the question asked for (from QuestionPlan).
            used_metric: The metric the answer/LLM actually used.
            answer_text: The full answer text (for keyword-based proxy detection).

        Returns:
            ProxyCheckResult with status and message.
        """
        if not requested_metric:
            return ProxyCheckResult()

        # If no derived formula needed, no proxy possible
        definition = self.metric_resolver.get_metric_definition(requested_metric)
        if not definition:
            return ProxyCheckResult(requested_metric=requested_metric, used_metric=used_metric)

        # Check 1: explicit metric comparison
        if used_metric and used_metric != requested_metric:
            if self.metric_resolver.is_proxy_metric(requested_metric, used_metric):
                return ProxyCheckResult(
                    proxy_metric_warning=True,
                    requested_metric=requested_metric,
                    used_metric=used_metric,
                    status="fail",
                    message=f"Used proxy metric '{used_metric}' instead of requested derived metric '{requested_metric}'. "
                           f"Required formula: {definition.formula}. "
                           f"Required inputs: {definition.required_inputs}.",
                )

        # Check 2: keyword-based detection in answer text
        # If the answer mentions "resource" or "mass" when the question asked for
        # "contained_amount", that's a proxy
        proxy_keywords = {
            "contained_amount": ["ресурс", "запас", "масса", "resource", "reserve", "mass"],
            "annual_flow": ["ресурс", "запас", "масса", "resource", "reserve"],
        }

        if requested_metric in proxy_keywords and answer_text:
            requested_keywords = {
                "contained_amount": ["содержится", "извлекаем", "contained", "metal content", "количество.*металл"],
                "annual_flow": ["годовом", "ежегодн", "annual", "flow", "поток"],
            }
            req_kws = requested_keywords.get(requested_metric, [])

            # Check if answer mentions proxy keywords but NOT requested keywords
            import re
            has_proxy = any(re.search(kw, answer_text, re.I) for kw in proxy_keywords[requested_metric])
            has_requested = any(re.search(kw, answer_text, re.I) for kw in req_kws)

            if has_proxy and not has_requested:
                return ProxyCheckResult(
                    proxy_metric_warning=True,
                    requested_metric=requested_metric,
                    used_metric="base_quantity (detected from keywords)",
                    status="fail",
                    message=f"Answer appears to use base resource/mass instead of computing "
                           f"'{requested_metric}' ({definition.formula}). "
                           f"Required inputs: {definition.required_inputs}.",
                )

        return ProxyCheckResult(
            requested_metric=requested_metric,
            used_metric=used_metric or requested_metric,
            status="pass",
        )
