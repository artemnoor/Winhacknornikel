from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Any
from urllib.parse import quote

from .schemas import ExpertReviewDocumentSummary, ReviewRecord


class ReviewNotFoundError(KeyError):
    pass


@dataclass(frozen=True)
class StoredReviewPaths:
    root: Path
    review: Path
    summary: Path


class ExpertReviewRepository:
    def __init__(self, cache_dir: Path | str) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._review_index_path = self.cache_dir / "review_index.json"
        self._review_index: dict[str, str] = self._load_json(self._review_index_path)

    def save(self, record: ReviewRecord) -> ReviewRecord:
        paths = self._paths(record.document_id or "global", record.review_id)
        with self._lock:
            paths.root.mkdir(parents=True, exist_ok=True)
            paths.review.parent.mkdir(parents=True, exist_ok=True)
            paths.review.write_text(record.model_dump_json(), encoding="utf-8")
            self._review_index[record.review_id] = record.document_id or "__global__"
            self._save_json(self._review_index_path, self._review_index)
            self._write_document_summary(record.document_id or "__global__")
        return record

    def get_review(self, review_id: str) -> ReviewRecord:
        document_id = self._review_index.get(review_id)
        if not document_id:
            raise ReviewNotFoundError(review_id)
        path = self._paths(document_id, review_id).review
        if not path.exists():
            raise ReviewNotFoundError(review_id)
        return ReviewRecord.model_validate_json(path.read_text(encoding="utf-8"))

    def list_reviews(self, document_id: str | None = None) -> list[ReviewRecord]:
        reviews: list[ReviewRecord] = []
        if document_id:
            root = self.cache_dir / self._safe_component(document_id) / "reviews"
            if not root.exists():
                return []
            paths = sorted(root.glob("*.json"))
        else:
            paths = sorted(self.cache_dir.glob("*/reviews/*.json"))
        for path in paths:
            try:
                reviews.append(ReviewRecord.model_validate_json(path.read_text(encoding="utf-8")))
            except Exception:
                continue
        reviews.sort(key=lambda item: item.created_at)
        return reviews

    def list_pending(
        self,
        *,
        document_id: str | None = None,
        target_type: str | None = None,
        status: str | None = None,
        reviewer_id: str | None = None,
    ) -> list[ReviewRecord]:
        records = self.list_reviews(document_id=document_id)
        pending_statuses = {"needs_review", "needs_revision", "disputed"}
        filtered: list[ReviewRecord] = []
        for record in records:
            if status:
                if record.new_status != status:
                    continue
            elif record.new_status not in pending_statuses:
                continue
            if target_type and record.target_type.value != target_type:
                continue
            if reviewer_id and record.reviewer_id != reviewer_id:
                continue
            filtered.append(record)
        return filtered

    def count(self) -> dict[str, int]:
        reviews = self.list_reviews()
        return {
            "reviews": len(reviews),
            "pending": len(self.list_pending()),
        }

    def get_document_summary(self, document_id: str) -> ExpertReviewDocumentSummary:
        reviews = self.list_reviews(document_id=document_id)
        status_counts: dict[str, int] = {}
        target_type_counts: dict[str, int] = {}
        reviewer_counts: dict[str, int] = {}
        for review in reviews:
            status_counts[review.new_status] = status_counts.get(review.new_status, 0) + 1
            target_type_counts[review.target_type.value] = target_type_counts.get(review.target_type.value, 0) + 1
            reviewer_counts[review.reviewer_id] = reviewer_counts.get(review.reviewer_id, 0) + 1
        pending_count = sum(1 for review in reviews if review.new_status in {"needs_review", "needs_revision", "disputed"})
        return ExpertReviewDocumentSummary(
            document_id=document_id,
            review_count=len(reviews),
            pending_count=pending_count,
            status_counts=status_counts,
            target_type_counts=target_type_counts,
            reviewer_counts=reviewer_counts,
            last_review=reviews[-1] if reviews else None,
        )

    def _write_document_summary(self, document_id: str) -> None:
        if document_id == "__global__":
            return
        summary = self.get_document_summary(document_id)
        self._paths(document_id, "summary").summary.write_text(summary.model_dump_json(), encoding="utf-8")

    def _paths(self, document_id: str, review_id: str) -> StoredReviewPaths:
        root = self.cache_dir / self._safe_component(document_id)
        return StoredReviewPaths(
            root=root,
            review=root / "reviews" / f"{self._safe_component(review_id)}.json",
            summary=root / "summary.json",
        )

    def _safe_component(self, value: str) -> str:
        normalized = str(value).strip()
        if not normalized:
            raise ValueError("value must not be empty")
        return quote(normalized, safe="-_.:@")

    def _load_json(self, path: Path) -> dict[str, str]:
        if not path.exists():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        return raw if isinstance(raw, dict) else {}

    def _save_json(self, path: Path, data: dict[str, str]) -> None:
        path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
