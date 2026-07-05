from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any, Iterable

import networkx as nx

from backend.app.modules.graph.schemas import GraphDocumentRecord, GraphDocumentSummary

from .adapters import build_graph, count_by, safe_status, to_jsonable, unique
from .config import GraphQuerySettings
from .repository import GraphQueryRepository
from .response import ModuleResponse, build_response
from .schemas import (
    GraphExplainRequest,
    GraphNeighborsRequest,
    GraphPathRequest,
    GraphQueryFilters,
    GraphQueryPreset,
    GraphQueryRequest,
    GraphQueryResult,
    GraphSubgraphRequest,
)


APPROVED_STATUSES = {"green", "human_approved"}
CONFLICT_STATUSES = {"conflict_candidate", "disputed"}
REJECTED_STATUSES = {"rejected"}
CHAIN_NODE_TYPES = {"Material", "Process", "Parameter", "Condition", "Result", "material", "process", "parameter", "condition", "result", "entity"}

# System node types that are hidden by default (knowledge-layer filter)
SYSTEM_NODE_TYPES = {"confidence_result", "validation_result", "contradiction", "relation"}

# Alias map for label-based lookup
ALIAS_MAP: dict[str, list[str]] = {
    "nickel": ["ni", "никель"],
    "copper": ["cu", "медь"],
    "cobalt": ["co", "кобальт"],
    "sulfur dioxide": ["so2", "so₂", "диоксид серы"],
    "heap leaching": ["кучное выщелачивание", "heap leach"],
    "leaching": ["выщелачивание", "leach"],
    "flotation": ["флотация"],
    "autoclave": ["автоклав"],
    "furnace": ["печь"],
    "catholyte": ["католит"],
    "ph": ["pH", "водородный показатель"],
    "temperature": ["температура", "temp"],
    "pressure": ["давление"],
}
ALIAS_REVERSE: dict[str, str] = {}
for canonical, aliases in ALIAS_MAP.items():
    for alias in aliases:
        ALIAS_REVERSE[alias.lower().strip()] = canonical
    ALIAS_REVERSE[canonical.lower().strip()] = canonical


@dataclass(frozen=True)
class _QueryBundle:
    record: GraphDocumentRecord
    graph: nx.MultiDiGraph


class GraphQueryService:
    def __init__(self, repository: GraphQueryRepository, settings: GraphQuerySettings | None = None) -> None:
        self.repository = repository
        self.settings = settings or GraphQuerySettings()

    def health(self) -> ModuleResponse:
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "module": self.settings.module_name,
                "healthy": True,
                "mode": "real" if self.settings.use_real_graph_query else "mock",
                "backend": "networkx",
            },
        )

    def status(self) -> ModuleResponse:
        counts = self.repository.count()
        summaries = self.repository.list_summaries()
        last_document = self._latest_summary(summaries)
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "mode": "real" if self.settings.use_real_graph_query else "mock",
                "cache_dir": str(self.settings.cache_dir),
                "graph_cache_dir": str(self.settings.graph_cache_dir),
                "documents_count": counts["documents"],
                "nodes_count": counts["nodes"],
                "edges_count": counts["edges"],
                "conflicts_count": counts["conflicts"],
                "human_approved_count": counts["human_approved"],
                "dependencies": ["fastapi", "pydantic", "networkx", "pytest"],
                "last_document": last_document.model_dump(mode="json") if last_document else None,
            },
        )

    def mock(self) -> ModuleResponse:
        return build_response(
            status="mock",
            version=self.settings.version,
            data={
                "mode": "fallback",
                "preset": "document_knowledge_map",
                "document_id": "mock-document",
                "nodes_count": 1,
                "edges_count": 0,
                "neighbors": [],
                "all_simple_paths": [],
                "shortest_path": [],
                "explain": {
                    "applied_filters": {},
                    "matched_nodes": [],
                    "matched_edges": [],
                    "evidence_texts": [],
                    "provenance": [],
                    "why_this_result": "mock fallback response",
                },
            },
        )

    def run(self, payload: GraphQueryRequest | None = None, **kwargs: Any) -> ModuleResponse:
        return self.query(payload, **kwargs)

    def query(self, payload: GraphQueryRequest | None = None, **kwargs: Any) -> ModuleResponse:
        request = self._coerce_request(GraphQueryRequest, payload, **kwargs)
        if not self.settings.use_real_graph_query and request is not None:
            return self.mock()
        return self._dispatch_query(request)

    def neighbors(self, payload: GraphNeighborsRequest | None = None, **kwargs: Any) -> ModuleResponse:
        request = self._coerce_request(GraphNeighborsRequest, payload, **kwargs)
        if not self.settings.use_real_graph_query and request is not None:
            return self.mock()
        bundle = self._load_bundle(request.document_id, request.graph_data)
        graph = self._filtered_graph(bundle.record, request.filters)
        neighbors, matched_edges = self._neighbors_for_node(graph, request.node_id, request.limit)
        explain = self._build_explain(
            record=bundle.record,
            query_type="neighbors",
            preset=None,
            filters=request.filters,
            matched_nodes=neighbors,
            matched_edges=matched_edges,
            evidence_texts=[edge.get("evidence_text") for edge in matched_edges if edge.get("evidence_text")],
            why="Found adjacent nodes using the filtered graph.",
        )
        return self._build_result(
            query_type="neighbors",
            preset=None,
            document_id=bundle.record.document_id,
            node_id=request.node_id,
            nodes=neighbors,
            edges=matched_edges,
            explain=explain,
            neighbors=neighbors,
        )

    def path(self, payload: GraphPathRequest | None = None, **kwargs: Any) -> ModuleResponse:
        request = self._coerce_request(GraphPathRequest, payload, **kwargs)
        if not self.settings.use_real_graph_query and request is not None:
            return self.mock()
        bundle = self._load_bundle(request.document_id, request.graph_data)
        graph = self._filtered_graph(bundle.record, request.filters)
        path_data = self._path_for_graph(graph, request.source_node_id, request.target_node_id, request.max_depth, request.all_simple_paths_limit)
        explain = self._build_explain(
            record=bundle.record,
            query_type="path",
            preset=None,
            filters=request.filters,
            matched_nodes=path_data["nodes"],
            matched_edges=path_data["edges"],
            evidence_texts=path_data["evidence_texts"],
            why="Shortest and simple paths were computed over the filtered graph.",
        )
        return self._build_result(
            query_type="path",
            preset=None,
            document_id=bundle.record.document_id,
            source_node_id=request.source_node_id,
            target_node_id=request.target_node_id,
            nodes=path_data["nodes"],
            edges=path_data["edges"],
            explain=explain,
            shortest_path=path_data["shortest_path"],
            all_simple_paths=path_data["all_simple_paths"],
        )

    def subgraph(self, payload: GraphSubgraphRequest | None = None, **kwargs: Any) -> ModuleResponse:
        request = self._coerce_request(GraphSubgraphRequest, payload, **kwargs)
        if not self.settings.use_real_graph_query and request is not None:
            return self.mock()
        bundle = self._load_bundle(request.document_id, request.graph_data)
        nodes, edges = self._subgraph_for_request(bundle.record, request)
        explain = self._build_explain(
            record=bundle.record,
            query_type="subgraph",
            preset=self._preset_name(request.preset),
            filters=request.filters,
            matched_nodes=nodes,
            matched_edges=edges,
            evidence_texts=[edge.get("evidence_text") for edge in edges if edge.get("evidence_text")],
            why="Selected a filtered subgraph for the requested document or preset.",
        )
        return self._build_result(
            query_type="subgraph",
            preset=self._preset_name(request.preset),
            document_id=bundle.record.document_id,
            nodes=nodes,
            edges=edges,
            explain=explain,
        )

    def explain(self, payload: GraphExplainRequest | None = None, **kwargs: Any) -> ModuleResponse:
        request = self._coerce_request(GraphExplainRequest, payload, **kwargs)
        if not self.settings.use_real_graph_query and request is not None:
            return self.mock()
        result = self.query(
            GraphQueryRequest(
                query_type=request.query_type,
                preset=request.preset,
                document_id=request.document_id,
                node_id=request.node_id,
                source_node_id=request.source_node_id,
                target_node_id=request.target_node_id,
                graph_data=request.graph_data,
                filters=request.filters,
                limit=request.limit,
                max_depth=request.max_depth,
                all_simple_paths_limit=request.all_simple_paths_limit,
            )
        )
        explain = dict(result.data.get("explain") or {})
        explain.setdefault("applied_filters", request.filters.model_dump(mode="json"))
        return build_response(
            status=result.status,
            version=self.settings.version,
            data={
                "query_type": result.data.get("query_type"),
                "preset": result.data.get("preset"),
                "document_id": result.data.get("document_id"),
                "applied_filters": explain.get("applied_filters", {}),
                "matched_nodes": explain.get("matched_nodes", []),
                "matched_edges": explain.get("matched_edges", []),
                "evidence_texts": explain.get("evidence_texts", []),
                "provenance": explain.get("provenance", []),
                "why_this_result": explain.get("why_this_result", ""),
                "explain": explain,
            },
        )

    def get_document(self, document_id: str) -> ModuleResponse:
        record = self.repository.get_document(document_id)
        return build_response(status="ok", version=self.settings.version, data=record.model_dump(mode="json"))

    def _dispatch_query(self, request: GraphQueryRequest) -> ModuleResponse:
        if request.query_type == "neighbors":
            return self.neighbors(
                GraphNeighborsRequest(
                    query_type=request.query_type,
                    preset=request.preset,
                    document_id=request.document_id,
                    node_id=request.node_id or "",
                    graph_data=request.graph_data,
                    filters=request.filters,
                    limit=request.limit,
                    max_depth=request.max_depth,
                    all_simple_paths_limit=request.all_simple_paths_limit,
                )
            )
        if request.query_type == "path":
            return self.path(
                GraphPathRequest(
                    query_type=request.query_type,
                    preset=request.preset,
                    document_id=request.document_id,
                    source_node_id=request.source_node_id or "",
                    target_node_id=request.target_node_id or "",
                    graph_data=request.graph_data,
                    filters=request.filters,
                    limit=request.limit,
                    max_depth=request.max_depth,
                    all_simple_paths_limit=request.all_simple_paths_limit,
                )
            )
        if request.query_type == "subgraph":
            return self.subgraph(
                GraphSubgraphRequest(
                    query_type=request.query_type,
                    preset=request.preset,
                    document_id=request.document_id,
                    node_id=request.node_id,
                    graph_data=request.graph_data,
                    filters=request.filters,
                    limit=request.limit,
                    max_depth=request.max_depth,
                    all_simple_paths_limit=request.all_simple_paths_limit,
                )
            )
        if request.query_type == "explain":
            return self.explain(
                GraphExplainRequest(
                    query_type=request.query_type,
                    preset=request.preset,
                    document_id=request.document_id,
                    node_id=request.node_id,
                    source_node_id=request.source_node_id,
                    target_node_id=request.target_node_id,
                    graph_data=request.graph_data,
                    filters=request.filters,
                    limit=request.limit,
                    max_depth=request.max_depth,
                    all_simple_paths_limit=request.all_simple_paths_limit,
                )
            )
        if request.preset:
            return self._preset_query(request)
        return self.subgraph(
            GraphSubgraphRequest(
                query_type="subgraph",
                preset=request.preset,
                document_id=request.document_id,
                node_id=request.node_id,
                graph_data=request.graph_data,
                filters=request.filters,
                limit=request.limit,
                max_depth=request.max_depth,
                all_simple_paths_limit=request.all_simple_paths_limit,
            )
        )

    def _preset_query(self, request: GraphQueryRequest) -> ModuleResponse:
        preset = self._preset_name(request.preset)
        bundle = self._load_bundle(request.document_id, request.graph_data)
        graph = self._filtered_graph(bundle.record, request.filters)
        if preset == GraphQueryPreset.material_process_chain.value:
            nodes, edges = self._preset_material_process_chain(bundle.record, graph, request)
        elif preset == GraphQueryPreset.conflict_areas.value:
            nodes, edges = self._preset_conflict_areas(bundle.record, graph, request)
        elif preset == GraphQueryPreset.human_approved_paths.value:
            nodes, edges = self._preset_human_approved_paths(bundle.record, graph, request)
        else:
            nodes, edges = self._preset_document_knowledge_map(bundle.record, graph, request)
        explain = self._build_explain(
            record=bundle.record,
            query_type="preset",
            preset=preset,
            filters=request.filters,
            matched_nodes=nodes,
            matched_edges=edges,
            evidence_texts=[edge.get("evidence_text") for edge in edges if edge.get("evidence_text")],
            why=f"Preset '{preset}' selected the relevant graph slice.",
        )
        return self._build_result(
            query_type="preset",
            preset=preset,
            document_id=bundle.record.document_id,
            nodes=nodes,
            edges=edges,
            explain=explain,
        )

    def _load_bundle(self, document_id: str | None, graph_data: dict[str, Any] | None) -> _QueryBundle:
        if graph_data is not None:
            record = GraphDocumentRecord.model_validate(graph_data)
            return _QueryBundle(record=record, graph=build_graph(record))
        if not document_id:
            raise ValueError("document_id is required when graph_data is not provided")
        bundle = self.repository.load_document(document_id)
        return _QueryBundle(record=bundle.record, graph=build_graph(bundle.record))

    def _filtered_graph(self, record: GraphDocumentRecord, filters: GraphQueryFilters) -> nx.MultiDiGraph:
        graph = build_graph(record)
        nodes = self._filtered_nodes(record, filters)
        allowed_node_ids = {node["node_id"] for node in nodes}
        graph = graph.subgraph(allowed_node_ids).copy()
        edges = self._filtered_edges(record, filters, allowed_node_ids)
        allowed_edge_ids = {edge["edge_id"] for edge in edges}
        to_remove: list[tuple[str, str, str]] = []
        for source, target, key, data in graph.edges(keys=True, data=True):
            if str(data.get("edge_id")) not in allowed_edge_ids:
                to_remove.append((source, target, key))
        for source, target, key in to_remove:
            graph.remove_edge(source, target, key=key)
        return graph

    def _filtered_nodes(self, record: GraphDocumentRecord, filters: GraphQueryFilters) -> list[dict[str, Any]]:
        nodes: list[dict[str, Any]] = []
        for node in record.nodes:
            if not self._node_matches(node.model_dump(mode="json"), filters):
                continue
            nodes.append(node.model_dump(mode="json"))
        return nodes

    def _filtered_edges(
        self,
        record: GraphDocumentRecord,
        filters: GraphQueryFilters,
        allowed_node_ids: set[str],
    ) -> list[dict[str, Any]]:
        edges: list[dict[str, Any]] = []
        for edge in record.edges:
            edge_dict = edge.model_dump(mode="json")
            if edge_dict["source_node_id"] not in allowed_node_ids or edge_dict["target_node_id"] not in allowed_node_ids:
                continue
            if not self._edge_matches(edge_dict, filters):
                continue
            edges.append(edge_dict)
        return edges

    def _node_matches(self, node: dict[str, Any], filters: GraphQueryFilters) -> bool:
        status = safe_status(node.get("status"))
        node_type = str(node.get("node_type") or "")
        payload = node.get("payload") or {}
        business_types = {
            node_type,
            str(node.get("label") or ""),
            str(payload.get("entity_type") or ""),
            str(payload.get("fact_type") or ""),
            str(payload.get("relation_type") or ""),
            str(payload.get("validation_status") or ""),
            str(payload.get("contradiction_type") or ""),
            str(payload.get("action") or ""),
        }
        confidence = float(node.get("confidence") or 0.0)
        if filters.node_type and not business_types.intersection(set(filters.node_type)):
            return False
        if filters.status and status not in set(filters.status):
            return False
        if filters.min_confidence is not None and confidence < filters.min_confidence:
            return False
        if not filters.include_conflicts and (status in CONFLICT_STATUSES or node_type == "contradiction"):
            return False
        if not filters.include_rejected and status in REJECTED_STATUSES:
            return False
        if filters.only_human_approved and status not in APPROVED_STATUSES:
            return False
        return True

    def _edge_matches(self, edge: dict[str, Any], filters: GraphQueryFilters) -> bool:
        status = safe_status(edge.get("status"))
        edge_type = str(edge.get("edge_type") or "")
        confidence = float(edge.get("confidence") or 0.0)
        if filters.edge_type and edge_type not in set(filters.edge_type):
            return False
        if filters.status and status not in set(filters.status):
            return False
        if filters.min_confidence is not None and confidence < filters.min_confidence:
            return False
        if not filters.include_conflicts and (status in CONFLICT_STATUSES or edge_type == "conflicts_with"):
            return False
        if not filters.include_rejected and status in REJECTED_STATUSES:
            return False
        if filters.only_human_approved and status not in APPROVED_STATUSES:
            return False
        return True

    def _resolve_node_id(self, graph: nx.MultiDiGraph, node_id_or_label: str) -> str | None:
        """Resolve a node_id or label to an actual graph node_id.

        Tries in order:
        1. Exact node_id match
        2. Label match (case-insensitive)
        3. Alias resolution (nickel = Ni = никель)
        4. Partial label match
        """
        if not node_id_or_label:
            return None

        # 1. Exact match
        if node_id_or_label in graph:
            return node_id_or_label

        label_lower = node_id_or_label.lower().strip()

        # 2. Alias resolution
        canonical = ALIAS_REVERSE.get(label_lower, label_lower)

        # 3. Search by label/raw_text/normalized_text
        for nid, attrs in graph.nodes(data=True):
            node_label = (attrs.get("label") or attrs.get("raw_text") or attrs.get("normalized_text") or "").lower().strip()
            if node_label == label_lower or node_label == canonical:
                return nid
            # Check aliases
            for alias_list in ALIAS_MAP.values():
                for alias in alias_list:
                    if alias.lower() == node_label and alias.lower() in [label_lower, canonical]:
                        return nid

        # 4. Partial match (contains)
        for nid, attrs in graph.nodes(data=True):
            node_label = (attrs.get("label") or attrs.get("raw_text") or "").lower().strip()
            if node_label and (label_lower in node_label or canonical in node_label):
                return nid

        return None

    def _neighbors_for_node(
        self,
        graph: nx.MultiDiGraph,
        node_id: str,
        limit: int,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        # Resolve alias/label to actual node_id
        resolved_id = self._resolve_node_id(graph, node_id)
        if resolved_id is None:
            # No matching node found — return empty
            return [], []
        if resolved_id not in graph:
            return [], []
        neighbor_ids = list(dict.fromkeys([*graph.predecessors(resolved_id), *graph.successors(resolved_id)]))
        nodes: list[dict[str, Any]] = []
        edges: list[dict[str, Any]] = []
        # Filter system nodes FIRST, then apply limit
        for neighbor_id in neighbor_ids:
            node_data = dict(graph.nodes[neighbor_id])
            # Filter out system nodes (confidence_result, validation_result, contradiction, relation)
            if node_data.get("node_type") in SYSTEM_NODE_TYPES:
                continue
            nodes.append(to_jsonable(node_data))
            edges.extend(self._connecting_edges(graph, resolved_id, neighbor_id))
            if len(nodes) >= limit:
                break
        return unique(nodes), unique(edges)

    def _path_for_graph(
        self,
        graph: nx.MultiDiGraph,
        source_node_id: str,
        target_node_id: str,
        max_depth: int,
        limit: int,
    ) -> dict[str, Any]:
        if source_node_id not in graph or target_node_id not in graph:
            raise KeyError(f"{source_node_id}->{target_node_id}")
        simple = nx.Graph()
        for node_id, attrs in graph.nodes(data=True):
            simple.add_node(node_id, **attrs)
        for source, target, attrs in graph.edges(data=True):
            simple.add_edge(source, target, **attrs)
        shortest_path: list[str] = []
        all_paths: list[list[str]] = []
        if nx.has_path(simple, source_node_id, target_node_id):
            shortest_path = nx.shortest_path(simple, source_node_id, target_node_id)
            for path in nx.all_simple_paths(simple, source_node_id, target_node_id, cutoff=max_depth):
                all_paths.append(path)
                if len(all_paths) >= limit:
                    break
        nodes = [to_jsonable(dict(graph.nodes[node_id])) for node_id in unique([*shortest_path, *self._flatten_paths(all_paths)]) if node_id in graph]
        edges = self._edges_for_paths(graph, all_paths or ([shortest_path] if shortest_path else []))
        evidence_texts = [edge.get("evidence_text") for edge in edges if edge.get("evidence_text")]
        return {
            "nodes": unique(nodes),
            "edges": unique(edges),
            "shortest_path": shortest_path,
            "all_simple_paths": all_paths,
            "evidence_texts": unique(evidence_texts),
        }

    def _subgraph_for_request(
        self,
        record: GraphDocumentRecord,
        request: GraphSubgraphRequest,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        preset = self._preset_name(request.preset)
        graph = self._filtered_graph(record, request.filters)
        if preset == GraphQueryPreset.material_process_chain.value:
            nodes, edges = self._preset_material_process_chain(record, graph, request)
        elif preset == GraphQueryPreset.conflict_areas.value:
            nodes, edges = self._preset_conflict_areas(record, graph, request)
        elif preset == GraphQueryPreset.human_approved_paths.value:
            nodes, edges = self._preset_human_approved_paths(record, graph, request)
        elif preset == GraphQueryPreset.document_knowledge_map.value:
            nodes, edges = self._preset_document_knowledge_map(record, graph, request)
        else:
            nodes, edges = self._nodes_and_edges_from_graph(graph)
        return nodes, edges

    def _preset_material_process_chain(
        self,
        record: GraphDocumentRecord,
        graph: nx.MultiDiGraph,
        request: GraphQueryRequest,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        seed_ids = []
        if request.node_id:
            seed_ids = [request.node_id]
        else:
            for node in record.nodes:
                payload = node.payload or {}
                business_type = str(payload.get("entity_type") or payload.get("fact_type") or node.label or "")
                if business_type == "Material" or str(node.node_type) == "entity" and "material" in business_type.lower():
                    seed_ids.append(node.node_id)
        if not seed_ids:
            seed_ids = [node.node_id for node in record.nodes if str(node.node_type) == "entity"]
        collected = self._collect_around_seeds(graph, seed_ids, request.max_depth, allowed_types=CHAIN_NODE_TYPES)
        return self._nodes_and_edges_from_ids(graph, collected)

    def _preset_conflict_areas(
        self,
        record: GraphDocumentRecord,
        graph: nx.MultiDiGraph,
        request: GraphQueryRequest,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        seeds = [node.node_id for node in record.nodes if safe_status(node.status) in CONFLICT_STATUSES or str(node.node_type) == "contradiction"]
        collected = self._collect_around_seeds(graph, seeds, max(request.max_depth, 2))
        return self._nodes_and_edges_from_ids(graph, collected)

    def _preset_human_approved_paths(
        self,
        record: GraphDocumentRecord,
        graph: nx.MultiDiGraph,
        request: GraphQueryRequest,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        seeds = [node.node_id for node in record.nodes if safe_status(node.status) in APPROVED_STATUSES]
        collected = self._collect_around_seeds(graph, seeds, max(request.max_depth, 2))
        filtered = [node_id for node_id in collected if safe_status(graph.nodes[node_id].get("status")) in APPROVED_STATUSES or str(graph.nodes[node_id].get("node_type")) in {"expert_review", "fact_version", "fact"}]
        if not filtered:
            filtered = seeds
        return self._nodes_and_edges_from_ids(graph, filtered)

    def _preset_document_knowledge_map(
        self,
        record: GraphDocumentRecord,
        graph: nx.MultiDiGraph,
        request: GraphQueryRequest,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        if request.node_id and request.node_id in graph:
            collected = self._collect_around_seeds(graph, [request.node_id], request.max_depth)
            return self._nodes_and_edges_from_ids(graph, collected)
        return self._nodes_and_edges_from_graph(graph)

    def _collect_around_seeds(
        self,
        graph: nx.MultiDiGraph,
        seeds: list[str],
        max_depth: int,
        allowed_types: set[str] | None = None,
    ) -> list[str]:
        collected: list[str] = []
        seen: set[str] = set()
        for seed in seeds:
            if seed not in graph:
                continue
            for node_id, depth in nx.single_source_shortest_path_length(nx.Graph(graph), seed, cutoff=max_depth).items():
                if node_id in seen:
                    continue
                if allowed_types is not None:
                    node_data = graph.nodes[node_id]
                    payload = node_data.get("payload") or {}
                    node_type = str(node_data.get("node_type"))
                    entity_type = str(payload.get("entity_type") or payload.get("fact_type") or payload.get("relation_type") or node_data.get("label") or "")
                    if node_type not in allowed_types and entity_type not in allowed_types:
                        continue
                seen.add(node_id)
                collected.append(node_id)
        return collected

    def _nodes_and_edges_from_ids(self, graph: nx.MultiDiGraph, node_ids: Iterable[str]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        node_ids_set = set(node_ids)
        nodes = [to_jsonable(dict(graph.nodes[node_id])) for node_id in node_ids if node_id in graph]
        edges = []
        for source, target, data in graph.edges(data=True):
            if source in node_ids_set and target in node_ids_set:
                edges.append(to_jsonable(dict(data)))
        return unique(nodes), unique(edges)

    def _nodes_and_edges_from_graph(self, graph: nx.MultiDiGraph) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        return (
            [to_jsonable(dict(attrs)) for _, attrs in graph.nodes(data=True)],
            [to_jsonable(dict(attrs)) for _, _, attrs in graph.edges(data=True)],
        )

    def _connecting_edges(self, graph: nx.MultiDiGraph, source_id: str, target_id: str) -> list[dict[str, Any]]:
        edges: list[dict[str, Any]] = []
        for attrs in graph.get_edge_data(source_id, target_id, default={}).values():
            edges.append(to_jsonable(dict(attrs)))
        for attrs in graph.get_edge_data(target_id, source_id, default={}).values():
            edges.append(to_jsonable(dict(attrs)))
        return edges

    def _edges_for_paths(self, graph: nx.MultiDiGraph, paths: list[list[str]]) -> list[dict[str, Any]]:
        edges: list[dict[str, Any]] = []
        for path in paths:
            for source, target in zip(path, path[1:]):
                edges.extend(self._connecting_edges(graph, source, target))
        return unique(edges)

    def _flatten_paths(self, paths: list[list[str]]) -> list[str]:
        flattened: list[str] = []
        for path in paths:
            flattened.extend(path)
        return flattened

    def _latest_summary(self, summaries: list[dict[str, Any]]) -> GraphDocumentSummary | None:
        if not summaries:
            return None
        summaries = sorted(
            summaries,
            key=lambda item: str(item.get("reviewed_at") or item.get("built_at") or item.get("document_id") or ""),
            reverse=True,
        )
        summary = summaries[0]
        try:
            return GraphDocumentSummary.model_validate(summary)
        except Exception:
            return None

    def _build_explain(
        self,
        *,
        record: GraphDocumentRecord,
        query_type: str,
        preset: str | None,
        filters: GraphQueryFilters,
        matched_nodes: list[dict[str, Any]],
        matched_edges: list[dict[str, Any]],
        evidence_texts: list[str],
        why: str,
    ) -> dict[str, Any]:
        provenance = [node.get("provenance") for node in matched_nodes if node.get("provenance")]
        provenance.extend(edge.get("provenance") for edge in matched_edges if edge.get("provenance"))
        return {
            "query_type": query_type,
            "preset": preset,
            "document_id": record.document_id,
            "applied_filters": filters.model_dump(mode="json"),
            "matched_nodes": matched_nodes,
            "matched_edges": matched_edges,
            "evidence_texts": unique([text for text in evidence_texts if text]),
            "provenance": unique([item for item in provenance if item]),
            "why_this_result": why,
        }

    def _build_result(
        self,
        *,
        query_type: str,
        preset: str | None,
        document_id: str | None,
        node_id: str | None = None,
        source_node_id: str | None = None,
        target_node_id: str | None = None,
        nodes: list[dict[str, Any]],
        edges: list[dict[str, Any]],
        explain: dict[str, Any],
        shortest_path: list[str] | None = None,
        all_simple_paths: list[list[str]] | None = None,
        neighbors: list[dict[str, Any]] | None = None,
    ) -> ModuleResponse:
        payload = GraphQueryResult(
            query_type=query_type,
            preset=preset,
            document_id=document_id,
            node_id=node_id,
            source_node_id=source_node_id,
            target_node_id=target_node_id,
            nodes=nodes,
            edges=edges,
            nodes_count=len(nodes),
            edges_count=len(edges),
            matched_nodes=explain.get("matched_nodes", []),
            matched_edges=explain.get("matched_edges", []),
            shortest_path=shortest_path or [],
            all_simple_paths=all_simple_paths or [],
            neighbors=neighbors or [],
            applied_filters=explain.get("applied_filters", {}),
            evidence_texts=explain.get("evidence_texts", []),
            provenance=explain.get("provenance", []),
            why_this_result=explain.get("why_this_result", ""),
            explain=explain,
        )
        return build_response(
            status="real",
            version=self.settings.version,
            data=payload.model_dump(mode="json"),
            confidence=100.0 if nodes or edges else 50.0,
        )

    def _preset_name(self, value: GraphQueryPreset | str | None) -> str | None:
        if value is None:
            return None
        return getattr(value, "value", str(value))

    def _coerce_request(self, request_type: type[GraphQueryRequest], payload: GraphQueryRequest | None, **kwargs: Any) -> GraphQueryRequest:
        if payload is not None:
            return payload
        return request_type(**kwargs)
