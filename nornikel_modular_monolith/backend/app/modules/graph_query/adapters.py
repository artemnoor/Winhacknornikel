from __future__ import annotations

from collections import Counter
from typing import Any

import networkx as nx

from backend.app.modules.graph.schemas import GraphDocumentRecord


def to_jsonable(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(key): to_jsonable(subvalue) for key, subvalue in value.items()}
    if isinstance(value, list):
        return [to_jsonable(item) for item in value]
    return value


def build_graph(record: GraphDocumentRecord) -> nx.MultiDiGraph:
    graph = nx.MultiDiGraph()
    for node in record.nodes:
        graph.add_node(node.node_id, **node.model_dump(mode="python"))
    for edge in record.edges:
        graph.add_edge(edge.source_node_id, edge.target_node_id, key=edge.edge_id, **edge.model_dump(mode="python"))
    return graph


def safe_status(value: Any) -> str:
    return getattr(value, "value", str(value))


def count_by(values: list[str]) -> dict[str, int]:
    return dict(Counter(values))


def unique(values: list[Any]) -> list[Any]:
    seen: set[Any] = set()
    result: list[Any] = []
    for value in values:
        marker = value if isinstance(value, (str, int, float, bool, tuple)) else str(value)
        if marker in seen:
            continue
        seen.add(marker)
        result.append(value)
    return result
