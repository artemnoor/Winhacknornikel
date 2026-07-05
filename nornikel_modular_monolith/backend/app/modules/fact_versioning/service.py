from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from .adapters import unique
from .config import FactVersioningSettings
from .repository import FactNotFoundError, FactVersionNotFoundError, FactVersioningRepository
from .response import ModuleResponse, build_response
from .schemas import (
    ArchiveVersionRequest,
    CompareVersionsRequest,
    CreateVersionRequest,
    FactVersionRecord,
    FactVersionStatus,
    FactVersionSummary,
    FactVersioningMockData,
    FactVersioningStatusData,
    RejectVersionRequest,
)


@dataclass(frozen=True)
class _VersionCandidate:
    version_id: str
    version_number: int
    current_status: FactVersionStatus


class FactVersioningService:
    def __init__(self, repository: FactVersioningRepository, settings: FactVersioningSettings | None = None) -> None:
        self.repository = repository
        self.settings = settings or FactVersioningSettings()

    def health(self) -> ModuleResponse:
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "module": self.settings.module_name,
                "healthy": True,
                "mode": "real" if self.settings.use_real_fact_versioning else "mock",
                "strategy": "append_only_snapshots",
            },
        )

    def status(self) -> ModuleResponse:
        summaries = self.repository.list_summaries()
        counts = self.repository.count()
        last_fact = FactVersionSummary.model_validate(summaries[0]) if summaries else None
        status_counts = self._aggregate_status_counts(summaries)
        return build_response(
            status="ok",
            version=self.settings.version,
            data=FactVersioningStatusData(
                mode="real" if self.settings.use_real_fact_versioning else "mock",
                cache_dir=str(self.settings.cache_dir),
                facts_count=counts["facts"],
                version_count=counts["versions"],
                status_counts=status_counts,
                dependencies=[
                    "fastapi",
                    "pydantic",
                    "pytest",
                ],
                last_fact=last_fact,
            ).model_dump(mode="json"),
            debug={"repository": self.repository.__class__.__name__},
        )

    def mock(self) -> ModuleResponse:
        return build_response(
            status="mock",
            version=self.settings.version,
            data=FactVersioningMockData(
                example={
                    "fact_id": "mock-fact-id",
                    "version_id": "mock-version-id",
                    "version_status": "active",
                }
            ).model_dump(mode="json"),
            debug={"mode": "demo"},
        )

    def run(self, payload: CreateVersionRequest) -> ModuleResponse:
        return self.create_version(payload)

    def create_version(self, payload: CreateVersionRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = CreateVersionRequest(**kwargs)

        if not self.settings.use_real_fact_versioning and payload.fallback_to_mock:
            return self.mock()

        existing_versions = self._list_versions_for_fact(payload.fact_id)
        next_number = (existing_versions[-1].version_number if existing_versions else 0) + 1
        supersede_version_id = payload.previous_version_id or self._active_version_id(payload.fact_id)
        if supersede_version_id and not any(version.version_id == supersede_version_id for version in existing_versions):
            supersede_version_id = None

        record = FactVersionRecord(
            fact_id=payload.fact_id,
            fact_type=payload.fact_type,
            version_number=next_number,
            created_by=payload.created_by,
            change_type=payload.change_type,
            previous_version_id=payload.previous_version_id or self._active_version_id(payload.fact_id),
            source_module=payload.source_module,
            change_reason=payload.change_reason,
            snapshot=dict(payload.snapshot),
            metadata=dict(payload.metadata),
            version_status=FactVersionStatus.active,
        )
        self.repository.save_version(record, supersede_version_id=supersede_version_id)
        return self._build_version_response(self.repository.get_version(record.version_id))

    def list_versions(self, fact_id: str) -> ModuleResponse:
        try:
            versions = self.repository.list_versions(fact_id)
        except FactNotFoundError as exc:
            raise KeyError(fact_id) from exc
        return build_response(
            status="ok",
            version=self.settings.version,
            data={
                "fact_id": fact_id,
                "versions": [version.model_dump(mode="json") for version in versions],
            },
        )

    def get_version(self, version_id: str) -> ModuleResponse:
        try:
            record = self.repository.get_version(version_id)
        except FactVersionNotFoundError as exc:
            raise KeyError(version_id) from exc
        return build_response(status="ok", version=self.settings.version, data=record.model_dump(mode="json"))

    def compare(self, payload: CompareVersionsRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = CompareVersionsRequest(**kwargs)
        left = self.repository.get_version(payload.left_version_id)
        right = self.repository.get_version(payload.right_version_id)
        diff = self.repository.compare_snapshots(left, right)
        return build_response(
            status="real",
            version=self.settings.version,
            data={
                "left_version_id": left.version_id,
                "right_version_id": right.version_id,
                "fact_ids": unique([left.fact_id, right.fact_id]),
                "diff": diff,
                "change_summary": diff["change_summary"],
            },
            debug={
                "left_fact_id": left.fact_id,
                "right_fact_id": right.fact_id,
            },
        )

    def archive_version(self, payload: ArchiveVersionRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = ArchiveVersionRequest(**kwargs)
        record = self.repository.change_version_status(
            version_id=payload.version_id,
            status=FactVersionStatus.archived,
            actor=payload.archived_by,
            reason=payload.archive_reason,
        )
        return self._build_version_response(record)

    def reject_version(self, payload: RejectVersionRequest | None = None, **kwargs: Any) -> ModuleResponse:
        if payload is None:
            payload = RejectVersionRequest(**kwargs)
        record = self.repository.change_version_status(
            version_id=payload.version_id,
            status=FactVersionStatus.rejected,
            actor=payload.rejected_by,
            reason=payload.reject_reason,
        )
        return self._build_version_response(record)

    def get_fact_versions(self, fact_id: str) -> ModuleResponse:
        return self.list_versions(fact_id)

    def get_version_by_id(self, version_id: str) -> ModuleResponse:
        return self.get_version(version_id)

    def _build_version_response(self, record: FactVersionRecord) -> ModuleResponse:
        return build_response(
            status="real",
            version=self.settings.version,
            data=record.model_dump(mode="json"),
            confidence=self._status_confidence(record.version_status),
            debug={
                "fact_id": record.fact_id,
                "version_id": record.version_id,
                "version_status": record.version_status.value,
            },
        )

    def _active_version_id(self, fact_id: str) -> str | None:
        fact_summary = self._fact_summary(fact_id)
        return fact_summary.active_version_id if fact_summary else None

    def _fact_summary(self, fact_id: str) -> FactVersionSummary | None:
        for summary in self.repository.list_summaries():
            if summary.get("fact_id") == fact_id:
                return FactVersionSummary.model_validate(summary)
        return None

    def _list_versions_for_fact(self, fact_id: str) -> list[FactVersionRecord]:
        try:
            return self.repository.list_versions(fact_id)
        except FactNotFoundError:
            return []

    def _aggregate_status_counts(self, summaries: list[dict[str, Any]]) -> dict[str, int]:
        aggregate: Counter[str] = Counter()
        for summary in summaries:
            counts = summary.get("status_counts")
            if isinstance(counts, dict):
                aggregate.update({str(key): int(value or 0) for key, value in counts.items()})
        return dict(aggregate)

    def _status_confidence(self, status: FactVersionStatus) -> float:
        return {
            FactVersionStatus.active: 100.0,
            FactVersionStatus.superseded: 45.0,
            FactVersionStatus.archived: 20.0,
            FactVersionStatus.rejected: 10.0,
        }[status]
