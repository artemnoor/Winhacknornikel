from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Any
from urllib.parse import quote

from .schemas import GraphDocumentRecord, GraphDocumentSummary, GraphEdgeRecord, GraphNodeRecord


class GraphDocumentNotFoundError(KeyError):
    pass


class GraphNodeNotFoundError(KeyError):
    pass


class GraphEdgeNotFoundError(KeyError):
    pass


@dataclass(frozen=True)
class StoredGraphPaths:
    root: Path
    record: Path
    summary: Path


class GraphRepository:
    def __init__(self, cache_dir: Path | str) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._node_index_path = self.cache_dir / "node_index.json"
        self._edge_index_path = self.cache_dir / "edge_index.json"
        self._node_index: dict[str, str] = self._load_index(self._node_index_path)
        self._edge_index: dict[str, str] = self._load_index(self._edge_index_path)

    def save(self, record: GraphDocumentRecord) -> GraphDocumentRecord:
        paths = self._paths(record.document_id)
        with self._lock:
            previous = self.get_document(record.document_id) if paths.record.exists() else None
            paths.root.mkdir(parents=True, exist_ok=True)
            paths.record.write_text(record.model_dump_json(), encoding="utf-8")
            paths.summary.write_text(
                GraphDocumentSummary(
                    document_id=record.document_id,
                    nodes_count=record.nodes_count,
                    edges_count=record.edges_count,
                    by_node_type=record.by_node_type,
                    by_edge_type=record.by_edge_type,
                    by_status=record.by_status,
                    conflicts_count=record.conflicts_count,
                    human_approved_count=record.human_approved_count,
                    reviewed_at=record.built_at,
                ).model_dump_json(),
                encoding="utf-8",
            )
            if previous is not None:
                for node in previous.nodes:
                    if self._node_index.get(node.node_id) == record.document_id:
                        self._node_index.pop(node.node_id, None)
                for edge in previous.edges:
                    if self._edge_index.get(edge.edge_id) == record.document_id:
                        self._edge_index.pop(edge.edge_id, None)
            for node in record.nodes:
                self._node_index[node.node_id] = record.document_id
            for edge in record.edges:
                self._edge_index[edge.edge_id] = record.document_id
            self._save_index(self._node_index_path, self._node_index)
            self._save_index(self._edge_index_path, self._edge_index)
        return record

    def get_document(self, document_id: str) -> GraphDocumentRecord:
        paths = self._paths(document_id)
        if not paths.record.exists():
            raise GraphDocumentNotFoundError(document_id)
        return GraphDocumentRecord.model_validate_json(paths.record.read_text(encoding="utf-8"))

    def get_node(self, node_id: str) -> GraphNodeRecord:
        document_id = self._node_index.get(node_id)
        if not document_id:
            self._rebuild_indexes()
            document_id = self._node_index.get(node_id)
        if not document_id:
            raise GraphNodeNotFoundError(node_id)
        record = self.get_document(document_id)
        for node in record.nodes:
            if node.node_id == node_id:
                return node
        raise GraphNodeNotFoundError(node_id)

    def get_edge(self, edge_id: str) -> GraphEdgeRecord:
        document_id = self._edge_index.get(edge_id)
        if not document_id:
            self._rebuild_indexes()
            document_id = self._edge_index.get(edge_id)
        if not document_id:
            raise GraphEdgeNotFoundError(edge_id)
        record = self.get_document(document_id)
        for edge in record.edges:
            if edge.edge_id == edge_id:
                return edge
        raise GraphEdgeNotFoundError(edge_id)

    def list_summaries(self) -> list[dict[str, Any]]:
        summaries: list[dict[str, Any]] = []
        for path in sorted(self.cache_dir.glob("*/summary.json")):
            try:
                summaries.append(json.loads(path.read_text(encoding="utf-8")))
            except Exception:
                continue
        return summaries

    def count(self) -> dict[str, int]:
        summaries = self.list_summaries()
        return {
            "documents": len(summaries),
            "nodes": sum(int(summary.get("nodes_count") or 0) for summary in summaries),
            "edges": sum(int(summary.get("edges_count") or 0) for summary in summaries),
            "conflicts": sum(int(summary.get("conflicts_count") or 0) for summary in summaries),
            "human_approved": sum(int(summary.get("human_approved_count") or 0) for summary in summaries),
        }

    def _paths(self, document_id: str) -> StoredGraphPaths:
        root = self.cache_dir / self._safe_component(document_id)
        return StoredGraphPaths(root=root, record=root / "graph.json", summary=root / "summary.json")

    def _load_index(self, path: Path) -> dict[str, str]:
        if not path.exists():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        return {str(key): str(value) for key, value in raw.items() if key and value} if isinstance(raw, dict) else {}

    def _save_index(self, path: Path, data: dict[str, str]) -> None:
        path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    def _safe_component(self, value: str) -> str:
        normalized = str(value).strip()
        if not normalized:
            raise ValueError("document_id must not be empty")
        return quote(normalized, safe="-_.:@")

    def _rebuild_indexes(self) -> None:
        rebuilt_nodes: dict[str, str] = {}
        rebuilt_edges: dict[str, str] = {}
        for summary in self.list_summaries():
            document_id = str(summary.get("document_id") or "")
            if not document_id:
                continue
            try:
                record = self.get_document(document_id)
            except GraphDocumentNotFoundError:
                continue
            for node in record.nodes:
                rebuilt_nodes[node.node_id] = document_id
            for edge in record.edges:
                rebuilt_edges[edge.edge_id] = document_id
        with self._lock:
            self._node_index = rebuilt_nodes
            self._edge_index = rebuilt_edges
            self._save_index(self._node_index_path, self._node_index)
            self._save_index(self._edge_index_path, self._edge_index)
