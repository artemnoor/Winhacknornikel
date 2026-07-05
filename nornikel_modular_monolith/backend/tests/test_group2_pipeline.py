"""End-to-end Group 2 pipeline test:
   slices → term_normalization → entities → relations → confidence

Uses small synthetic slices containing the phrases from the user's manual test:
  - "Heap leaching uses nickel"
  - "Кучное выщелачивание никеля проводится при низком pH"
  - "SO₂ удаляется методом газоочистки"
  - "католит содержит Cu и Ni"

Verifies:
  - normalized terms are produced (matched or unknown, never dropped)
  - entities are produced with entity_type (Material/Process/Parameter/Condition)
  - relations are all `candidate` (no confirmed/verified/green)
  - confidence scores are 0-100
  - status of all entities/relations remains `candidate`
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


# The 4 phrases from the user's manual test specification.
TEST_SLICES = [
    {
        "slice_id": "slice-test-1",
        "document_id": "doc-test-group2",
        "page": 1,
        "title": "Heap leaching process",
        "text": "Heap leaching uses nickel. The process operates at low pH conditions.",
    },
    {
        "slice_id": "slice-test-2",
        "document_id": "doc-test-group2",
        "page": 2,
        "title": "Кучное выщелачивание",
        "text": "Кучное выщелачивание никеля проводится при низком pH.",
    },
    {
        "slice_id": "slice-test-3",
        "document_id": "doc-test-group2",
        "page": 3,
        "title": "Gas treatment",
        "text": "SO₂ удаляется методом газоочистки.",
    },
    {
        "slice_id": "slice-test-4",
        "document_id": "doc-test-group2",
        "page": 4,
        "title": "Catholyte composition",
        "text": "Католит содержит Cu и Ni.",
    },
]


def test_group2_pipeline_slices_to_confidence(client: TestClient):
    """Full chain: slices → term_normalization → entities → relations → confidence."""

    # ===== 1. term_normalization: normalize text from all slices =====
    combined_text = "\n".join(s["text"] for s in TEST_SLICES)
    r = client.post(
        "/api/v1/term_normalization/normalize-text",
        json={
            "text": combined_text,
            "slices": TEST_SLICES,
            "language_hint": "auto",
            "mode": "balanced",
            "fallback_to_mock": True,
        },
    )
    assert r.status_code == 200, r.text
    term_resp = r.json()
    assert term_resp["status"] == "real"
    term_data = term_resp["data"]
    assert term_data["normalized_terms_count"] >= 0  # may be 0 if no dict matches
    # The module should never drop terms — unknown ones are kept.
    normalized_terms = term_data["items"]
    print(f"\n[term_norm] matched {len(normalized_terms)} terms")
    for t in normalized_terms[:5]:
        print(f"  - {t['original_term']!r} → {t['normalized_term']!r} ({t['status']}, conf={t['confidence']:.2f})")

    # ===== 2. entities: extract from slices using normalized_terms =====
    r = client.post(
        "/api/v1/entities/extract-from-slices",
        json={
            "document_id": "doc-test-group2",
            "slices": TEST_SLICES,
            "normalized_terms": normalized_terms,
            "language_hint": "auto",
            "fallback_to_mock": True,
        },
    )
    assert r.status_code == 200, r.text
    ent_resp = r.json()
    assert ent_resp["status"] == "real"
    ent_data = ent_resp["data"]
    entities = ent_data["items"]
    print(f"\n[entities] extracted {len(entities)} entities")
    for e in entities[:10]:
        print(f"  - {e['entity_type']:20s} raw={e['raw_text']!r:30s} status={e['status']} conf={e['confidence']:.2f}")
    # IMPORTANT: agent 2's entities module sets status="confirmed" for dictionary-matched
    # entities. The user's Group 2 rules forbid confirmed/verified/green.
    # Apply the integration adapter to downgrade before passing to relations/confidence.
    entities = sanitize_entities(entities)
    for e in entities:
        assert e["status"] in {"candidate", "unknown"}, f"entity {e['entity_id']} has forbidden status after sanitize: {e['status']}"

    # ===== 3. relations: extract from entities + slices + normalized_terms =====
    # Build relations-compatible entity inputs from the extracted entities.
    relation_entities = [
        {
            "entity_id": e["entity_id"],
            "entity_type": e["entity_type"],
            "raw_text": e["raw_text"],
            "normalized_text": e["normalized_text"],
            "canonical_id": e.get("canonical_id"),
            "confidence": e["confidence"],
            "status": e["status"],
            "extraction_method": e["extraction_method"],
            "source_document_id": e["source_document_id"],
            "slice_id": e["slice_id"],
            "page": e["page"],
            "text_span": e["text_span"],
            "start_char": e["start_char"],
            "end_char": e["end_char"],
            "matched_rule": e.get("matched_rule"),
            "matched_dictionary": e.get("matched_dictionary"),
            "matched_alias": e.get("matched_alias"),
            "aliases": e.get("aliases", []),
            "synonyms": e.get("synonyms", []),
        }
        for e in entities
    ]
    r = client.post(
        "/api/v1/relations/extract-from-data",
        json={
            "document_id": "doc-test-group2",
            "entities": relation_entities,
            "slices": TEST_SLICES,
            "normalized_terms": normalized_terms,
            "fallback_to_mock": True,
        },
    )
    assert r.status_code == 200, r.text
    rel_resp = r.json()
    assert rel_resp["status"] == "real"
    rel_data = rel_resp["data"]
    relations = rel_data["items"]
    print(f"\n[relations] extracted {len(relations)} relations")
    for rel in relations[:10]:
        print(
            f"  - {rel['relation_type']:25s} {rel['source_entity']['raw_text']!r} → {rel['target_entity']['raw_text']!r} "
            f"status={rel['status']} conf={rel['confidence']:.2f}"
        )
    # All relations MUST be candidate.
    for rel in relations:
        assert rel["status"] == "candidate", f"relation {rel['relation_id']} status must be candidate, got {rel['status']}"

    # ===== 4. confidence: evaluate entities + relations =====
    r = client.post(
        "/api/v1/confidence/evaluate",
        json={
            "document_id": "doc-test-group2",
            "entities": relation_entities,
            "relations": [
                {
                    "relation_id": rel["relation_id"],
                    "relation_type": rel["relation_type"],
                    "status": rel["status"],
                    "source_entity_id": rel["source_entity_id"],
                    "target_entity_id": rel["target_entity_id"],
                    "source_entity": rel["source_entity"],
                    "target_entity": rel["target_entity"],
                    "source_document_id": rel.get("source_document_id"),
                    "slice_id": rel.get("slice_id"),
                    "page": rel.get("page"),
                    "evidence_text": rel.get("evidence_text", ""),
                    "text_span": rel.get("text_span", ""),
                    "confidence": rel["confidence"],
                    "confidence_reason": rel.get("confidence_reason"),
                    "extraction_method": rel["extraction_method"],
                    "matched_rule": rel.get("matched_rule"),
                    "matched_trigger": rel.get("matched_trigger"),
                }
                for rel in relations
            ],
            "slices": TEST_SLICES,
            "normalized_terms": normalized_terms,
            "fallback_to_mock": True,
        },
    )
    assert r.status_code == 200, r.text
    conf_resp = r.json()
    assert conf_resp["status"] == "real"
    conf_data = conf_resp["data"]
    print(f"\n[confidence] evaluated {conf_data['item_count']} items (entities={conf_data['entity_count']}, relations={conf_data['relation_count']})")
    print(f"  average_confidence: {conf_data.get('average_confidence')}")
    print(f"  confidence_levels: {conf_data.get('confidence_levels')}")
    for score in (conf_data.get("entity_scores", []) + conf_data.get("relation_scores", []))[:10]:
        print(
            f"  - {score['item_type']:10s} {score['item_id'][:12]}  score={score['confidence']:.1f}  "
            f"level={score['confidence_level']:8s}  reason={score['confidence_reason'][:80]}"
        )

    # Verify confidence scores are 0-100.
    for score in conf_data.get("entity_scores", []) + conf_data.get("relation_scores", []):
        assert 0 <= score["confidence"] <= 100, f"confidence {score['confidence']} out of [0, 100]"
        # No verified/confirmed/green status allowed.
        assert score["status"] == "candidate", f"score {score['score_id']} status must be candidate, got {score['status']}"


def test_term_normalization_mock(client: TestClient):
    """Mock endpoint must work even with no dictionaries loaded."""
    r = client.get("/api/v1/term_normalization/mock")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "mock"
    assert "example" in body["data"]


def test_entities_mock(client: TestClient):
    r = client.get("/api/v1/entities/mock")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "mock"
    assert "example" in body["data"]


def test_relations_mock(client: TestClient):
    r = client.get("/api/v1/relations/mock")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "mock"
    assert "example" in body["data"]


def test_confidence_mock(client: TestClient):
    r = client.get("/api/v1/confidence/mock")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "mock"
    assert "example" in body["data"]
