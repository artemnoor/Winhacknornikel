from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import quote
from typing import Any

import networkx as nx

from .adapters import normalize_text, status_counts, to_graphml_value, unique
from .config import GraphSettings
from .repository import GraphDocumentNotFoundError, GraphEdgeNotFoundError, GraphNodeNotFoundError, GraphRepository
from .response import ModuleResponse, build_response
from .schemas import (
    BuildGraphRequest,
    ExportGraphRequest,
    GraphContradictionInput,
    GraphDocumentRecord,
    GraphDocumentSummary,
    GraphEdgeRecord,
    GraphEdgeType,
    GraphExpertReviewInput,
    GraphFactVersionInput,
    GraphNodeRecord,
    GraphNodeType,
    GraphStatsData,
    GraphValidationInput,
    GraphConfidenceInput,
    GraphExportFormat,
    GraphMockData,
    GraphRelationInput,
    GraphUpsertRequest,
)


@dataclass(frozen=True)
class _TargetResolution:
    node_id: str
    node_type: str


class GraphService:
    def __init__(self, repository: GraphRepository, settings: GraphSettings | None = None) -> None:
        self.repository = repository
        self.settings = settings or GraphSettings()

    def health(self) -> ModuleResponse:
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "module": self.settings.module_name,
                "healthy": True,
                "mode": "real" if self.settings.use_real_graph else "mock",
                "backend": "networkx",
                "neo4j_enabled": self.settings.neo4j_enabled,
            },
        )

    def status(self) -> ModuleResponse:
        summaries = self.repository.list_summaries()
        counts = self.repository.count()
        last_document = GraphDocumentSummary.model_validate(summaries[0]) if summaries else None
        return build_response(
            status="ok",
            version=self.settings.version,
            data=GraphStatsData(
                mode="real" if self.settings.use_real_graph else "mock",
                cache_dir=str(self.settings.cache_dir),
                documents_count=counts["documents"],
                nodes_count=counts["nodes"],
                edges_count=counts["edges"],
                by_node_type=self._aggregate_counts(summaries, "by_node_type"),
                by_edge_type=self._aggregate_counts(summaries, "by_edge_type"),
                by_status=self._aggregate_counts(summaries, "by_status"),
                conflicts_count=counts["conflicts"],
                human_approved_count=counts["human_approved"],
                dependencies=[
                    "fastapi",
                    "pydantic",
                    "pytest",
                    "networkx",
                ],
                last_document=last_document,
            ).model_dump(mode="json"),
            debug={"repository": self.repository.__class__.__name__},
        )

    def stats(self) -> ModuleResponse:
        return self.status()

    def mock(self) -> ModuleResponse:
        return build_response(
            status="mock",
            version=self.settings.version,
            data=GraphMockData(
                example={
                    "document_id": "mock-document-id",
                    "nodes_count": 1,
                    "edges_count": 0,
                }
            ).model_dump(mode="json"),
            debug={"mode": "demo"},
        )

    def run(self, payload: BuildGraphRequest) -> ModuleResponse:
        return self.build(payload)

    def build(self, payload: BuildGraphRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = BuildGraphRequest(**kwargs)
        if not self.settings.use_real_graph and payload.fallback_to_mock:
            return self.mock()
        record = self._ingest(payload, merge=False)
        self.repository.save(record)
        return self._build_response(record)

    def upsert(self, payload: GraphUpsertRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = GraphUpsertRequest(**kwargs)
        if not self.settings.use_real_graph and payload.fallback_to_mock:
            return self.mock()
        record = self._ingest(payload, merge=True)
        self.repository.save(record)
        return self._build_response(record)

    def get_document(self, document_id: str) -> ModuleResponse:
        record = self.repository.get_document(document_id)
        return build_response(status="ok", version=self.settings.version, data=record.model_dump(mode="json"))

    def get_node(self, node_id: str) -> ModuleResponse:
        node = self.repository.get_node(node_id)
        return build_response(status="ok", version=self.settings.version, data=node.model_dump(mode="json"))

    def get_edge(self, edge_id: str) -> ModuleResponse:
        edge = self.repository.get_edge(edge_id)
        return build_response(status="ok", version=self.settings.version, data=edge.model_dump(mode="json"))

    def export(self, payload: ExportGraphRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = ExportGraphRequest(**kwargs)
        record = self.repository.get_document(payload.document_id)
        if payload.format == GraphExportFormat.json:
            export_payload = record.model_dump(mode="json") if payload.include_metadata else {
                "document_id": record.document_id,
                "nodes_count": record.nodes_count,
                "edges_count": record.edges_count,
                "by_node_type": record.by_node_type,
                "by_edge_type": record.by_edge_type,
                "by_status": record.by_status,
                "conflicts_count": record.conflicts_count,
                "human_approved_count": record.human_approved_count,
            }
            export_path = self._write_export_file(record.document_id, "json", export_payload)
            return build_response(
                status="ok",
                version=self.settings.version,
                data={
                    "document_id": record.document_id,
                    "format": "json",
                    "export": export_payload,
                    "path": str(export_path),
                },
            )
        graph = self._record_to_graph(record)
        if payload.format == GraphExportFormat.graphml:
            xml_text = self._export_graphml(graph)
            export_path = self._write_export_file(record.document_id, "graphml", xml_text)
            return build_response(
                status="ok",
                version=self.settings.version,
                data={
                    "document_id": record.document_id,
                    "format": "graphml",
                    "content": xml_text,
                    "path": str(export_path),
                },
            )
        cyto = self._export_cytoscape(record)
        export_path = self._write_export_file(record.document_id, "cytoscape", cyto)
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "document_id": record.document_id,
                "format": "cytoscape",
                "export": cyto,
                "path": str(export_path),
            },
        )

    def _build_response(self, record: GraphDocumentRecord) -> ModuleResponse:
        return build_response(
            status="real",
            version=self.settings.version,
            data=record.model_dump(mode="json"),
            confidence=100.0 if record.human_approved_count else 50.0,
            debug={
                "document_id": record.document_id,
                "nodes_count": record.nodes_count,
                "edges_count": record.edges_count,
            },
        )

    def _ingest(self, payload: BuildGraphRequest | GraphUpsertRequest, merge: bool) -> GraphDocumentRecord:
        document_id = payload.document_id or payload.extra.get("document_id") or "graph-document"
        if merge:
            try:
                existing = self.repository.get_document(document_id)
            except GraphDocumentNotFoundError:
                existing = None
        else:
            existing = None
        graph = self._record_to_graph(existing) if existing else nx.MultiDiGraph()
        node_map = {node.node_id: node for node in existing.nodes} if existing else {}
        edge_map = {edge.edge_id: edge for edge in existing.edges} if existing else {}

        def upsert_node(node: GraphNodeRecord) -> None:
            current = node_map.get(node.node_id)
            if current:
                updated = current.model_copy(
                    update=self._merge_dicts(current.model_dump(mode="python"), node.model_dump(mode="python"))
                )
                node_map[node.node_id] = updated
            else:
                node_map[node.node_id] = node
            graph.add_node(node.node_id, **node_map[node.node_id].model_dump(mode="python"))

        def upsert_edge(edge: GraphEdgeRecord) -> None:
            current = edge_map.get(edge.edge_id)
            if current:
                updated = current.model_copy(
                    update=self._merge_dicts(current.model_dump(mode="python"), edge.model_dump(mode="python"))
                )
                edge_map[edge.edge_id] = updated
            else:
                edge_map[edge.edge_id] = edge
            graph.add_edge(
                edge_map[edge.edge_id].source_node_id,
                edge_map[edge.edge_id].target_node_id,
                key=edge_map[edge.edge_id].edge_id,
                **edge_map[edge.edge_id].model_dump(mode="python"),
            )

        for entity in payload.entities:
            node = self._entity_node(entity, document_id)
            upsert_node(node)

        for relation in payload.relations:
            source_node = self._ensure_entity_from_ref(relation.source_entity, document_id)
            target_node = self._ensure_entity_from_ref(relation.target_entity, document_id)
            upsert_node(source_node)
            upsert_node(target_node)
            relation_node = self._relation_node(relation, document_id)
            upsert_node(relation_node)
            upsert_edge(
                GraphEdgeRecord(
                    edge_id=relation.relation_id,
                    edge_type=relation.relation_type,
                    source_node_id=relation.source_entity_id,
                    target_node_id=relation.target_entity_id,
                    confidence=relation.confidence,
                    status=relation.status,
                    evidence_text=relation.evidence_text,
                    provenance=self._provenance_dict(
                        document_id=document_id,
                        source_module="relations",
                        source_id=relation.relation_id,
                        slice_id=relation.slice_id,
                        page=relation.page,
                        evidence_text=relation.evidence_text,
                        text_span=relation.text_span,
                        original_provenance=relation.provenance,
                    ),
                    payload=relation.model_dump(mode="json"),
                )
            )
            upsert_edge(
                GraphEdgeRecord(
                    edge_id=f"{relation.relation_id}:source",
                    edge_type=GraphEdgeType.relation_source,
                    source_node_id=relation_node.node_id,
                    target_node_id=source_node.node_id,
                    confidence=relation.confidence,
                    status=relation.status,
                    evidence_text=relation.evidence_text,
                    provenance=relation_node.provenance,
                    payload={"role": "source"},
                )
            )
            upsert_edge(
                GraphEdgeRecord(
                    edge_id=f"{relation.relation_id}:target",
                    edge_type=GraphEdgeType.relation_target,
                    source_node_id=relation_node.node_id,
                    target_node_id=target_node.node_id,
                    confidence=relation.confidence,
                    status=relation.status,
                    evidence_text=relation.evidence_text,
                    provenance=relation_node.provenance,
                    payload={"role": "target"},
                )
            )

        for item in payload.confidence_results:
            target = self._resolve_item_target(item.item_type, item.entity_id, item.relation_id)
            node = GraphNodeRecord(
                node_id=f"confidence:{item.item_id}",
                node_type=GraphNodeType.confidence_result,
                label=f"{item.item_type}:{item.item_id}",
                canonical_id=item.canonical_id or item.item_id,
                source_document_id=item.source_document_id or document_id,
                confidence=item.confidence,
                status=item.status or "candidate",
                provenance=self._provenance_dict(
                    document_id=item.source_document_id or document_id,
                    source_module="confidence",
                    source_id=item.item_id,
                    slice_id=item.slice_id,
                    page=item.page,
                    evidence_text=item.raw_text,
                    text_span=item.normalized_text,
                    original_provenance=item.provenance,
                ),
                payload=item.model_dump(mode="json"),
            )
            upsert_node(node)
            upsert_edge(
                GraphEdgeRecord(
                    edge_id=f"{item.item_id}:confidence_for",
                    edge_type=GraphEdgeType.confidence_for,
                    source_node_id=node.node_id,
                    target_node_id=target.node_id,
                    confidence=item.confidence,
                    status=item.status or "candidate",
                    evidence_text=item.raw_text or item.normalized_text,
                    provenance=node.provenance,
                    payload=item.model_dump(mode="json"),
                )
            )

        for item in payload.validation_results:
            target = self._resolve_validation_target(item.item_type, item.item_id)
            node = GraphNodeRecord(
                node_id=f"validation:{item.validation_id}",
                node_type=GraphNodeType.validation_result,
                label=f"{item.item_type}:{item.validation_status}",
                canonical_id=item.item_id,
                source_document_id=item.source_document_id or document_id,
                confidence=item.confidence or 0.0,
                status=item.validation_status,
                provenance=self._provenance_dict(
                    document_id=item.source_document_id or document_id,
                    source_module="validation",
                    source_id=item.validation_id,
                    slice_id=item.slice_id,
                    page=item.page,
                    evidence_text=item.validation_reason,
                    original_provenance=item.provenance,
                ),
                payload=item.model_dump(mode="json"),
            )
            upsert_node(node)
            upsert_edge(
                GraphEdgeRecord(
                    edge_id=f"{item.validation_id}:validation_for",
                    edge_type=GraphEdgeType.validation_for,
                    source_node_id=node.node_id,
                    target_node_id=target.node_id,
                    confidence=item.confidence or 0.0,
                    status=item.validation_status,
                    evidence_text=item.validation_reason,
                    provenance=node.provenance,
                    payload=item.model_dump(mode="json"),
                )
            )

        for item in payload.contradictions:
            node = GraphNodeRecord(
                node_id=item.contradiction_id,
                node_type=GraphNodeType.contradiction,
                label=item.conflict_reason or item.contradiction_type,
                canonical_id=item.contradiction_id,
                source_document_id=item.source_document_id or document_id,
                confidence=item.confidence,
                status=item.status,
                provenance=self._provenance_dict(
                    document_id=item.source_document_id or document_id,
                    source_module="contradictions",
                    source_id=item.contradiction_id,
                    slice_id=item.slice_id,
                    page=item.page,
                    evidence_text="; ".join(item.evidence_texts),
                    original_provenance=item.provenance,
                ),
                payload=item.model_dump(mode="json"),
            )
            upsert_node(node)
            for conflicting_item_id in item.conflicting_item_ids:
                target = self._resolve_any_target(conflicting_item_id)
                upsert_edge(
                    GraphEdgeRecord(
                        edge_id=f"{item.contradiction_id}:{conflicting_item_id}",
                        edge_type=GraphEdgeType.conflicts_with,
                        source_node_id=node.node_id,
                        target_node_id=target.node_id,
                        confidence=item.confidence,
                        status=item.status,
                        evidence_text="; ".join(item.evidence_texts) if item.evidence_texts else item.conflict_reason,
                        provenance=node.provenance,
                        payload=item.model_dump(mode="json"),
                    )
                )

        for item in payload.expert_review_results:
            node = GraphNodeRecord(
                node_id=item.review_id,
                node_type=GraphNodeType.expert_review,
                label=item.action,
                canonical_id=item.review_id,
                source_document_id=item.document_id or document_id,
                confidence=1.0 if item.human_approved else 0.5,
                status=item.new_status,
                provenance=self._provenance_dict(
                    document_id=item.document_id or document_id,
                    source_module="expert_review",
                    source_id=item.review_id,
                    slice_id=None,
                    page=None,
                    evidence_text=item.comment,
                    original_provenance=item.provenance,
                ),
                payload=item.model_dump(mode="json"),
            )
            upsert_node(node)
            target = self._resolve_review_target(item.target_type, item.target_id)
            upsert_edge(
                GraphEdgeRecord(
                    edge_id=f"{item.review_id}:review_of",
                    edge_type=GraphEdgeType.review_of,
                    source_node_id=node.node_id,
                    target_node_id=target.node_id,
                    confidence=1.0 if item.human_approved else 0.5,
                    status=item.new_status,
                    evidence_text=item.comment,
                    provenance=node.provenance,
                    payload=item.model_dump(mode="json"),
                )
            )
            if item.action == "resolve_contradiction":
                upsert_edge(
                    GraphEdgeRecord(
                        edge_id=f"{item.review_id}:resolves",
                        edge_type=GraphEdgeType.resolves,
                        source_node_id=node.node_id,
                        target_node_id=target.node_id,
                        confidence=1.0 if item.human_approved else 0.5,
                        status=item.new_status,
                        evidence_text=item.comment,
                        provenance=node.provenance,
                        payload={"resolution": item.resolution},
                    )
                )
            if item.selected_fact_version_id:
                version_target = self._resolve_fact_version_target(item.selected_fact_version_id)
                upsert_edge(
                    GraphEdgeRecord(
                        edge_id=f"{item.review_id}:selects_version",
                        edge_type=GraphEdgeType.selects_version,
                        source_node_id=node.node_id,
                        target_node_id=version_target.node_id,
                        confidence=1.0 if item.human_approved else 0.5,
                        status=item.new_status,
                        evidence_text=item.comment,
                        provenance=node.provenance,
                        payload=item.model_dump(mode="json"),
                    )
                )

        fact_anchors: dict[str, GraphNodeRecord] = {}
        version_nodes: dict[str, GraphNodeRecord] = {}
        for item in payload.fact_versions:
            fact_anchor = fact_anchors.get(item.fact_id)
            if fact_anchor is None:
                fact_anchor = GraphNodeRecord(
                    node_id=item.fact_id,
                    node_type=GraphNodeType.fact,
                    label=item.fact_id,
                    canonical_id=item.fact_id,
                    source_document_id=document_id,
                    confidence=1.0,
                    status=item.version_status,
                    provenance=self._provenance_dict(
                        document_id=document_id,
                        source_module="fact_versioning",
                        source_id=item.fact_id,
                        evidence_text=item.change_reason,
                    ),
                    payload={"fact_id": item.fact_id},
                )
                fact_anchors[item.fact_id] = fact_anchor
                upsert_node(fact_anchor)
            else:
                if item.version_status == "active":
                    fact_anchor = fact_anchor.model_copy(update={"status": "active"})
                    fact_anchors[item.fact_id] = fact_anchor
                    upsert_node(fact_anchor)
            version_node = GraphNodeRecord(
                node_id=item.version_id,
                node_type=GraphNodeType.fact_version,
                label=f"{item.fact_type}:{item.version_number}",
                canonical_id=item.fact_id,
                source_document_id=document_id,
                confidence=1.0,
                status=item.version_status,
                provenance=self._provenance_dict(
                    document_id=document_id,
                    source_module=item.source_module or "fact_versioning",
                    source_id=item.version_id,
                    evidence_text=item.change_reason,
                    original_provenance=item.provenance,
                ),
                payload=item.model_dump(mode="json"),
            )
            version_nodes[item.version_id] = version_node
            upsert_node(version_node)
            upsert_edge(
                GraphEdgeRecord(
                    edge_id=f"{item.version_id}:version_of",
                    edge_type=GraphEdgeType.version_of,
                    source_node_id=version_node.node_id,
                    target_node_id=fact_anchor.node_id,
                    confidence=1.0,
                    status=item.version_status,
                    evidence_text=item.change_reason,
                    provenance=version_node.provenance,
                    payload=item.model_dump(mode="json"),
                )
            )
            if item.previous_version_id:
                previous_target = self._resolve_fact_version_target(item.previous_version_id)
                upsert_edge(
                    GraphEdgeRecord(
                        edge_id=f"{item.version_id}:supersedes",
                        edge_type=GraphEdgeType.supersedes,
                        source_node_id=version_node.node_id,
                        target_node_id=previous_target.node_id,
                        confidence=1.0,
                        status=item.version_status,
                        evidence_text=item.change_reason,
                        provenance=version_node.provenance,
                        payload=item.model_dump(mode="json"),
                    )
                )

        nodes = list(node_map.values())
        edges = list(edge_map.values())
        nodes.sort(key=lambda item: item.node_id)
        edges.sort(key=lambda item: item.edge_id)
        by_node_type = Counter(self._enum_value(node.node_type) for node in nodes)
        by_edge_type = Counter(self._enum_value(edge.edge_type) for edge in edges)
        by_status = Counter(str(node.status) for node in nodes)
        conflicts_count = sum(
            1
            for node in nodes
            if self._enum_value(node.node_type) == GraphNodeType.contradiction.value or str(node.status) == "conflict_candidate"
        )
        human_approved_count = sum(1 for node in nodes if str(node.status) in {"green", "human_approved"})
        return GraphDocumentRecord(
            document_id=document_id,
            nodes_count=len(nodes),
            edges_count=len(edges),
            by_node_type=dict(by_node_type),
            by_edge_type=dict(by_edge_type),
            by_status=dict(by_status),
            conflicts_count=conflicts_count,
            human_approved_count=human_approved_count,
            nodes=nodes,
            edges=edges,
            source_metadata=dict(payload.extra),
        )

    def _entity_node(self, entity: GraphEntityInput, document_id: str) -> GraphNodeRecord:
        return GraphNodeRecord(
            node_id=entity.entity_id,
            node_type=GraphNodeType.entity,
            label=entity.raw_text or entity.normalized_text or entity.entity_type,
            canonical_id=entity.canonical_id,
            source_document_id=entity.source_document_id or document_id,
            confidence=entity.confidence,
            status=entity.status,
            provenance=self._provenance_dict(
                document_id=entity.source_document_id or document_id,
                source_module="entities",
                source_id=entity.entity_id,
                slice_id=entity.slice_id,
                page=entity.page,
                evidence_text=entity.raw_text or entity.source_text,
                text_span=entity.text_span,
                original_provenance=entity.provenance,
            ),
            payload=entity.model_dump(mode="json"),
        )

    def _relation_node(self, relation: GraphRelationInput, document_id: str) -> GraphNodeRecord:
        return GraphNodeRecord(
            node_id=relation.relation_id,
            node_type=GraphNodeType.relation,
            label=relation.relation_type,
            canonical_id=relation.relation_id,
            source_document_id=relation.source_document_id or document_id,
            confidence=relation.confidence,
            status=relation.status,
            provenance=self._provenance_dict(
                document_id=relation.source_document_id or document_id,
                source_module="relations",
                source_id=relation.relation_id,
                slice_id=relation.slice_id,
                page=relation.page,
                evidence_text=relation.evidence_text,
                text_span=relation.text_span,
                original_provenance=relation.provenance,
            ),
            payload=relation.model_dump(mode="json"),
        )

    def _ensure_entity_from_ref(self, entity: GraphEntityInput, document_id: str) -> GraphNodeRecord:
        return self._entity_node(entity, document_id)

    def _resolve_item_target(self, item_type: str, entity_id: str | None, relation_id: str | None) -> _TargetResolution:
        if relation_id:
            return _TargetResolution(node_id=relation_id, node_type="relation")
        if entity_id:
            return _TargetResolution(node_id=entity_id, node_type="entity")
        return _TargetResolution(node_id=f"{item_type}:unknown", node_type=item_type)

    def _resolve_any_target(self, item_id: str) -> _TargetResolution:
        return _TargetResolution(node_id=item_id, node_type="entity")

    def _resolve_validation_target(self, item_type: str, item_id: str) -> _TargetResolution:
        if item_type == "relation":
            return _TargetResolution(node_id=item_id, node_type="relation")
        if item_type == "entity":
            return _TargetResolution(node_id=item_id, node_type="entity")
        if item_type == "validation_result":
            return _TargetResolution(node_id=item_id, node_type="validation_result")
        if item_type == "confidence_result":
            return _TargetResolution(node_id=item_id, node_type="confidence_result")
        if item_type == "contradiction":
            return _TargetResolution(node_id=item_id, node_type="contradiction")
        if item_type == "expert_review":
            return _TargetResolution(node_id=item_id, node_type="expert_review")
        if item_type == "fact_version":
            return _TargetResolution(node_id=item_id, node_type="fact_version")
        if item_type == "fact":
            return _TargetResolution(node_id=item_id, node_type="fact")
        return _TargetResolution(node_id=item_id, node_type=item_type)

    def _resolve_review_target(self, target_type: str, target_id: str) -> _TargetResolution:
        if target_type == "entity":
            return _TargetResolution(node_id=target_id, node_type="entity")
        if target_type == "relation":
            return _TargetResolution(node_id=target_id, node_type="relation")
        if target_type == "validation_result":
            return _TargetResolution(node_id=target_id, node_type="validation_result")
        if target_type == "confidence_result":
            return _TargetResolution(node_id=target_id, node_type="confidence_result")
        if target_type == "contradiction":
            return _TargetResolution(node_id=target_id, node_type="contradiction")
        if target_type == "fact_version":
            return _TargetResolution(node_id=target_id, node_type="fact_version")
        if target_type == "claim":
            return _TargetResolution(node_id=target_id, node_type="claim")
        return _TargetResolution(node_id=target_id, node_type=target_type)

    def _resolve_fact_version_target(self, version_id: str) -> _TargetResolution:
        return _TargetResolution(node_id=version_id, node_type="fact_version")

    def _provenance_dict(
        self,
        *,
        document_id: str | None,
        source_module: str,
        source_id: str,
        slice_id: str | None = None,
        page: int | None = None,
        evidence_text: str | None = None,
        text_span: str | None = None,
        original_provenance: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        provenance = {
            "source_document_id": document_id,
            "source_module": source_module,
            "source_id": source_id,
            "slice_id": slice_id,
            "page": page,
            "evidence_text": evidence_text,
            "text_span": text_span,
        }
        if original_provenance:
            provenance["original_provenance"] = original_provenance
        return provenance

    def _record_to_graph(self, record: GraphDocumentRecord | None) -> nx.MultiDiGraph:
        graph = nx.MultiDiGraph()
        if record is None:
            return graph
        for node in record.nodes:
            graph.add_node(node.node_id, **node.model_dump(mode="python"))
        for edge in record.edges:
            graph.add_edge(edge.source_node_id, edge.target_node_id, key=edge.edge_id, **edge.model_dump(mode="python"))
        return graph

    def _merge_dicts(self, base: dict[str, Any], update: dict[str, Any]) -> dict[str, Any]:
        merged = dict(base)
        for key, value in update.items():
            if value is None:
                continue
            if isinstance(value, dict) and isinstance(merged.get(key), dict):
                merged[key] = self._merge_dicts(merged[key], value)
            else:
                merged[key] = value
        return merged

    def _aggregate_counts(self, summaries: list[dict[str, Any]], key: str) -> dict[str, int]:
        aggregate: Counter[str] = Counter()
        for summary in summaries:
            counts = summary.get(key)
            if isinstance(counts, dict):
                aggregate.update({str(name): int(value or 0) for name, value in counts.items()})
        return dict(aggregate)

    def _enum_value(self, value: Any) -> str:
        return getattr(value, "value", str(value))

    def _safe_component(self, value: str) -> str:
        normalized = str(value).strip()
        if not normalized:
            raise ValueError("value must not be empty")
        return quote(normalized, safe="-_.:@")

    def _export_graphml(self, graph: nx.MultiDiGraph) -> str:
        graphml_graph = nx.MultiDiGraph()
        for node_id, attrs in graph.nodes(data=True):
            graphml_graph.add_node(node_id, **{key: to_graphml_value(value) for key, value in attrs.items()})
        for source, target, key, attrs in graph.edges(keys=True, data=True):
            graphml_graph.add_edge(source, target, key=key, **{key_name: to_graphml_value(value) for key_name, value in attrs.items()})
        with NamedTemporaryFile("w", suffix=".graphml", delete=False, encoding="utf-8") as handle:
            temp_path = handle.name
        try:
            nx.write_graphml(graphml_graph, temp_path)
            return Path(temp_path).read_text(encoding="utf-8")
        finally:
            try:
                Path(temp_path).unlink(missing_ok=True)
            except Exception:
                pass

    def _export_cytoscape(self, record: GraphDocumentRecord) -> dict[str, Any]:
        elements = {
            "nodes": [
                {"data": node.model_dump(mode="json")}
                for node in record.nodes
            ],
            "edges": [
                {"data": edge.model_dump(mode="json")}
                for edge in record.edges
            ],
        }
        return {"elements": elements, "document_id": record.document_id}

    def _write_export_file(self, document_id: str, suffix: str, content: Any) -> Path:
        export_dir = self.settings.cache_dir / self._safe_component(document_id) / "exports"
        export_dir.mkdir(parents=True, exist_ok=True)
        path = export_dir / f"graph.{suffix if suffix != 'json' else 'json'}"
        if isinstance(content, str):
            path.write_text(content, encoding="utf-8")
        else:
            path.write_text(json_dumps(content), encoding="utf-8")
        return path


def json_dumps(value: Any) -> str:
    import json

    return json.dumps(value, ensure_ascii=False, indent=2, default=str)
