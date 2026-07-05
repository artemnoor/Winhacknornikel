from __future__ import annotations

from collections import Counter
from datetime import date, datetime
from typing import Any

from .adapters import normalize_text, snippet_from_text, tokenize_text, unique
from .config import SearchSettings
from .repository import SearchDocumentNotFoundError, SearchRepository
from .response import ModuleResponse, build_response
from .schemas import (
    SearchDocumentRecord,
    SearchDocumentView,
    SearchFilters,
    SearchIndexRequest,
    SearchItemInput,
    SearchMockData,
    SearchQueryRequest,
    SearchResultItem,
    SearchStatsData,
)


class SearchService:
    def __init__(self, repository: SearchRepository, settings: SearchSettings | None = None) -> None:
        self.repository = repository
        self.settings = settings or SearchSettings()

    def health(self) -> ModuleResponse:
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "module": self.settings.module_name,
                "healthy": True,
                "mode": "real" if self.settings.use_real_search else "mock",
                "backend": self.settings.backend,
            },
        )

    def status(self) -> ModuleResponse:
        counts = self.repository.count()
        last_document = self._latest_document()
        return build_response(
            status="ok",
            version=self.settings.version,
            data=SearchStatsData(
                mode="real" if self.settings.use_real_search else "mock",
                backend=self.settings.backend,
                cache_dir=str(self.settings.cache_dir),
                documents_count=counts["documents"],
                results_count=counts["results"],
                by_result_type=counts["by_result_type"],
                by_status=counts["by_status"],
                by_source=counts["by_source"],
                indexed_terms_count=counts["indexed_terms"],
                dependencies=["fastapi", "pydantic", "pytest"],
                last_document=last_document,
            ).model_dump(mode="json"),
        )

    def stats(self) -> ModuleResponse:
        return self.status()

    def mock(self) -> ModuleResponse:
        return build_response(
            status="mock",
            version=self.settings.version,
            data=SearchMockData(
                example={"query": "nickel", "results": []},
            ).model_dump(mode="json"),
        )

    def run(self, payload: SearchQueryRequest | None = None, **kwargs: Any) -> ModuleResponse:
        return self.query(payload, **kwargs)

    def index(self, payload: SearchIndexRequest | None = None, **kwargs: Any) -> ModuleResponse:
        request = payload or SearchIndexRequest(**kwargs)
        if not self.settings.use_real_search and request.fallback_to_mock:
            return self.mock()
        document_id = request.source_document_id or self._guess_document_id(request)
        if not document_id:
            document_id = "search-document"
        items = self._merge_items(request)
        record = SearchDocumentRecord(
            document_id=document_id,
            indexed_at=request.indexed_at,
            results_count=len(items),
            by_result_type=self._count_by(items, "result_type"),
            by_status=self._count_by(items, "status"),
            results=items,
            source_metadata={"source_document_id": request.source_document_id},
        )
        self.repository.save_document(record)
        return build_response(
            status="real",
            version=self.settings.version,
            data={
                "document_id": document_id,
                "documents_count": self.repository.count()["documents"],
                "results_count": self.repository.count()["results"],
                "by_result_type": self.repository.count()["by_result_type"],
                "by_status": self.repository.count()["by_status"],
                "indexed_terms_count": self.repository.count()["indexed_terms"],
            },
        )

    def query(self, payload: SearchQueryRequest | None = None, **kwargs: Any) -> ModuleResponse:
        request = payload or SearchQueryRequest(**kwargs)
        if not self.settings.use_real_search and request.fallback_to_mock:
            return self.mock()
        query_text = normalize_text(request.query)
        if not query_text:
            return self.mock() if request.fallback_to_mock else build_response(
                status="real",
                version=self.settings.version,
                data={"query": "", "total": 0, "limit": request.limit, "offset": request.offset, "results": []},
            )
        tokens = tokenize_text(query_text)
        candidates = self.repository.query_candidates(tokens)
        results: list[SearchResultItem] = []
        for document_id, item in candidates:
            if not self._matches_filters(item, request.filters):
                continue
            score, matched_tokens = self._score_item(item, tokens)
            if request.filters.min_score is not None and score < request.filters.min_score:
                continue
            if score <= 0:
                continue
            results.append(
                self._build_result_item(
                    item=item,
                    document_id=document_id,
                    query_tokens=tokens,
                    score=score,
                    matched_tokens=matched_tokens,
                )
            )
        results.sort(key=lambda item: (-item.score, item.result_type, item.result_id))
        paginated = results[request.offset : request.offset + request.limit]
        return build_response(
            status="real",
            version=self.settings.version,
            data={
                "query": query_text,
                "total": len(results),
                "limit": request.limit,
                "offset": request.offset,
                "results": [item.model_dump(mode="json") for item in paginated],
                "applied_filters": request.filters.model_dump(mode="json"),
            },
            confidence=100.0 if results else 50.0,
        )

    def get_document(self, document_id: str) -> ModuleResponse:
        record = self.repository.get_document(document_id)
        results = [
            self._build_result_item(
                item=item,
                document_id=document_id,
                query_tokens=[],
                score=0.0,
                matched_tokens=tokenize_text(item.matched_text or item.text or item.title),
            ).model_dump(mode="json")
            for item in record.results
        ]
        view = SearchDocumentView(
            document_id=record.document_id,
            indexed_at=record.indexed_at,
            results_count=record.results_count,
            by_result_type=record.by_result_type,
            by_status=record.by_status,
            results=[SearchResultItem.model_validate(result) for result in results],
        )
        return build_response(status="ok", version=self.settings.version, data=view.model_dump(mode="json"))

    def _merge_items(self, request: SearchIndexRequest) -> list[SearchItemInput]:
        items: list[SearchItemInput] = []
        for collection in (
            request.documents,
            request.pages,
            request.blocks,
            request.slices,
            request.entities,
            request.relations,
            request.claims,
            request.facts,
        ):
            items.extend(collection)
        return items

    def _count_by(self, items: list[SearchItemInput], field_name: str) -> dict[str, int]:
        counter: Counter[str] = Counter()
        for item in items:
            value = getattr(item, field_name, None)
            if value:
                counter[str(value)] += 1
        return dict(counter)

    def _matches_filters(self, item: SearchItemInput, filters: SearchFilters) -> bool:
        if filters.document_id and item.source_document_id != filters.document_id:
            return False
        if filters.result_type and item.result_type not in set(filters.result_type):
            return False
        if filters.entity_type and (item.entity_type or "") not in set(filters.entity_type):
            return False
        if filters.status and (item.status or "") not in set(filters.status):
            return False
        if filters.source and (item.source or "") not in set(filters.source):
            return False
        if filters.date_from and item.date and item.date < filters.date_from:
            return False
        if filters.date_to and item.date and item.date > filters.date_to:
            return False
        return True

    def _score_item(self, item: SearchItemInput, query_tokens: list[str]) -> tuple[float, list[str]]:
        searchable = tokenize_text(
            " ".join(
                part
                for part in [
                    item.result_id,
                    item.result_type,
                    item.title or "",
                    item.text or "",
                    item.matched_text or "",
                    item.entity_type or "",
                    item.relation_type or "",
                    item.status or "",
                    item.source or "",
                    item.source_document_id or "",
                ]
                if part
            )
        )
        if not searchable or not query_tokens:
            return 0.0, []
        query_set = set(query_tokens)
        searchable_set = set(searchable)
        matched = sorted(query_set.intersection(searchable_set))
        if not matched:
            return 0.0, []
        coverage = len(matched) / max(len(query_set), 1)
        density = len(matched) / max(len(searchable_set), 1)
        title_tokens = set(tokenize_text(item.title))
        boost = 0.0
        if query_set.intersection(title_tokens):
            boost += 10.0
        if item.matched_text and query_set.intersection(set(tokenize_text(item.matched_text))):
            boost += 5.0
        if item.status in {"green", "human_approved"}:
            boost += 2.0
        score = min(100.0, round((coverage * 75.0) + (density * 20.0) + boost, 2))
        return score, matched

    def _build_result_item(
        self,
        *,
        item: SearchItemInput,
        document_id: str,
        query_tokens: list[str],
        score: float,
        matched_tokens: list[str],
    ) -> SearchResultItem:
        snippet_source = item.matched_text or item.text or item.title or ""
        snippet = snippet_from_text(snippet_source, matched_tokens or query_tokens)
        if not snippet:
            snippet = snippet_from_text(item.text or item.title or "", matched_tokens or query_tokens)
        return SearchResultItem(
            result_id=item.result_id,
            result_type=item.result_type,
            title=item.title or item.text or item.result_id,
            snippet=snippet or item.title or item.text or "",
            score=score,
            source_document_id=item.source_document_id or document_id,
            page=item.page,
            slice_id=item.slice_id,
            matched_text=item.matched_text or snippet or item.text or item.title,
            provenance=item.provenance,
            entity_type=item.entity_type,
            status=item.status,
            source=item.source,
            date=item.date,
            extra=item.extra,
        )

    def _guess_document_id(self, request: SearchIndexRequest) -> str | None:
        for collection in (
            request.documents,
            request.pages,
            request.blocks,
            request.slices,
            request.entities,
            request.relations,
            request.claims,
            request.facts,
        ):
            for item in collection:
                if item.source_document_id:
                    return item.source_document_id
        return None

    def _latest_document(self) -> SearchDocumentView | None:
        documents = self.repository.list_documents()
        if not documents:
            return None
        documents.sort(key=lambda item: str(item.indexed_at), reverse=True)
        record = documents[0]
        results = [
            self._build_result_item(
                item=item,
                document_id=record.document_id,
                query_tokens=[],
                score=0.0,
                matched_tokens=tokenize_text(item.matched_text or item.text or item.title),
            )
            for item in record.results
        ]
        return SearchDocumentView(
            document_id=record.document_id,
            indexed_at=record.indexed_at,
            results_count=record.results_count,
            by_result_type=record.by_result_type,
            by_status=record.by_status,
            results=results,
        )
