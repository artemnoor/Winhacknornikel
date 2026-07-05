from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from backend.app.modules.graph.repository import GraphDocumentNotFoundError, GraphRepository
from backend.app.modules.graph.schemas import GraphDocumentRecord, GraphDocumentSummary


@dataclass(frozen=True)
class GraphQueryDocumentBundle:
    record: GraphDocumentRecord
    summary: GraphDocumentSummary | None = None


class GraphQueryRepository:
    def __init__(self, cache_dir: Path | str, graph_cache_dir: Path | str) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.graph_repository = GraphRepository(cache_dir=graph_cache_dir)

    def load_document(self, document_id: str, graph_data: dict[str, Any] | GraphDocumentRecord | None = None) -> GraphQueryDocumentBundle:
        if graph_data is not None:
            record = graph_data if isinstance(graph_data, GraphDocumentRecord) else GraphDocumentRecord.model_validate(graph_data)
            return GraphQueryDocumentBundle(record=record)
        record = self.graph_repository.get_document(document_id)
        summary = self._load_summary(document_id)
        return GraphQueryDocumentBundle(record=record, summary=summary)

    def get_document(self, document_id: str) -> GraphDocumentRecord:
        return self.graph_repository.get_document(document_id)

    def list_summaries(self) -> list[dict[str, Any]]:
        return self.graph_repository.list_summaries()

    def count(self) -> dict[str, int]:
        return self.graph_repository.count()

    def _load_summary(self, document_id: str) -> GraphDocumentSummary | None:
        try:
            bundle = self.graph_repository.get_document(document_id)
        except GraphDocumentNotFoundError:
            return None
        return GraphDocumentSummary(
            document_id=bundle.document_id,
            nodes_count=bundle.nodes_count,
            edges_count=bundle.edges_count,
            by_node_type=bundle.by_node_type,
            by_edge_type=bundle.by_edge_type,
            by_status=bundle.by_status,
            conflicts_count=bundle.conflicts_count,
            human_approved_count=bundle.human_approved_count,
        )
