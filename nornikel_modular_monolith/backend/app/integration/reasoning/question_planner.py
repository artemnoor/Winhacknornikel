"""Question Planner — classifies question type and extracts target metric.

Universal (no hardcoded entities). Works for any scientific/technical document.

Question types:
  lookup_fact, summary, comparison, ranking, multi_hop, calculation,
  techno_economic_analysis, literature_review, contradiction_check, recommendation

Target metrics (universal):
  concentration, grade, total_resource, contained_amount, annual_flow,
  economic_cost, energy_consumption, removal_efficiency, yield, depth,
  temperature, pressure, speed, ratio, growth, share, risk, readiness_level
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any


@dataclass
class QuestionPlan:
    """Structured plan for answering a question."""
    question_type: str = "lookup_fact"
    objects_to_compare: list[str] = field(default_factory=list)
    target_metric: str | None = None
    metric_scope: str | None = None
    requires_calculation: bool = False
    requires_table: bool = False
    requires_sources: bool = True
    ambiguities: list[str] = field(default_factory=list)
    answer_should_separate_interpretations: bool = False
    derived_formula: str | None = None
    comparison_direction: str | None = None  # "max", "min", "rank"


# Universal keyword patterns for question type detection
_QTYPE_PATTERNS = [
    (re.compile(r'\b(?:что лучше|что выгоднее|что перспективнее|что приоритетнее|какой лучше|какой предпочтительнее)\b', re.I), "recommendation"),
    (re.compile(r'\b(?:сравни|сравнение|отличие|разница между|в чём разница)\b', re.I), "comparison"),
    (re.compile(r'\b(?:рейтинг|ранжир|в порядке|по убыванию|по возрастанию|топ\b|лучший|худший)\b', re.I), "ranking"),
    (re.compile(r'\b(?:сколько|посчитай|рассчитай|вычисли|формула|производн)\b', re.I), "calculation"),
    (re.compile(r'\b(?:противореч|конфликт|несоответствие)\b', re.I), "contradiction_check"),
    (re.compile(r'\b(?:обзор|литература|источники|ссылки)\b', re.I), "literature_review"),
    (re.compile(r'\b(?:экономическ|стоимость|затраты|CAPEX|OPEX|NPV|IRR|payback)\b', re.I), "techno_economic_analysis"),
    (re.compile(r'\b(?:какой объект|какой из|который из|какой имеет)\b', re.I), "comparison"),
    (re.compile(r'\b(?:почему|объясни|в чём причина|чем обусловлен)\b', re.I), "multi_hop"),
    (re.compile(r'\b(?:каков|какая|какое|назови|перечисли|что содержит|где)\b', re.I), "lookup_fact"),
    (re.compile(r'\b(?:опиши|характеристика|состав|свойства)\b', re.I), "summary"),
]

# Universal metric detection patterns
_METRIC_PATTERNS = [
    # Contained amount (derived: resource × concentration) — check FIRST before concentration
    (re.compile(r'(?:металл.*содержится|содержится.*металл|сколько.*металл|количество.*металл|объём.*металл|суммарн.*металл|потенциальн.*количеств|извлекаем.*количеств|contained.*metal|metal.*content|количество.*компонент|объём.*компонент|содержит.*больш|больше.*металл|содержит.*металл)', re.I), "contained_amount"),
    (re.compile(r'(?:сколько.*металл|сколько.*получить|выход.*металл)', re.I), "contained_amount"),
    # Annual flow (derived: throughput × concentration) — check before concentration
    (re.compile(r'(?:годовом|ежегодн|в год|annual|yearly|throughput|производительност.*год)', re.I), "annual_flow"),
    (re.compile(r'(?:поток.*год|переработк.*год)', re.I), "annual_flow"),
    # Concentration / grade
    (re.compile(r'(?:содержание|концентраци|массовая доля|доля|grade|содержанием)', re.I), "concentration"),
    (re.compile(r'(?:град|проба|качество руды)', re.I), "grade"),
    # Total resource / mass
    (re.compile(r'(?:ресурс|запас|масса|объём.*руд|тоннаж|млн.*т|млрд.*т)', re.I), "total_resource"),
    # Economic
    (re.compile(r'(?:стоимость|цена|затраты|cost|economic|экономическ)', re.I), "economic_cost"),
    (re.compile(r'(?:потреблени.*энерги|energy.*consumption|расход.*энерги)', re.I), "energy_consumption"),
    # Efficiency
    (re.compile(r'(?:эффективн|степень.*извлечени|removal.*efficiency|КПД)', re.I), "removal_efficiency"),
    (re.compile(r'(?:выход|yield|извлечение.*%)', re.I), "yield"),
    # Physical parameters
    (re.compile(r'(?:глубин|depth)', re.I), "depth"),
    (re.compile(r'(?:температур|temperature)', re.I), "temperature"),
    (re.compile(r'(?:давлени|pressure)', re.I), "pressure"),
    (re.compile(r'(?:скорост|speed|rate)', re.I), "speed"),
    # Ratios
    (re.compile(r'(?:отношени|соотношени|ratio|пропорци)', re.I), "ratio"),
    (re.compile(r'(?:доля.*%|share|удельн.*вес)', re.I), "share"),
    # Readiness
    (re.compile(r'(?:готовность|readiness|TRL|уровень.*разработк|стадия.*освоени)', re.I), "readiness_level"),
    (re.compile(r'(?:перспективн|приоритетн)', re.I), "readiness_level"),
]

# Comparison direction patterns
_DIRECTION_PATTERNS = [
    (re.compile(r'(?:максимальн|наибольш|больше\s+всех|выше\s+всех|лидирует|первый|топ\s*1)', re.I), "max"),
    (re.compile(r'(?:минимальн|наименьш|меньше\s+всех|ниже\s+всех|последний)', re.I), "min"),
    (re.compile(r'(?:рейтинг|ранжир|в порядке|сортируй)', re.I), "rank"),
]

# Ambiguity patterns — words that have multiple possible metric interpretations
_AMBIGUITY_PATTERNS = [
    (re.compile(r'\b(?:лучше|выгоднее|перспективнее|приоритетнее|важнее)\b', re.I),
     [
         "максимальное содержание (concentration)",
         "максимальный суммарный объём компонента (contained_amount)",
         "максимальный ресурс/масса (total_resource)",
         "готовность к освоению (readiness_level)",
         "экономическая привлекательность (economic_cost)",
     ]),
]


class QuestionPlanner:
    """Plans how to answer a question by classifying it and extracting metrics."""

    def plan(self, question: str, entities: list[dict[str, Any]] | None = None) -> QuestionPlan:
        """Analyze a question and return a structured plan.

        Args:
            question: The user's question.
            entities: Optional list of entities found in the document
                      (used to detect objects to compare).

        Returns:
            QuestionPlan with question_type, target_metric, etc.
        """
        plan = QuestionPlan()

        # 1. Detect question type
        for pattern, qtype in _QTYPE_PATTERNS:
            if pattern.search(question):
                plan.question_type = qtype
                break

        # 2. Detect target metric
        detected_metrics = []
        for pattern, metric in _METRIC_PATTERNS:
            if pattern.search(question):
                detected_metrics.append(metric)

        if detected_metrics:
            # Prefer derived metrics (contained_amount, annual_flow) over base metrics
            # (total_resource, concentration) when both are detected.
            # This prevents the system from choosing "resource" when the question
            # actually asks for "contained metal" (which requires calculation).
            priority_order = [
                "contained_amount", "annual_flow",  # derived (highest priority)
                "removal_efficiency", "total_cost", "share",  # derived
                "ratio", "difference",  # derived
                "concentration", "grade",  # base
                "total_resource",  # base
                "economic_cost", "energy_consumption", "yield",  # base
                "depth", "temperature", "pressure", "speed",  # physical
                "readiness_level",  # qualitative
            ]
            for metric in priority_order:
                if metric in detected_metrics:
                    plan.target_metric = metric
                    break
            if not plan.target_metric:
                plan.target_metric = detected_metrics[-1]
        elif plan.question_type in ("comparison", "ranking", "recommendation"):
            # For comparison questions without explicit metric, default to
            # contained_amount if the question mentions "metal" or "component"
            if re.search(r'\b(?:металл|компонент|metal|component|веществ)\b', question, re.I):
                plan.target_metric = "contained_amount"
            else:
                plan.target_metric = "total_resource"

        # 3. Detect comparison direction
        for pattern, direction in _DIRECTION_PATTERNS:
            if pattern.search(question):
                plan.comparison_direction = direction
                break

        # 4. Detect objects to compare
        plan.objects_to_compare = self._extract_objects(question, entities or [])

        # 5. Check if calculation is required
        if plan.target_metric in ("contained_amount", "annual_flow", "ratio", "difference", "weighted_score", "share"):
            plan.requires_calculation = True
            plan.derived_formula = self._get_formula_name(plan.target_metric)

        # 6. Check if table is needed
        if plan.question_type in ("comparison", "ranking", "calculation", "techno_economic_analysis"):
            plan.requires_table = True

        # 7. Detect ambiguities
        for pattern, interpretations in _AMBIGUITY_PATTERNS:
            if pattern.search(question):
                plan.ambiguities.extend(interpretations)
                if len(interpretations) > 1:
                    plan.answer_should_separate_interpretations = True

        return plan

    def _extract_objects(self, question: str, entities: list[dict[str, Any]]) -> list[str]:
        """Extract objects to compare from the question.

        Universal: matches entity raw_text values that appear in the question.
        Also detects quoted strings and capitalized abbreviations.
        """
        objects: list[str] = []
        question_lower = question.lower()

        # Match entities from the document
        seen = set()
        for e in entities:
            raw = (e.get("raw_text") or "").strip()
            if not raw or len(raw) < 1:
                continue
            if raw.lower() in question_lower and raw not in seen:
                objects.append(raw)
                seen.add(raw)

        # Match quoted strings: "ЖМК", 'КМК'
        for match in re.finditer(r'["\']([^"\']{2,20})["\']', question):
            obj = match.group(1).strip()
            if obj and obj not in seen:
                objects.append(obj)
                seen.add(obj)

        # Match capitalized abbreviations (2-6 uppercase letters): ЖМК, КМК, ГПС
        for match in re.finditer(r'\b([А-ЯA-Z]{2,6})\b', question):
            obj = match.group(1).strip()
            if obj and obj not in seen:
                objects.append(obj)
                seen.add(obj)

        return objects

    def _get_formula_name(self, metric: str) -> str | None:
        """Map target metric to formula name."""
        mapping = {
            "contained_amount": "base_quantity * concentration / 100",
            "annual_flow": "annual_throughput * concentration / 100",
            "ratio": "numerator / denominator",
            "difference": "value_a - value_b",
            "share": "part / total * 100",
        }
        return mapping.get(metric)
