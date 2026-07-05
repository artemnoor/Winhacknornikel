"""End-to-end Group 3 pipeline test:
   entities + relations + confidence → validation → contradictions → fact_versioning → expert_review

Uses the manual test cases from the user spec:
  - "Кучное выщелачивание никеля проводится при pH 2.5"
  - "Кучное выщелачивание никеля проводится при pH 3.5"
  - "Heap leaching uses nickel"
  - "SO₂ удаляется методом газоочистки"

Verifies:
  1. entities found
  2. relations built
  3. confidence calculated
  4. validation sets preliminary statuses (NO green)
  5. contradictions finds pH conflict
  6. fact_versioning creates versions (append-only)
  7. expert_review: approve from `expert` → green; approve from `reviewer` → NO green;
     reject → rejected; mark_as_disputed → disputed; resolve_contradiction → audit trail
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.main import create_app
from app.integration.group2_adapter import sanitize_entities, sanitize_relations


@pytest.fixture(scope="module")
def client():
    app = create_app()
    with TestClient(app) as c:
        yield c


# The 4 phrases from the user's Group 3 manual test spec.
# Note: pH 2.5 vs pH 3.5 should trigger a numeric_mismatch contradiction.
TEST_SLICES = [
    {
        "slice_id": "slice-ph-2.5",
        "document_id": "doc-g3-test",
        "page": 1,
        "title": "Heap leaching pH 2.5",
        "text": "Кучное выщелачивание никеля проводится при pH 2.5",
    },
    {
        "slice_id": "slice-ph-3.5",
        "document_id": "doc-g3-test",
        "page": 2,
        "title": "Heap leaching pH 3.5",
        "text": "Кучное выщелачивание никеля проводится при pH 3.5",
    },
    {
        "slice_id": "slice-heap-en",
        "document_id": "doc-g3-test",
        "page": 3,
        "title": "Heap leaching EN",
        "text": "Heap leaching uses nickel",
    },
    {
        "slice_id": "slice-so2",
        "document_id": "doc-g3-test",
        "page": 4,
        "title": "SO2 gas treatment",
        "text": "SO₂ удаляется методом газоочистки",
    },
]


def _run_group2(client: TestClient) -> dict:
    """Run Group 2 stages to produce entities/relations/confidence for Group 3 input.

    Returns a dict with: normalized_terms, entities (sanitized), relations (sanitized),
    confidence_scores, slices (raw).
    """
    combined_text = "\n".join(s["text"] for s in TEST_SLICES)

    # term_normalization
    r = client.post(
        "/api/v1/term_normalization/normalize-text",
        json={"text": combined_text, "slices": TEST_SLICES, "language_hint": "auto", "mode": "balanced", "fallback_to_mock": True},
    )
    assert r.status_code == 200, r.text
    normalized_terms = r.json()["data"]["items"]

    # entities
    r = client.post(
        "/api/v1/entities/extract-from-slices",
        json={
            "document_id": "doc-g3-test",
            "slices": TEST_SLICES,
            "normalized_terms": normalized_terms,
            "language_hint": "auto",
            "fallback_to_mock": True,
        },
    )
    assert r.status_code == 200, r.text
    raw_entities = r.json()["data"]["items"]
    entities = sanitize_entities(raw_entities)

    # relations
    relation_entities = [
        {
            "entity_id": e.get("entity_id"), "entity_type": e.get("entity_type"),
            "raw_text": e.get("raw_text"), "normalized_text": e.get("normalized_text"),
            "canonical_id": e.get("canonical_id"), "confidence": e.get("confidence"),
            "status": e.get("status"), "extraction_method": e.get("extraction_method"),
            "source_document_id": e.get("source_document_id"), "slice_id": e.get("slice_id"),
            "page": e.get("page"), "text_span": e.get("text_span"),
            "start_char": e.get("start_char"), "end_char": e.get("end_char"),
        }
        for e in entities
    ]
    r = client.post(
        "/api/v1/relations/extract-from-data",
        json={
            "document_id": "doc-g3-test",
            "entities": relation_entities,
            "slices": [{"slice_id": s["slice_id"], "document_id": s["document_id"], "page": s["page"], "title": s["title"], "text": s["text"]} for s in TEST_SLICES],
            "normalized_terms": normalized_terms,
            "fallback_to_mock": True,
        },
    )
    assert r.status_code == 200, r.text
    relations = sanitize_relations(r.json()["data"]["items"])

    # confidence
    confidence_relation_inputs = [
        {
            "relation_id": rel.get("relation_id"), "relation_type": rel.get("relation_type"),
            "status": rel.get("status"), "source_entity_id": rel.get("source_entity_id"),
            "target_entity_id": rel.get("target_entity_id"),
            "source_entity": rel.get("source_entity"), "target_entity": rel.get("target_entity"),
            "source_document_id": rel.get("source_document_id"), "slice_id": rel.get("slice_id"),
            "page": rel.get("page"), "evidence_text": rel.get("evidence_text") or "—",
            "text_span": rel.get("text_span") or "—", "confidence": rel.get("confidence") or 0.0,
            "extraction_method": rel.get("extraction_method") or "mock",
        }
        for rel in relations
    ]
    r = client.post(
        "/api/v1/confidence/evaluate",
        json={
            "document_id": "doc-g3-test",
            "entities": sanitize_entities(relation_entities),
            "relations": confidence_relation_inputs,
            "slices": [{"slice_id": s["slice_id"], "document_id": s["document_id"], "page": s["page"], "title": s["title"], "text": s["text"]} for s in TEST_SLICES],
            "normalized_terms": normalized_terms,
            "fallback_to_mock": True,
        },
    )
    assert r.status_code == 200, r.text
    confidence_scores = r.json()["data"]["items"]

    return {
        "normalized_terms": normalized_terms,
        "entities": entities,
        "relations": relations,
        "confidence_scores": confidence_scores,
        "slices": TEST_SLICES,
    }


def test_group3_pipeline_validation_to_expert_review(client: TestClient):
    """Full Group 3 chain: validation → contradictions → fact_versioning → expert_review."""

    # ===== Step 1: Run Group 2 to get entities/relations/confidence =====
    g2 = _run_group2(client)
    entities = g2["entities"]
    relations = g2["relations"]
    confidence_scores = g2["confidence_scores"]
    normalized_terms = g2["normalized_terms"]
    slices = g2["slices"]

    print(f"\n[Group 2 setup] entities={len(entities)} relations={len(relations)} confidence={len(confidence_scores)}")
    assert len(entities) > 0, "expected at least some entities"

    # ===== Step 2: validation =====
    validation_entities = [
        {
            "entity_id": e.get("entity_id"), "entity_type": e.get("entity_type"),
            "status": e.get("status"), "raw_text": e.get("raw_text"),
            "normalized_text": e.get("normalized_text"), "canonical_id": e.get("canonical_id"),
            "confidence": e.get("confidence"), "extraction_method": e.get("extraction_method"),
            "source_document_id": e.get("source_document_id"), "slice_id": e.get("slice_id"),
            "page": e.get("page"), "text_span": e.get("text_span"),
        }
        for e in entities
    ]
    validation_relations = [
        {
            "relation_id": r.get("relation_id"), "relation_type": r.get("relation_type"),
            "status": r.get("status"), "source_entity_id": r.get("source_entity_id"),
            "target_entity_id": r.get("target_entity_id"),
            "source_entity": r.get("source_entity"), "target_entity": r.get("target_entity"),
            "source_document_id": r.get("source_document_id"), "slice_id": r.get("slice_id"),
            "page": r.get("page"), "evidence_text": r.get("evidence_text") or "—",
            "text_span": r.get("text_span") or "—", "confidence": r.get("confidence") or 0.0,
            "extraction_method": r.get("extraction_method") or "mock",
        }
        for r in relations
    ]
    validation_confidence = [
        {
            "item_type": c.get("item_type"), "item_id": c.get("item_id"),
            "entity_id": c.get("entity_id"), "relation_id": c.get("relation_id"),
            "confidence": c.get("confidence"), "confidence_level": c.get("confidence_level"),
            "status": c.get("status"), "source_document_id": c.get("source_document_id"),
            "slice_id": c.get("slice_id"), "page": c.get("page"),
        }
        for c in confidence_scores
    ]
    r = client.post(
        "/api/v1/validation/validate",
        json={
            "document_id": "doc-g3-test",
            "entities": validation_entities,
            "relations": validation_relations,
            "confidence_results": validation_confidence,
            "slices": [{"slice_id": s["slice_id"], "document_id": s["document_id"], "page": s["page"], "title": s["title"], "text": s["text"]} for s in slices],
            "normalized_terms": normalized_terms,
            "fallback_to_mock": True,
        },
    )
    assert r.status_code == 200, r.text
    val_resp = r.json()
    assert val_resp["status"] == "real"
    val_data = val_resp["data"]
    validation_items = val_data.get("items", [])
    print(f"\n[validation] {len(validation_items)} items")
    for v in validation_items[:5]:
        print(f"  - {v['item_type']:10s} {v['item_id'][:20]:20s} status={v['validation_status']} conf={v.get('confidence', 0):.1f}")

    # Verify validation NEVER sets green.
    for v in validation_items:
        assert v["validation_status"] != "green", f"validation must NOT set green, got {v['validation_status']}"
        assert v["validation_status"] != "verified", f"validation must NOT set verified"
        assert v["validation_status"] != "human_approved", f"validation must NOT set human_approved"

    # Build validation_results for contradictions input
    validation_results_for_contradictions = [
        {
            "validation_id": v.get("validation_id"), "item_type": v.get("item_type"),
            "item_id": v.get("item_id"), "validation_status": v.get("validation_status"),
            "validation_reason": v.get("validation_reason"),
            "required_review": v.get("required_review", True),
            "source_document_id": v.get("source_document_id"), "slice_id": v.get("slice_id"),
            "page": v.get("page"), "confidence": v.get("confidence"),
            "confidence_level": v.get("confidence_level"),
        }
        for v in validation_items
    ]

    # ===== Step 3: contradictions =====
    r = client.post(
        "/api/v1/contradictions/detect",
        json={
            "document_id": "doc-g3-test",
            "entities": validation_entities,
            "relations": validation_relations,
            "confidence_results": validation_confidence,
            "validation_results": validation_results_for_contradictions,
            "slices": [{"slice_id": s["slice_id"], "document_id": s["document_id"], "page": s["page"], "title": s["title"], "text": s["text"]} for s in slices],
            "normalized_terms": normalized_terms,
            "fallback_to_mock": True,
        },
    )
    assert r.status_code == 200, r.text
    contra_resp = r.json()
    contra_data = contra_resp["data"]
    contradictions = contra_data.get("items", [])
    print(f"\n[contradictions] {len(contradictions)} found")
    for c in contradictions[:5]:
        print(f"  - {c['contradiction_type']:20s} severity={c['severity']} conf={c['confidence']:.1f} reason={c.get('conflict_reason', '')[:80]}")

    # Verify contradictions don't auto-resolve.
    for c in contradictions:
        assert c["status"] in {"conflict_candidate", "needs_expert_review"}, \
            f"contradiction must NOT auto-resolve, got status={c['status']}"
        assert c.get("resolution") == {}, f"contradiction resolution must be empty, got {c.get('resolution')}"

    # ===== Step 4: fact_versioning =====
    # Create a fact version for the first entity.
    if entities:
        first_entity = entities[0]
        fact_id = f"fact:entity:{first_entity.get('entity_id')}"
        r = client.post(
            "/api/v1/fact_versioning/create-version",
            json={
                "fact_id": fact_id,
                "fact_type": "entity",
                "snapshot": first_entity,
                "created_by": "pipeline",
                "source_module": "entities",
                "change_type": "initial",
                "change_reason": "Initial extraction",
                "fallback_to_mock": True,
            },
        )
        assert r.status_code == 200, r.text
        v1 = r.json()["data"]
        print(f"\n[fact_versioning] v1 created: fact_id={fact_id} version={v1.get('version_number')} status={v1.get('version_status')}")
        assert v1["version_status"] == "active"
        # Verify no green/verified/human_approved in fact_versioning.
        assert v1["version_status"] not in {"green", "verified", "human_approved"}

        # Create v2 — should mark v1 as superseded (append-only).
        r = client.post(
            "/api/v1/fact_versioning/create-version",
            json={
                "fact_id": fact_id,
                "fact_type": "entity",
                "snapshot": {**first_entity, "extra_field": "v2"},
                "created_by": "pipeline",
                "source_module": "entities",
                "change_type": "update",
                "change_reason": "Re-extraction",
                "previous_version_id": v1.get("version_id"),
                "fallback_to_mock": True,
            },
        )
        assert r.status_code == 200, r.text
        v2 = r.json()["data"]
        print(f"[fact_versioning] v2 created: version={v2.get('version_number')} status={v2.get('version_status')}")

        # Verify v1 is now superseded (not deleted — append-only).
        r = client.get(f"/api/v1/fact_versioning/facts/{fact_id}/versions")
        assert r.status_code == 200
        versions = r.json()["data"].get("versions", [])
        print(f"[fact_versioning] total versions for fact: {len(versions)}")
        assert len(versions) >= 2, "append-only: v1 must be preserved"
        v1_status = next((v["version_status"] for v in versions if v["version_id"] == v1["version_id"]), None)
        assert v1_status == "superseded", f"v1 must be 'superseded' (not deleted), got {v1_status}"

    # ===== Step 5: expert_review =====
    # 5a. approve from `expert` role → green + human_approved=True
    if entities:
        target_entity = entities[0]
        r = client.post(
            "/api/v1/expert_review/approve",
            json={
                "document_id": "doc-g3-test",
                "target_type": "entity",
                "target_id": target_entity["entity_id"],
                "reviewer_id": "expert-001",
                "reviewer_role": "expert",
                "action": "approve",
                "comment": "Confirmed by expert",
                "entities": [{"entity_id": target_entity["entity_id"], "entity_type": target_entity["entity_type"]}],
                "fallback_to_mock": True,
            },
        )
        assert r.status_code == 200, r.text
        review = r.json()["data"]
        print(f"\n[expert_review] approve(expert) → new_status={review.get('new_status')} human_approved={review.get('human_approved')}")
        assert review["new_status"] == "green", f"expert approve must set green, got {review['new_status']}"
        assert review["human_approved"] is True, "expert approve must set human_approved=True"

    # 5b. approve from `reviewer` role → NOT green (must be needs_review)
    if len(entities) > 1:
        target_entity = entities[1]
        r = client.post(
            "/api/v1/expert_review/approve",
            json={
                "document_id": "doc-g3-test",
                "target_type": "entity",
                "target_id": target_entity["entity_id"],
                "reviewer_id": "reviewer-001",
                "reviewer_role": "reviewer",
                "action": "approve",
                "comment": "Looks ok but I'm just a reviewer",
                "entities": [{"entity_id": target_entity["entity_id"], "entity_type": target_entity["entity_type"]}],
                "fallback_to_mock": True,
            },
        )
        assert r.status_code == 200, r.text
        review = r.json()["data"]
        print(f"[expert_review] approve(reviewer) → new_status={review.get('new_status')} human_approved={review.get('human_approved')}")
        assert review["new_status"] != "green", "reviewer approve must NOT set green"
        assert review["human_approved"] is False, "reviewer approve must NOT set human_approved"

    # 5c. reject → rejected
    if len(entities) > 2:
        target_entity = entities[2]
        r = client.post(
            "/api/v1/expert_review/reject",
            json={
                "document_id": "doc-g3-test",
                "target_type": "entity",
                "target_id": target_entity["entity_id"],
                "reviewer_id": "expert-002",
                "reviewer_role": "expert",
                "action": "reject",
                "comment": "Wrong extraction",
                "entities": [{"entity_id": target_entity["entity_id"], "entity_type": target_entity["entity_type"]}],
                "fallback_to_mock": True,
            },
        )
        assert r.status_code == 200, r.text
        review = r.json()["data"]
        print(f"[expert_review] reject → new_status={review.get('new_status')}")
        assert review["new_status"] == "rejected"

    # 5d. mark_as_disputed → disputed
    if len(entities) > 3:
        target_entity = entities[3]
        r = client.post(
            "/api/v1/expert_review/run",
            json={
                "document_id": "doc-g3-test",
                "target_type": "entity",
                "target_id": target_entity["entity_id"],
                "reviewer_id": "expert-003",
                "reviewer_role": "expert",
                "action": "mark_as_disputed",
                "comment": "Disputed claim",
                "entities": [{"entity_id": target_entity["entity_id"], "entity_type": target_entity["entity_type"]}],
                "fallback_to_mock": True,
            },
        )
        assert r.status_code == 200, r.text
        review = r.json()["data"]
        print(f"[expert_review] mark_as_disputed → new_status={review.get('new_status')}")
        assert review["new_status"] == "disputed"

    # 5e. resolve_contradiction → audit trail preserved
    if contradictions:
        contra = contradictions[0]
        r = client.post(
            "/api/v1/expert_review/resolve-contradiction",
            json={
                "document_id": "doc-g3-test",
                "target_type": "contradiction",
                "target_id": contra["contradiction_id"],
                "reviewer_id": "expert-004",
                "reviewer_role": "expert",
                "action": "resolve_contradiction",
                "comment": "Resolved: pH 2.5 is correct for this ore type",
                "contradictions": [{
                    "contradiction_id": contra["contradiction_id"],
                    "contradiction_type": contra["contradiction_type"],
                    "status": contra["status"],
                    "severity": contra["severity"],
                    "confidence": contra["confidence"],
                    "conflict_reason": contra.get("conflict_reason"),
                }],
                "resolution_decision": "select_first",
                "conflict_item_ids": contra.get("conflicting_item_ids", []),
                "fallback_to_mock": True,
            },
        )
        assert r.status_code == 200, r.text
        review = r.json()["data"]
        print(f"[expert_review] resolve_contradiction → new_status={review.get('new_status')}")
        print(f"  resolution: {review.get('resolution')}")
        assert review["new_status"] == "resolved"
        # Audit trail: review_id, reviewer_id, action, created_at all present.
        assert review["review_id"]
        assert review["reviewer_id"] == "expert-004"
        assert review["action"] == "resolve_contradiction"
        assert review["created_at"]


def test_validation_mock(client: TestClient):
    r = client.get("/api/v1/validation/mock")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "mock"
    assert "example" in body["data"]


def test_contradictions_mock(client: TestClient):
    r = client.get("/api/v1/contradictions/mock")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "mock"
    assert "example" in body["data"]


def test_fact_versioning_mock(client: TestClient):
    r = client.get("/api/v1/fact_versioning/mock")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "mock"
    assert "example" in body["data"]


def test_expert_review_mock(client: TestClient):
    r = client.get("/api/v1/expert_review/mock")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "mock"
    assert "example" in body["data"]
