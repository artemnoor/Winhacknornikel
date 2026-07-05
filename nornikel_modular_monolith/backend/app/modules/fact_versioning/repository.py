from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from threading import RLock
from typing import Any
from urllib.parse import quote

from .schemas import FactVersionRecord, FactVersionStatus, FactVersionSummary, FactVersionType


class FactVersionNotFoundError(KeyError):
    pass


class FactNotFoundError(KeyError):
    pass


@dataclass(frozen=True)
class StoredFactVersionPaths:
    root: Path
    version: Path
    summary: Path
    events: Path


class FactVersioningRepository:
    def __init__(self, cache_dir: Path | str) -> None:
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._facts_index_path = self.cache_dir / "facts_index.json"
        self._versions_index_path = self.cache_dir / "versions_index.json"
        self._facts_index: dict[str, dict[str, Any]] = self._load_json(self._facts_index_path)
        self._versions_index: dict[str, str] = self._load_json(self._versions_index_path)

    def save_version(self, record: FactVersionRecord, supersede_version_id: str | None = None) -> FactVersionRecord:
        paths = self._paths(record.fact_id, record.version_id)
        with self._lock:
            if paths.version.exists():
                raise ValueError(f"Version '{record.version_id}' already exists.")
            paths.root.mkdir(parents=True, exist_ok=True)
            paths.version.parent.mkdir(parents=True, exist_ok=True)
            paths.version.write_text(record.model_dump_json(), encoding="utf-8")
            self._append_event(
                paths.events,
                {
                    "event_type": "create_version",
                    "fact_id": record.fact_id,
                    "version_id": record.version_id,
                    "version_number": record.version_number,
                    "status": FactVersionStatus.active.value,
                    "created_at": record.created_at.isoformat(),
                    "created_by": record.created_by,
                    "change_type": record.change_type,
                    "previous_version_id": record.previous_version_id,
                    "source_module": record.source_module,
                    "change_reason": record.change_reason,
                },
            )
            if supersede_version_id:
                self._append_event(
                    paths.events,
                    {
                        "event_type": "supersede_version",
                        "fact_id": record.fact_id,
                        "version_id": supersede_version_id,
                        "status": FactVersionStatus.superseded.value,
                        "created_at": record.created_at.isoformat(),
                        "created_by": record.created_by,
                        "change_reason": record.change_reason,
                        "previous_version_id": record.version_id,
                        "source_module": record.source_module,
                    },
                )
            self._versions_index[record.version_id] = record.fact_id
            fact_entry = self._facts_index.get(record.fact_id)
            if not fact_entry:
                fact_entry = {
                    "fact_id": record.fact_id,
                    "fact_type": record.fact_type.value,
                    "version_ids": [],
                    "active_version_id": None,
                    "created_at": record.created_at.isoformat(),
                    "updated_at": record.created_at.isoformat(),
                }
            version_ids = list(fact_entry.get("version_ids") or [])
            if record.version_id not in version_ids:
                version_ids.append(record.version_id)
            fact_entry.update(
                {
                    "fact_type": record.fact_type.value,
                    "version_ids": version_ids,
                    "active_version_id": record.version_id,
                    "updated_at": record.created_at.isoformat(),
                }
            )
            self._facts_index[record.fact_id] = fact_entry
            self._save_json(self._facts_index_path, self._facts_index)
            self._save_json(self._versions_index_path, self._versions_index)
            self._write_summary(record.fact_id)
        return record

    def change_version_status(
        self,
        *,
        version_id: str,
        status: FactVersionStatus,
        actor: str,
        reason: str,
    ) -> FactVersionRecord:
        fact_id = self._versions_index.get(version_id)
        if not fact_id:
            raise FactVersionNotFoundError(version_id)
        fact_entry = self._facts_index.get(fact_id)
        if not fact_entry:
            raise FactNotFoundError(fact_id)
        paths = self._paths(fact_id, version_id)
        if not paths.version.exists():
            raise FactVersionNotFoundError(version_id)
        self._append_event(
            paths.events,
            {
                "event_type": "status_change",
                "fact_id": fact_id,
                "version_id": version_id,
                "status": status.value,
                "created_at": self._now_iso(),
                "created_by": actor,
                "change_reason": reason,
            },
        )
        record_time = self._now_iso()
        if status in {FactVersionStatus.archived, FactVersionStatus.rejected} and fact_entry.get("active_version_id") == version_id:
            fact_entry["active_version_id"] = None
        elif status == FactVersionStatus.active:
            fact_entry["active_version_id"] = version_id
        fact_entry["updated_at"] = record_time
        self._facts_index[fact_id] = fact_entry
        self._save_json(self._facts_index_path, self._facts_index)
        self._write_summary(fact_id)
        return self.get_version(version_id)

    def get_version(self, version_id: str) -> FactVersionRecord:
        fact_id = self._versions_index.get(version_id)
        if not fact_id:
            raise FactVersionNotFoundError(version_id)
        paths = self._paths(fact_id, version_id)
        if not paths.version.exists():
            raise FactVersionNotFoundError(version_id)
        record = FactVersionRecord.model_validate_json(paths.version.read_text(encoding="utf-8"))
        status_map = self._current_status_map(fact_id)
        status = status_map.get(version_id)
        if status:
            record = record.model_copy(update={"version_status": FactVersionStatus(status)})
        return record

    def list_versions(self, fact_id: str) -> list[FactVersionRecord]:
        fact_entry = self._facts_index.get(fact_id)
        if not fact_entry:
            raise FactNotFoundError(fact_id)
        status_map = self._current_status_map(fact_id)
        versions: list[FactVersionRecord] = []
        for version_id in fact_entry.get("version_ids") or []:
            paths = self._paths(fact_id, version_id)
            if not paths.version.exists():
                continue
            record = FactVersionRecord.model_validate_json(paths.version.read_text(encoding="utf-8"))
            status = status_map.get(version_id)
            if status:
                record = record.model_copy(update={"version_status": FactVersionStatus(status)})
            versions.append(record)
        versions.sort(key=lambda item: item.version_number)
        return versions

    def list_summaries(self) -> list[dict[str, Any]]:
        summaries: list[dict[str, Any]] = []
        for path in sorted(self.cache_dir.glob("*/summary.json")):
            try:
                summaries.append(json.loads(path.read_text(encoding="utf-8")))
            except Exception:
                continue
        return summaries

    def count(self) -> dict[str, int]:
        summaries = self.list_summaries()
        return {
            "facts": len(summaries),
            "versions": sum(int(summary.get("version_count") or 0) for summary in summaries),
        }

    def compare_snapshots(self, left: FactVersionRecord, right: FactVersionRecord) -> dict[str, Any]:
        from .adapters import diff_values

        changed, added, removed = diff_values(left.snapshot, right.snapshot)
        if changed or added or removed:
            summary_bits = list(changed.keys()) + list(added.keys()) + list(removed.keys())
            change_summary = ", ".join(summary_bits[:6])
        else:
            change_summary = "no changes"
        return {
            "changed_fields": changed,
            "added_fields": added,
            "removed_fields": removed,
            "change_summary": change_summary or "no changes",
        }

    def _current_status_map(self, fact_id: str) -> dict[str, str]:
        paths = self._paths_for_fact(fact_id)
        if not paths.events.exists():
            return {}
        latest: dict[str, str] = {}
        try:
            lines = paths.events.read_text(encoding="utf-8").splitlines()
        except Exception:
            return {}
        for line in lines:
            if not line.strip():
                continue
            try:
                event = json.loads(line)
            except Exception:
                continue
            version_id = str(event.get("version_id") or "")
            status = str(event.get("status") or "")
            if version_id and status:
                latest[version_id] = status
        return latest

    def _write_summary(self, fact_id: str) -> None:
        versions = self.list_versions(fact_id)
        if not versions:
            return
        fact_type = versions[0].fact_type
        active_version_id = next((version.version_id for version in versions if version.version_status == FactVersionStatus.active), None)
        status_counts: dict[str, int] = {}
        for version in versions:
            status_counts[version.version_status.value] = status_counts.get(version.version_status.value, 0) + 1
        summary = FactVersionSummary(
            fact_id=fact_id,
            fact_type=fact_type,
            version_count=len(versions),
            active_version_id=active_version_id,
            latest_version_id=versions[-1].version_id,
            status_counts=status_counts,
            created_at=versions[0].created_at,
            updated_at=versions[-1].created_at,
        )
        self._paths_for_fact(fact_id).summary.write_text(summary.model_dump_json(), encoding="utf-8")

    def _append_event(self, path: Path, event: dict[str, Any]) -> None:
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, ensure_ascii=False) + "\n")

    def _save_json(self, path: Path, data: dict[str, Any]) -> None:
        path.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    def _load_json(self, path: Path) -> dict[str, Any]:
        if not path.exists():
            return {}
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return {}
        return raw if isinstance(raw, dict) else {}

    def _safe_component(self, value: str) -> str:
        normalized = str(value).strip()
        if not normalized:
            raise ValueError("value must not be empty")
        return quote(normalized, safe="-_.:@")

    def _paths(self, fact_id: str, version_id: str) -> StoredFactVersionPaths:
        return StoredFactVersionPaths(
            root=self.cache_dir / self._safe_component(fact_id),
            version=self.cache_dir / self._safe_component(fact_id) / "versions" / f"{self._safe_component(version_id)}.json",
            summary=self.cache_dir / self._safe_component(fact_id) / "summary.json",
            events=self.cache_dir / self._safe_component(fact_id) / "events.jsonl",
        )

    def _paths_for_fact(self, fact_id: str) -> StoredFactVersionPaths:
        return self._paths(fact_id, "placeholder")

    def _now_iso(self) -> str:
        from datetime import datetime, timezone

        return datetime.now(timezone.utc).isoformat()
