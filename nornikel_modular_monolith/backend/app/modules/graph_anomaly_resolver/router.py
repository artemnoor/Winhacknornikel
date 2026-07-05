"""Graph Anomaly Resolver router."""
from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel, Field
from typing import Any
from app.modules._shared.response import build_response
from app.modules.graph_anomaly_resolver.service import GraphAnomalyResolverService

router = APIRouter(prefix="/api/v1/graph_anomaly_resolver", tags=["graph_anomaly_resolver"])


class ResolveRequest(BaseModel):
    document_id: str
    entities: list[dict[str, Any]] = Field(default_factory=list)
    relations: list[dict[str, Any]] = Field(default_factory=list)
    slices: list[dict[str, Any]] = Field(default_factory=list)


@router.get("/health")
def health():
    return build_response(status="ok", version="1.0.0", data={"module": "graph_anomaly_resolver", "healthy": True})


@router.post("/resolve")
def resolve(payload: ResolveRequest):
    service = GraphAnomalyResolverService()
    result = service.resolve(
        entities=payload.entities,
        relations=payload.relations,
        slices=payload.slices,
        document_id=payload.document_id,
    )
    return build_response(status="ok", version="1.0.0", data=result)
