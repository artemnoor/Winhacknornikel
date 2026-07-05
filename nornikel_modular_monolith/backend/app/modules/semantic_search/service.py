from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any

try:
    from sentence_transformers import SentenceTransformer
except Exception:  # pragma: no cover - optional dependency
    SentenceTransformer = None  # type: ignore[assignment]

from .adapters import (
    cosine_similarity,
    hash_text,
    lexical_embedding,
    normalize_text,
    preview_text,
    scale_similarity,
    summarize_similarity,
    tokenize_text,
    unique,
)
from .config import SemanticSearchSettings
from .repository import SemanticSearchDocumentNotFoundError, SemanticSearchRepository
from .response import ModuleResponse, build_response
from .schemas import (
    SemanticSearchBackend,
    SemanticSearchDocumentRecord,
    SemanticSearchDocumentView,
    SemanticSearchFilters,
    SemanticSearchIndexRequest,
    SemanticSearchItemInput,
    SemanticSearchMockData,
    SemanticSearchQueryRequest,
    SemanticSearchResultItem,
    SemanticSearchSimilarRequest,
    SemanticSearchStatsData,
)


@dataclass(frozen=True)
class _IndexedItem:
    document_id: str
    item: SemanticSearchItemInput
    vector: list[float]


class _SentenceTransformerEmbedder:
    def __init__(self, model_name: str) -> None:
        if SentenceTransformer is None:
            raise RuntimeError("sentence-transformers is not available")
        self.model_name = model_name
        self.model = SentenceTransformer(model_name)

    @property
    def backend_name(self) -> str:
        return SemanticSearchBackend.sentence_transformers.value

    def encode(self, texts: list[str]) -> list[list[float]]:
        encoded = self.model.encode(texts, convert_to_numpy=False, normalize_embeddings=True, show_progress_bar=False)
        if hasattr(encoded, "tolist"):
            encoded = encoded.tolist()
        if isinstance(encoded, list) and encoded and isinstance(encoded[0], (int, float)):
            return [list(map(float, encoded))]
        return [list(map(float, vector)) for vector in encoded]


class _LexicalEmbedder:
    def __init__(self, dimension: int) -> None:
        self.dimension = dimension

    @property
    def backend_name(self) -> str:
        return SemanticSearchBackend.lexical.value

    def encode(self, texts: list[str]) -> list[list[float]]:
        return [lexical_embedding(text, self.dimension) for text in texts]


class _MockEmbedder(_LexicalEmbedder):
    @property
    def backend_name(self) -> str:
        return SemanticSearchBackend.mock.value


class SemanticSearchService:
    def __init__(
        self,
        repository: SemanticSearchRepository,
        settings: SemanticSearchSettings | None = None,
        embedder: Any | None = None,
    ) -> None:
        self.repository = repository
        self.settings = settings or SemanticSearchSettings()
        self.embedder = embedder or self._build_embedder()
        self.backend = getattr(self.embedder, "backend_name", self.settings.backend)
        self.model_name = self.settings.model_name if self.backend == SemanticSearchBackend.sentence_transformers.value else None

    def health(self) -> ModuleResponse:
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "module": self.settings.module_name,
                "healthy": True,
                "mode": "real" if self.settings.use_real_semantic_search else "mock",
                "backend": self.backend,
                "model_name": self.model_name,
            },
        )

    def status(self) -> ModuleResponse:
        counts = self.repository.count()
        last_document = self._latest_document()
        return build_response(
            status="ok",
            version=self.settings.version,
            data=SemanticSearchStatsData(
                mode="real" if self.settings.use_real_semantic_search else "mock",
                backend=self.backend,
                model_name=self.model_name,
                cache_dir=str(self.settings.cache_dir),
                documents_count=counts["documents"],
                results_count=counts["results"],
                indexed_vectors_count=counts["vectors"],
                embedding_cache_count=counts["embedding_cache"],
                by_result_type=counts["by_result_type"],
                by_status=counts["by_status"],
                dependencies=["fastapi", "pydantic", "pytest", "sentence-transformers?"],
                last_document=last_document,
            ).model_dump(mode="json"),
        )

    def stats(self) -> ModuleResponse:
        return self.status()

    def mock(self) -> ModuleResponse:
        return build_response(
            status="mock",
            version=self.settings.version,
            data=SemanticSearchMockData(
                example={"query": "ore treatment", "results": []},
            ).model_dump(mode="json"),
        )

    def run(self, payload: SemanticSearchQueryRequest | None = None, **kwargs: Any) -> ModuleResponse:
        return self.query(payload, **kwargs)

    def index(self, payload: SemanticSearchIndexRequest | None = None, **kwargs: Any) -> ModuleResponse:
        request = payload or SemanticSearchIndexRequest(**kwargs)
        if not self.settings.use_real_semantic_search and request.fallback_to_mock:
            return self.mock()
        document_id = request.source_document_id or self._infer_document_id(request)
        if not document_id:
            document_id = "semantic-document"
        items = self._merge_items(request)
        vectors: dict[str, list[float]] = {}
        for item in items:
            vector = self._vector_for_item(item)
            vectors[item.result_id] = vector
        record = SemanticSearchDocumentRecord(
            document_id=document_id,
            indexed_at=request.indexed_at,
            results_count=len(items),
            by_result_type=self._count_by(items, "result_type"),
            by_status=self._count_by(items, "status"),
            results=items,
            vectors=vectors,
            source_metadata={"source_document_id": request.source_document_id, "backend": self.backend},
        )
        self.repository.save_document(record)
        counts = self.repository.count()
        return build_response(
            status="real",
            version=self.settings.version,
            data={
                "document_id": document_id,
                "backend": self.backend,
                "model_name": self.model_name,
                "documents_count": counts["documents"],
                "results_count": counts["results"],
                "indexed_vectors_count": counts["vectors"],
                "embedding_cache_count": counts["embedding_cache"],
                "by_result_type": counts["by_result_type"],
                "by_status": counts["by_status"],
            },
        )

    def query(self, payload: SemanticSearchQueryRequest | None = None, **kwargs: Any) -> ModuleResponse:
        request = payload or SemanticSearchQueryRequest(**kwargs)
        if not self.settings.use_real_semantic_search and request.fallback_to_mock:
            return self.mock()
        query_text = normalize_text(request.query)
        if not query_text:
            return self.mock() if request.fallback_to_mock else build_response(
                status="real",
                version=self.settings.version,
                data={"query": "", "total": 0, "top_k": request.top_k, "results": []},
            )
        query_vector = self._vector_for_text(query_text)
        results = self._search(query_vector, query_text, request.filters, request.top_k)
        return build_response(
            status="real",
            version=self.settings.version,
            data={
                "query": query_text,
                "backend": self.backend,
                "model_name": self.model_name,
                "top_k": request.top_k,
                "total": len(results),
                "results": [item.model_dump(mode="json") for item in results],
                "applied_filters": request.filters.model_dump(mode="json"),
            },
            confidence=100.0 if results else 50.0,
        )

    def similar(self, payload: SemanticSearchSimilarRequest | None = None, **kwargs: Any) -> ModuleResponse:
        request = payload or SemanticSearchSimilarRequest(**kwargs)
        if not self.settings.use_real_semantic_search and request.fallback_to_mock:
            return self.mock()
        source_text = normalize_text(request.source_text or self._lookup_result_text(request.document_id, request.source_result_id))
        if not source_text:
            return self.mock() if request.fallback_to_mock else build_response(
                status="real",
                version=self.settings.version,
                data={"source_result_id": request.source_result_id, "total": 0, "top_k": request.top_k, "results": []},
            )
        source_vector = self._vector_for_text(source_text)
        filters = request.filters.model_copy(update={"document_id": request.document_id or request.filters.document_id})
        results = self._search(source_vector, source_text, filters, request.top_k, exclude_result_id=request.source_result_id)
        return build_response(
            status="real",
            version=self.settings.version,
            data={
                "source_result_id": request.source_result_id,
                "source_text": source_text,
                "backend": self.backend,
                "model_name": self.model_name,
                "top_k": request.top_k,
                "total": len(results),
                "results": [item.model_dump(mode="json") for item in results],
                "applied_filters": filters.model_dump(mode="json"),
            },
        )

    def get_document(self, document_id: str) -> ModuleResponse:
        record = self.repository.get_document(document_id)
        view = self._document_view(record)
        return build_response(status="ok", version=self.settings.version, data=view.model_dump(mode="json"))

    def _build_embedder(self) -> Any:
        backend = self.settings.backend.lower()
        if backend == SemanticSearchBackend.mock.value:
            return _MockEmbedder(self.settings.embedding_dimension)
        if backend == SemanticSearchBackend.lexical.value:
            return _LexicalEmbedder(self.settings.embedding_dimension)
        if backend in {SemanticSearchBackend.auto.value, SemanticSearchBackend.sentence_transformers.value}:
            try:
                return _SentenceTransformerEmbedder(self.settings.model_name)
            except Exception:
                return _LexicalEmbedder(self.settings.embedding_dimension)
        return _LexicalEmbedder(self.settings.embedding_dimension)

    def _merge_items(self, request: SemanticSearchIndexRequest) -> list[SemanticSearchItemInput]:
        items: list[SemanticSearchItemInput] = []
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

    def _vector_for_item(self, item: SemanticSearchItemInput) -> list[float]:
        text = self._combined_text(item)
        return self._vector_for_text(text)

    def _vector_for_text(self, text: str) -> list[float]:
        cache_key = f"{self.backend}:{self.model_name or 'lexical'}:{hash_text(text)}"
        cached = self.repository.get_cached_embedding(cache_key)
        if cached is not None:
            return cached
        vector = self.embedder.encode([text])[0]
        if hasattr(vector, "tolist"):
            vector = vector.tolist()
        vector = [float(value) for value in vector]
        self.repository.set_cached_embedding(cache_key, vector)
        return vector

    def _search(
        self,
        query_vector: list[float],
        query_text: str,
        filters: SemanticSearchFilters,
        top_k: int,
        exclude_result_id: str | None = None,
    ) -> list[SemanticSearchResultItem]:
        results: list[SemanticSearchResultItem] = []
        query_tokens = tokenize_text(query_text)
        for document_id, item, vector in self.repository.iter_indexed_items():
            if exclude_result_id and item.result_id == exclude_result_id:
                continue
            if not self._matches_filters(item, filters):
                continue
            if not vector:
                vector = self._vector_for_item(item)
            similarity = cosine_similarity(query_vector, vector)
            semantic_score = scale_similarity(similarity)
            if filters.min_score is not None and semantic_score < filters.min_score:
                continue
            if semantic_score <= 0.0:
                continue
            item_tokens = tokenize_text(self._combined_text(item))
            explanation = summarize_similarity(query_tokens, item_tokens, semantic_score, self.backend)
            results.append(self._build_result_item(item, document_id, semantic_score, explanation, query_tokens))
        results.sort(key=lambda item: (-item.semantic_score, item.result_type, item.result_id))
        return results[:top_k]

    def _build_result_item(
        self,
        item: SemanticSearchItemInput,
        document_id: str,
        semantic_score: float,
        explanation: str,
        query_tokens: list[str],
    ) -> SemanticSearchResultItem:
        title = item.title or item.text or item.result_id
        snippet = preview_text(item.matched_text or item.text or item.title, query_tokens)
        if not snippet:
            snippet = preview_text(item.text or item.title or "", query_tokens)
        return SemanticSearchResultItem(
            result_id=item.result_id,
            result_type=item.result_type,
            semantic_score=round(semantic_score, 4),
            title=title,
            snippet=snippet or title,
            source_document_id=item.source_document_id or document_id,
            page=item.page,
            slice_id=item.slice_id,
            matched_text=item.matched_text or snippet or item.text or item.title,
            provenance=item.provenance,
            explanation=explanation,
            entity_type=item.entity_type,
            status=item.status,
            source=item.source,
            date=item.date,
            extra=item.extra,
        )

    def _matches_filters(self, item: SemanticSearchItemInput, filters: SemanticSearchFilters) -> bool:
        if filters.document_id and item.source_document_id != filters.document_id:
            return False
        if filters.result_type and item.result_type not in set(filters.result_type):
            return False
        if filters.entity_type and (item.entity_type or "") not in set(filters.entity_type):
            return False
        if filters.status and (item.status or "") not in set(filters.status):
            return False
        return True

    def _combined_text(self, item: SemanticSearchItemInput) -> str:
        return " ".join(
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

    def _count_by(self, items: list[SemanticSearchItemInput], field_name: str) -> dict[str, int]:
        counter: Counter[str] = Counter()
        for item in items:
            value = getattr(item, field_name, None)
            if value:
                counter[str(value)] += 1
        return dict(counter)

    def _infer_document_id(self, request: SemanticSearchIndexRequest) -> str | None:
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

    def _lookup_result_text(self, document_id: str | None, result_id: str | None) -> str | None:
        if not result_id:
            return None
        for _, item, _ in self.repository.iter_indexed_items():
            if item.result_id == result_id and (document_id is None or item.source_document_id == document_id):
                return item.matched_text or item.text or item.title
        return None

    def _document_view(self, record: SemanticSearchDocumentRecord) -> SemanticSearchDocumentView:
        results = [
            self._build_result_item(
                item=item,
                document_id=record.document_id,
                semantic_score=0.0,
                explanation="Indexed semantic search item.",
                query_tokens=tokenize_text(item.matched_text or item.text or item.title),
            )
            for item in record.results
        ]
        return SemanticSearchDocumentView(
            document_id=record.document_id,
            indexed_at=record.indexed_at,
            results_count=record.results_count,
            by_result_type=record.by_result_type,
            by_status=record.by_status,
            results=results,
        )

    def _latest_document(self) -> SemanticSearchDocumentView | None:
        documents = self.repository.list_documents()
        if not documents:
            return None
        documents.sort(key=lambda item: str(item.indexed_at), reverse=True)
        return self._document_view(documents[0])
