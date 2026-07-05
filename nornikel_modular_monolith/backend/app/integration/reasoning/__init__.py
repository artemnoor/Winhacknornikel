"""Reasoning pipeline modules for multi-hop Q&A.

Modules:
  - question_planner: classify question type, extract target_metric
  - metric_resolver: formula registry, unit conversion, required inputs
  - numeric_facts: structured numeric fact schema + extractor
  - table_structurer: convert raw table rows into structured data
  - evidence_collector: gather evidence per candidate
  - calculator: deterministic computation of derived metrics
  - proxy_metric_guard: prevent metric substitution
  - answer_verifier: verify claims, calculations, sources
"""
from .question_planner import QuestionPlanner, QuestionPlan
from .metric_resolver import MetricResolver, MetricDefinition, METRIC_REGISTRY
from .numeric_facts import NumericFact, DerivedFact, extract_numeric_facts
from .table_structurer import StructuredTable, structure_tables
from .evidence_collector import EvidenceCollector, EvidenceTable
from .calculator import DeterministicCalculator, CalculationResult
from .proxy_metric_guard import ProxyMetricGuard
from .answer_verifier import AnswerVerifier, VerificationResult

__all__ = [
    "QuestionPlanner", "QuestionPlan",
    "MetricResolver", "MetricDefinition", "METRIC_REGISTRY",
    "NumericFact", "DerivedFact", "extract_numeric_facts",
    "StructuredTable", "structure_tables",
    "EvidenceCollector", "EvidenceTable",
    "DeterministicCalculator", "CalculationResult",
    "ProxyMetricGuard",
    "AnswerVerifier", "VerificationResult",
]
