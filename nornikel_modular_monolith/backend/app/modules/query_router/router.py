from __future__ import annotations

from fastapi import APIRouter, Depends
from app.modules._shared.cache import StatusCache

from .dependencies import get_query_router_service
from .response import ModuleResponse
from .schemas import QueryRouteRequest
from .service import QueryRouterService


_status_cache = StatusCache(ttl_seconds=5.0)

def get_query_router_router() -> APIRouter:
    router = APIRouter(prefix="/api/v1/query_router", tags=["query_router"])

    @router.get("/health", response_model=ModuleResponse)
    def health(service: QueryRouterService = Depends(get_query_router_service)) -> ModuleResponse:
        return service.health()

    @router.get("/status", response_model=ModuleResponse)
    def status(service: QueryRouterService = Depends(get_query_router_service)) -> ModuleResponse:
        return _status_cache.get_or_compute("query_router", service.status)

    # Base contract: /mock endpoint (added by integrator — agent 2 omitted it).
    @router.get("/mock", response_model=ModuleResponse)
    def mock(service: QueryRouterService = Depends(get_query_router_service)) -> ModuleResponse:
        return service.mock()

    # Base contract: /run endpoint (added by integrator — agent 2 only had /route).
    # /run delegates to /route since route is the primary operation.
    @router.post("/run", response_model=ModuleResponse)
    def run(payload: QueryRouteRequest, service: QueryRouterService = Depends(get_query_router_service)) -> ModuleResponse:
        return service.route(payload)

    @router.post("/route", response_model=ModuleResponse)
    def route(payload: QueryRouteRequest, service: QueryRouterService = Depends(get_query_router_service)) -> ModuleResponse:
        return service.route(payload)

    @router.post("/run-query", response_model=ModuleResponse)
    def run_query(payload: QueryRouteRequest, service: QueryRouterService = Depends(get_query_router_service)) -> ModuleResponse:
        return service.run_query(payload)

    return router
