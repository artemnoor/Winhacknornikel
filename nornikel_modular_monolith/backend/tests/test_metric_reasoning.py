#!/usr/bin/env python3
"""Regression tests for metric reasoning pipeline.

Tests that the system correctly:
  1. Classifies question types
  2. Detects target metrics
  3. Extracts numeric facts
  4. Collects evidence per candidate
  5. Computes derived metrics deterministically
  6. Detects proxy metric substitution
  7. Handles ambiguities
  8. Handles missing inputs
  9. Converts units correctly
  10. Ranks candidates correctly
"""
import sys
import os
sys.path.insert(0, '/home/z/my-project/nornikel_modular_monolith/backend')

from app.integration.reasoning import (
    QuestionPlanner, QuestionPlan,
    MetricResolver, METRIC_REGISTRY,
    NumericFact, extract_numeric_facts,
    EvidenceCollector, EvidenceTable,
    DeterministicCalculator, CalculationResult,
    ProxyMetricGuard,
    AnswerVerifier, VerificationResult,
)
from app.integration.reasoning.metric_resolver import convert_concentration_to_percent, normalize_unit


def test_question_planner():
    """Test 1: Question type classification + target metric detection."""
    planner = QuestionPlanner()

    # Comparison question
    plan = planner.plan("Что лучше: ЖМК или КМК?", entities=[{"raw_text": "ЖМК"}, {"raw_text": "КМК"}])
    assert plan.question_type == "recommendation", f"Expected recommendation, got {plan.question_type}"
    assert "ЖМК" in plan.objects_to_compare
    assert "КМК" in plan.objects_to_compare
    assert plan.answer_should_separate_interpretations == True
    print("  ✓ Question type: recommendation, objects detected, ambiguity flagged")

    # Calculation question
    plan = planner.plan("Сколько металла содержится в руде?", entities=[])
    assert plan.question_type == "calculation", f"Expected calculation, got {plan.question_type}"
    assert plan.target_metric == "contained_amount"
    assert plan.requires_calculation == True
    print("  ✓ Question type: calculation, target_metric: contained_amount")

    # Concentration question
    plan = planner.plan("У какого объекта максимальное содержание меди?", entities=[])
    assert plan.target_metric == "concentration"
    assert plan.comparison_direction == "max"
    print("  ✓ target_metric: concentration, direction: max")

    # Resource question
    plan = planner.plan("Какой объект имеет наибольший ресурс?", entities=[])
    assert plan.target_metric == "total_resource"
    assert plan.comparison_direction == "max"
    print("  ✓ target_metric: total_resource, direction: max")

    # Annual flow
    plan = planner.plan("Сколько металла в год при переработке 3 млн тонн?", entities=[])
    assert plan.target_metric in ("annual_flow", "contained_amount"), f"Expected annual_flow or contained_amount, got {plan.target_metric}"
    assert plan.requires_calculation == True
    print(f"  ✓ target_metric: {plan.target_metric}, requires_calculation: True")


def test_metric_resolver():
    """Test 2: Metric formula registry + unit conversion."""
    resolver = MetricResolver()

    # Check contained_amount formula
    defn = resolver.get_metric_definition("contained_amount")
    assert defn is not None
    assert defn.formula == "base_quantity * concentration / 100"
    assert "base_quantity" in defn.required_inputs
    assert "concentration" in defn.required_inputs
    print("  ✓ Metric registry: contained_amount formula correct")

    # Check proxy metric detection
    assert resolver.is_proxy_metric("contained_amount", "base_quantity") == True
    assert resolver.is_proxy_metric("contained_amount", "contained_amount") == False
    print("  ✓ Proxy metric detection: base_quantity is proxy for contained_amount")

    # Unit conversion: g/t → %
    assert abs(convert_concentration_to_percent(10000, "g/t") - 1.0) < 0.001  # 10000 g/t = 1%
    assert abs(convert_concentration_to_percent(100, "%") - 100.0) < 0.001   # 100% stays 100%
    print("  ✓ Unit conversion: g/t → % correct")

    # Mass normalization
    val, unit = normalize_unit(1.0, "Mt", "mass")
    assert unit == "kg"
    assert val == 1_000_000_000.0  # 1 Mt = 1 billion kg
    print("  ✓ Unit conversion: Mt → kg correct")


def test_numeric_facts_extraction():
    """Test 3: Numeric fact extraction from text."""
    slices = [
        {"text": "Mn=27,96-29,73% Ni=1,30-1,39% Cu=0,91-1,15%", "page_start": 1, "slice_id": "s1"},
        {"text": "Глубина 4000-5000 метров. Ресурсы 51,3 млрд.т", "page_start": 1, "slice_id": "s2"},
    ]
    facts = extract_numeric_facts(slices, "test-doc")
    assert len(facts) > 0, "Expected at least 1 numeric fact"
    # Check that concentration facts were found
    conc_facts = [f for f in facts if f.dimension == "concentration"]
    assert len(conc_facts) > 0, "Expected concentration facts"
    # Check that mass facts were found
    mass_facts = [f for f in facts if f.dimension == "mass"]
    assert len(mass_facts) > 0, "Expected mass facts"
    print(f"  ✓ Extracted {len(facts)} facts ({len(conc_facts)} concentration, {len(mass_facts)} mass)")


def test_evidence_collector():
    """Test 4: Evidence collection per candidate."""
    planner = QuestionPlanner()
    collector = EvidenceCollector()

    # Create test facts
    facts = [
        NumericFact(fact_id="f1", document_id="d1", subject="ObjectA", parameter="resource",
                    value_min=100, value_max=100, value_raw="100", unit_raw="Mt", unit_normalized="Mt",
                    dimension="mass", page=1, extraction_method="regex", confidence=0.9),
        NumericFact(fact_id="f2", document_id="d1", subject="ObjectA", parameter="Cu content",
                    value_min=2, value_max=5, value_raw="2-5", unit_raw="%", unit_normalized="%",
                    dimension="concentration", page=1, extraction_method="regex", confidence=0.9),
        NumericFact(fact_id="f3", document_id="d1", subject="ObjectB", parameter="resource",
                    value_min=200, value_max=200, value_raw="200", unit_raw="Mt", unit_normalized="Mt",
                    dimension="mass", page=1, extraction_method="regex", confidence=0.9),
        # ObjectB has NO concentration fact — should be flagged as missing
    ]

    plan = planner.plan("Какой объект содержит больше металла: ObjectA или ObjectB?",
                        entities=[{"raw_text": "ObjectA"}, {"raw_text": "ObjectB"}])
    evidence = collector.collect(plan, facts)

    assert len(evidence.candidates) == 2
    # ObjectA should have both inputs
    obj_a = next(e for e in evidence.candidates if e.candidate == "ObjectA")
    assert obj_a.can_compute_target_metric == True
    assert "base_quantity" in obj_a.facts
    assert "concentration" in obj_a.facts
    # ObjectB should be missing concentration
    obj_b = next(e for e in evidence.candidates if e.candidate == "ObjectB")
    assert obj_b.can_compute_target_metric == False
    assert "concentration" in obj_b.missing_inputs
    print("  ✓ Evidence: ObjectA has all inputs, ObjectB missing concentration")


def test_calculator():
    """Test 5: Deterministic calculation of contained_amount."""
    planner = QuestionPlanner()
    collector = EvidenceCollector()
    calculator = DeterministicCalculator()

    facts = [
        NumericFact(fact_id="f1", document_id="d1", subject="A", parameter="resource",
                    value_min=100, value_max=100, value_raw="100", unit_raw="Mt", unit_normalized="Mt",
                    dimension="mass", page=1, extraction_method="regex", confidence=0.9),
        NumericFact(fact_id="f2", document_id="d1", subject="A", parameter="Cu",
                    value_min=2, value_max=5, value_raw="2-5", unit_raw="%", unit_normalized="%",
                    dimension="concentration", page=1, extraction_method="regex", confidence=0.9),
        NumericFact(fact_id="f3", document_id="d1", subject="B", parameter="resource",
                    value_min=50, value_max=50, value_raw="50", unit_raw="Mt", unit_normalized="Mt",
                    dimension="mass", page=1, extraction_method="regex", confidence=0.9),
        NumericFact(fact_id="f4", document_id="d1", subject="B", parameter="Cu",
                    value_min=10, value_max=20, value_raw="10-20", unit_raw="%", unit_normalized="%",
                    dimension="concentration", page=1, extraction_method="regex", confidence=0.9),
    ]

    plan = planner.plan("Какой объект содержит больше металла: A или B?",
                        entities=[{"raw_text": "A"}, {"raw_text": "B"}])
    evidence = collector.collect(plan, facts)
    result = calculator.calculate(evidence, comparison_direction="max")

    # A: 100 Mt * 2-5% = 2-5 Mt = 2,000,000 - 5,000,000 kg
    # B: 50 Mt * 10-20% = 5-10 Mt = 5,000,000 - 10,000,000 kg
    # B should be ranked #1 (higher contained amount)
    candidate_a = next(c for c in result.candidates if c.candidate == "A")
    candidate_b = next(c for c in result.candidates if c.candidate == "B")
    assert candidate_a.can_compute == True
    assert candidate_b.can_compute == True
    assert candidate_b.result_min > candidate_a.result_min, f"B should be higher: B={candidate_b.result_min}, A={candidate_a.result_min}"
    assert candidate_b.rank == 1, f"B should be rank 1, got {candidate_b.rank}"
    print(f"  ✓ Calculator: A={candidate_a.result_min:.0f}kg, B={candidate_b.result_min:.0f}kg → B ranks #1")


def test_proxy_metric_guard():
    """Test 6: Proxy metric detection."""
    guard = ProxyMetricGuard()

    # Using base_quantity instead of contained_amount → should fail
    result = guard.check("contained_amount", "base_quantity")
    assert result.status == "fail"
    assert result.proxy_metric_warning == True
    print("  ✓ Proxy guard: detected base_quantity as proxy for contained_amount")

    # Using contained_amount itself → should pass
    result = guard.check("contained_amount", "contained_amount")
    assert result.status == "pass"
    print("  ✓ Proxy guard: contained_amount passes")


def test_answer_verifier():
    """Test 7: Answer verification catches wrong ranking."""
    planner = QuestionPlanner()
    calculator = DeterministicCalculator()
    verifier = AnswerVerifier()

    # Create evidence where B is actually better
    from app.integration.reasoning.evidence_collector import EvidenceTable, EvidenceEntry
    evidence = EvidenceTable(
        target_metric="contained_amount",
        required_inputs=["base_quantity", "concentration"],
        candidates=[
            EvidenceEntry(candidate="A", facts={
                "base_quantity": {"fact_id": "f1", "value_min": 100, "value_max": 100, "unit": "Mt"},
                "concentration": {"fact_id": "f2", "value_min": 2, "value_max": 5, "unit": "%"},
            }, can_compute_target_metric=True),
            EvidenceEntry(candidate="B", facts={
                "base_quantity": {"fact_id": "f3", "value_min": 50, "value_max": 50, "unit": "Mt"},
                "concentration": {"fact_id": "f4", "value_min": 10, "value_max": 20, "unit": "%"},
            }, can_compute_target_metric=True),
        ]
    )
    calc_result = calculator.calculate(evidence, comparison_direction="max")

    # Answer that incorrectly claims A is better
    plan = planner.plan("Какой объект содержит больше металла: A или B?",
                        entities=[{"raw_text": "A"}, {"raw_text": "B"}])
    bad_answer = "Объект A является лучшим, так как имеет больший ресурс (100 Mt)."
    result = verifier.verify(bad_answer, plan, calc_result, evidence)
    assert result.verdict == "fail"
    assert any(e.type == "wrong_metric" for e in result.errors)
    print("  ✓ Verifier: caught wrong ranking (A claimed as best, but B is actually #1)")


def test_missing_inputs():
    """Test 8: System reports missing inputs instead of silently comparing."""
    planner = QuestionPlanner()
    collector = EvidenceCollector()
    calculator = DeterministicCalculator()

    facts = [
        NumericFact(fact_id="f1", document_id="d1", subject="A", parameter="resource",
                    value_min=100, value_max=100, value_raw="100", unit_raw="Mt", unit_normalized="Mt",
                    dimension="mass", page=1, extraction_method="regex", confidence=0.9),
        # A has resource but NO concentration
        NumericFact(fact_id="f2", document_id="d1", subject="B", parameter="resource",
                    value_min=50, value_max=50, value_raw="50", unit_raw="Mt", unit_normalized="Mt",
                    dimension="mass", page=1, extraction_method="regex", confidence=0.9),
        NumericFact(fact_id="f3", document_id="d1", subject="B", parameter="Cu",
                    value_min=10, value_max=20, value_raw="10-20", unit_raw="%", unit_normalized="%",
                    dimension="concentration", page=1, extraction_method="regex", confidence=0.9),
    ]

    plan = planner.plan("Какой объект содержит больше металла: A или B?",
                        entities=[{"raw_text": "A"}, {"raw_text": "B"}])
    evidence = collector.collect(plan, facts)
    result = calculator.calculate(evidence, comparison_direction="max")

    candidate_a = next(c for c in result.candidates if c.candidate == "A")
    assert candidate_a.can_compute == False
    assert "concentration" in candidate_a.missing_inputs
    print("  ✓ Missing inputs: A flagged as 'cannot compute — missing concentration'")


def test_unit_conversion():
    """Test 9: g/t → % conversion for concentration."""
    # 10000 g/t = 1% (10000 grams per tonne = 1 kg per 1000 kg = 0.1% = 0.001)
    # Actually: 1 g/t = 1 gram per 1,000,000 grams = 1 ppm = 0.0001%
    # So 10000 g/t = 10000 * 0.0001% = 1%
    result = convert_concentration_to_percent(10000, "g/t")
    assert abs(result - 1.0) < 0.001, f"Expected 1.0, got {result}"
    print("  ✓ Unit conversion: 10000 g/t = 1%")

    # 5 g/t = 0.05%
    result = convert_concentration_to_percent(5, "g/t")
    assert abs(result - 0.0005) < 0.0001, f"Expected 0.0005, got {result}"
    print("  ✓ Unit conversion: 5 g/t = 0.05%")


def test_ambiguous_question():
    """Test 10: Ambiguous 'best' question gets multiple interpretations."""
    planner = QuestionPlanner()
    plan = planner.plan("Что лучше развивать: ЖМК или КМК?", entities=[{"raw_text": "ЖМК"}, {"raw_text": "КМК"}])
    assert plan.answer_should_separate_interpretations == True
    assert len(plan.ambiguities) >= 3
    print(f"  ✓ Ambiguous: {len(plan.ambiguities)} interpretations detected, separation requested")


if __name__ == "__main__":
    print("=== Regression Tests for Metric Reasoning Pipeline ===\n")

    tests = [
        ("Question Planner", test_question_planner),
        ("Metric Resolver", test_metric_resolver),
        ("Numeric Facts Extraction", test_numeric_facts_extraction),
        ("Evidence Collector", test_evidence_collector),
        ("Calculator", test_calculator),
        ("Proxy Metric Guard", test_proxy_metric_guard),
        ("Answer Verifier", test_answer_verifier),
        ("Missing Inputs", test_missing_inputs),
        ("Unit Conversion", test_unit_conversion),
        ("Ambiguous Question", test_ambiguous_question),
    ]

    passed = 0
    failed = 0
    for name, test_fn in tests:
        print(f"\n--- {name} ---")
        try:
            test_fn()
            passed += 1
        except Exception as e:
            print(f"  ✗ FAILED: {e}")
            failed += 1

    print(f"\n=== Results: {passed} passed, {failed} failed ===")
    sys.exit(0 if failed == 0 else 1)
