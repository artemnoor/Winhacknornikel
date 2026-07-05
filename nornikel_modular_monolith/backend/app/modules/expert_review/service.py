from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

from .adapters import build_change_summary, normalize_text, status_for_action, unique
from .config import ExpertReviewSettings
from .repository import ExpertReviewRepository, ReviewNotFoundError
from .response import ModuleResponse, build_response
from .schemas import (
    ExpertReviewDocumentSummary,
    ExpertReviewMockData,
    ExpertReviewRequest,
    ExpertReviewStatusData,
    ReviewAction,
    ReviewContextContradictionInput,
    ReviewContextFactVersionInput,
    ReviewContextValidationInput,
    ReviewRecord,
    ReviewTargetType,
)


@dataclass(frozen=True)
class _ResolvedContext:
    target_snapshot: dict[str, Any]
    previous_status: str | None
    selected_fact_version_snapshot: dict[str, Any]
    selected_fact_version_id: str | None


class ExpertReviewService:
    def __init__(self, repository: ExpertReviewRepository, settings: ExpertReviewSettings | None = None) -> None:
        self.repository = repository
        self.settings = settings or ExpertReviewSettings()

    def health(self) -> ModuleResponse:
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "module": self.settings.module_name,
                "healthy": True,
                "mode": "real" if self.settings.use_real_expert_review else "mock",
                "strategy": "human_only_green",
            },
        )

    def status(self) -> ModuleResponse:
        reviews = self.repository.list_reviews()
        counts = self.repository.count()
        last_document = self._last_document_summary()
        status_counts = self._aggregate_status_counts(reviews)
        return build_response(
            status="ok",
            version=self.settings.version,
            data=ExpertReviewStatusData(
                mode="real" if self.settings.use_real_expert_review else "mock",
                cache_dir=str(self.settings.cache_dir),
                reviews_count=counts["reviews"],
                pending_count=counts["pending"],
                status_counts=status_counts,
                dependencies=[
                    "fastapi",
                    "pydantic",
                    "pytest",
                ],
                last_document=last_document,
            ).model_dump(mode="json"),
            debug={"repository": self.repository.__class__.__name__},
        )

    def mock(self) -> ModuleResponse:
        return build_response(
            status="mock",
            version=self.settings.version,
            data=ExpertReviewMockData(
                example={
                    "review_id": "review-mock-1",
                    "action": "approve",
                    "new_status": "green",
                }
            ).model_dump(mode="json"),
            debug={"mode": "demo"},
        )

    def run(self, payload: ExpertReviewRequest) -> ModuleResponse:
        return self.review(payload)

    def review(self, payload: ExpertReviewRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = ExpertReviewRequest(**kwargs)

        if not self.settings.use_real_expert_review and payload.fallback_to_mock:
            return self.mock()

        record = self._build_record(payload, payload.action)
        self.repository.save(record)
        return self._build_response(record)

    def approve(self, payload: ExpertReviewRequest | None = None, **kwargs: Any) -> ModuleResponse:
        return self.review(self._force_action(payload, ReviewAction.approve, kwargs))

    def reject(self, payload: ExpertReviewRequest | None = None, **kwargs: Any) -> ModuleResponse:
        return self.review(self._force_action(payload, ReviewAction.reject, kwargs))

    def request_changes(self, payload: ExpertReviewRequest | None = None, **kwargs: Any) -> ModuleResponse:
        return self.review(self._force_action(payload, ReviewAction.request_changes, kwargs))

    def mark_as_disputed(self, payload: ExpertReviewRequest | None = None, **kwargs: Any) -> ModuleResponse:
        return self.review(self._force_action(payload, ReviewAction.mark_as_disputed, kwargs))

    def resolve_contradiction(self, payload: ExpertReviewRequest | None = None, **kwargs: Any) -> ModuleResponse:
        return self.review(self._force_action(payload, ReviewAction.resolve_contradiction, kwargs))

    def get_pending(
        self,
        *,
        document_id: str | None = None,
        target_type: str | None = None,
        status: str | None = None,
        reviewer_id: str | None = None,
    ) -> ModuleResponse:
        records = self.repository.list_pending(
            document_id=document_id,
            target_type=target_type,
            status=status,
            reviewer_id=reviewer_id,
        )
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "count": len(records),
                "items": [record.model_dump(mode="json") for record in records],
            },
        )

    def get_document(self, document_id: str) -> ModuleResponse:
        summary = self.repository.get_document_summary(document_id)
        reviews = self.repository.list_reviews(document_id=document_id)
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                **summary.model_dump(mode="json"),
                "reviews": [review.model_dump(mode="json") for review in reviews],
            },
        )

    def get_review(self, review_id: str) -> ModuleResponse:
        try:
            review = self.repository.get_review(review_id)
        except ReviewNotFoundError as exc:
            raise KeyError(review_id) from exc
        return build_response(status="ok", version=self.settings.version, data=review.model_dump(mode="json"))

    def _build_response(self, record: ReviewRecord) -> ModuleResponse:
        return build_response(
            status="real",
            version=self.settings.version,
            data=record.model_dump(mode="json"),
            confidence=100.0 if record.human_approved else 50.0,
            debug={
                "document_id": record.document_id,
                "review_id": record.review_id,
                "action": record.action.value,
                "new_status": record.new_status,
            },
        )

    def _build_record(self, payload: ExpertReviewRequest, action: ReviewAction) -> ReviewRecord:
        resolved = self._resolve_context(payload)
        new_status, human_approved = status_for_action(action.value, payload.reviewer_role, resolved.previous_status)
        resolution = self._build_resolution(payload, action, resolved)
        if action == ReviewAction.approve and human_approved:
            new_status = "green"
        record = ReviewRecord(
            review_id=f"review-{uuid4().hex}",
            reviewer_id=payload.reviewer_id,
            reviewer_role=payload.reviewer_role,
            target_id=payload.target_id,
            target_type=payload.target_type,
            action=action,
            comment=payload.comment,
            previous_status=resolved.previous_status,
            new_status=new_status,
            human_approved=human_approved,
            document_id=payload.document_id,
            target_snapshot=resolved.target_snapshot,
            conflict_item_ids=unique(payload.conflict_item_ids or resolution.get("conflict_item_ids", [])),
            evidence_texts=unique(resolution.get("evidence_texts", [])),
            selected_fact_version_id=resolved.selected_fact_version_id,
            selected_fact_version_snapshot=resolved.selected_fact_version_snapshot,
            resolution=resolution,
            source_context=self._build_source_context(payload),
        )
        return record

    def _resolve_context(self, payload: ExpertReviewRequest) -> _ResolvedContext:
        target_snapshot, previous_status = self._find_target(payload)
        selected_fact_version = self._find_fact_version(payload)
        return _ResolvedContext(
            target_snapshot=target_snapshot,
            previous_status=payload.previous_status or previous_status,
            selected_fact_version_snapshot=selected_fact_version.snapshot if selected_fact_version else {},
            selected_fact_version_id=selected_fact_version.version_id if selected_fact_version else payload.selected_fact_version_id,
        )

    def _find_target(self, payload: ExpertReviewRequest) -> tuple[dict[str, Any], str | None]:
        target_type = payload.target_type
        target_id = payload.target_id
        if target_type == ReviewTargetType.entity:
            for item in payload.entities:
                if item.entity_id == target_id:
                    return item.model_dump(mode="json"), item.status
        if target_type == ReviewTargetType.relation:
            for item in payload.relations:
                if item.relation_id == target_id:
                    return item.model_dump(mode="json"), item.status
        if target_type == ReviewTargetType.validation_result:
            for item in payload.validation_results:
                if item.validation_id == target_id or item.item_id == target_id:
                    return item.model_dump(mode="json"), item.validation_status
        if target_type == ReviewTargetType.confidence_result:
            for item in payload.confidence_results:
                if item.item_id == target_id or item.entity_id == target_id or item.relation_id == target_id:
                    return item.model_dump(mode="json"), item.source_document_id
        if target_type == ReviewTargetType.contradiction:
            for item in payload.contradictions:
                if item.contradiction_id == target_id:
                    return item.model_dump(mode="json"), item.status
        if target_type == ReviewTargetType.fact_version:
            for item in payload.fact_versions:
                if item.version_id == target_id:
                    return item.model_dump(mode="json"), item.version_status
        return {}, payload.previous_status

    def _find_fact_version(self, payload: ExpertReviewRequest) -> ReviewContextFactVersionInput | None:
        if payload.selected_fact_version_id:
            for item in payload.fact_versions:
                if item.version_id == payload.selected_fact_version_id:
                    return item
        return None

    def _build_resolution(self, payload: ExpertReviewRequest, action: ReviewAction, resolved: _ResolvedContext) -> dict[str, Any]:
        if action != ReviewAction.resolve_contradiction:
            return {}
        return {
            "conflict_item_ids": unique(payload.conflict_item_ids or [item.contradiction_id for item in payload.contradictions]),
            "evidence_texts": unique([item.evidence_texts[0] if item.evidence_texts else "" for item in payload.contradictions if item.evidence_texts] + [payload.comment or ""]),
            "decision": payload.resolution_decision or "pending_decision",
            "comment": payload.comment,
            "selected_fact_version_id": resolved.selected_fact_version_id,
            "selected_fact_version_snapshot": resolved.selected_fact_version_snapshot,
            "reviewed_contradictions": [item.model_dump(mode="json") for item in payload.contradictions],
        }

    def _build_source_context(self, payload: ExpertReviewRequest) -> dict[str, Any]:
        return {
            "document_id": payload.document_id,
            "target_type": payload.target_type.value,
            "target_id": payload.target_id,
            "action": payload.action.value,
        }

    def _force_action(
        self,
        payload: ExpertReviewRequest | None,
        action: ReviewAction,
        kwargs: dict[str, Any],
    ) -> ExpertReviewRequest:
        if payload is None:
            payload = ExpertReviewRequest(action=action, **kwargs)
        else:
            payload = payload.model_copy(update={"action": action})
        return payload

    def _aggregate_status_counts(self, reviews: list[ReviewRecord]) -> dict[str, int]:
        return dict(Counter(review.new_status for review in reviews))

    def _last_document_summary(self) -> ExpertReviewDocumentSummary | None:
        summaries = []
        for review in self.repository.list_reviews():
            if review.document_id:
                summaries.append(review.document_id)
        if not summaries:
            return None
        last_document_id = summaries[-1]
        return self.repository.get_document_summary(last_document_id)
