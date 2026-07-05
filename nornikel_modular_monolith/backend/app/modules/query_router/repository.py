from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Any

from .schemas import QueryRouteDecision


@dataclass(frozen=True)
class QueryRouterStorePaths:
    root: Path
    routes: Path


class QueryRouterRepository:
    def __init__(self, cache_dir: Path | str) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._paths = QueryRouterStorePaths(
            root=self.cache_dir,
            routes=self.cache_dir / "routes.json",
        )
        self._routes: list[dict[str, Any]] = self._load_routes()

    def save_route(self, decision: QueryRouteDecision) -> QueryRouteDecision:
        with self._lock:
            self._routes.append(decision.model_dump(mode="json"))
            self._persist_routes()
        return decision

    def count(self) -> int:
        return len(self._routes)

    def last_route(self) -> QueryRouteDecision | None:
        if not self._routes:
            return None
        return QueryRouteDecision.model_validate(self._routes[-1])

    def _load_routes(self) -> list[dict[str, Any]]:
        if not self._paths.routes.exists():
            return []
        try:
            raw = json.loads(self._paths.routes.read_text(encoding="utf-8"))
        except Exception:
            return []
        if isinstance(raw, list):
            return [item for item in raw if isinstance(item, dict)]
        return []

    def _persist_routes(self) -> None:
        self._paths.routes.write_text(json.dumps(self._routes, ensure_ascii=False, default=str, indent=2), encoding="utf-8")
