"""In-memory job store for background pipeline runs.

Jobs API:
  POST /api/v1/jobs            → start async pipeline, returns job_id immediately
  GET  /api/v1/jobs/{job_id}   → poll status + partial results

The store is intentionally in-process (no Redis, no DB). On process restart
all jobs are lost — acceptable for Group 1; we'll re-evaluate when Group 5
(auth/roles) lands and we have a real user model.

Thread-safe via RLock.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable
from uuid import uuid4


@dataclass
class JobRecord:
    job_id: str
    kind: str  # "pipeline" | "parse" | "ocr" | "slice" | ...
    status: str  # "pending" | "running" | "ok" | "failed" | "cancelled"
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    # Progress log: list of {ts, stage, status, message}
    log: list[dict[str, Any]] = field(default_factory=list)
    # Partial results per stage (filled as stages complete).
    stages: dict[str, Any] = field(default_factory=dict)
    # Final summary (filled when status becomes "ok").
    summary: dict[str, Any] | None = None
    # Error message (filled when status becomes "failed").
    error: str | None = None
    # Cancellation flag — checked by the worker between stages.
    _cancel: threading.Event = field(default_factory=threading.Event)

    def add_log(self, stage: str, status: str, message: str) -> None:
        entry = {
            "ts": time.time(),
            "stage": stage,
            "status": status,
            "message": message,
        }
        self.log.append(entry)
        self.updated_at = time.time()
        # Forward to the WebSocket log service (best-effort, non-blocking).
        # If the service is down or unreachable, the entry is still in self.log
        # and will be visible via GET /api/v1/jobs/{job_id}.
        try:
            import os
            import urllib.request
            import urllib.error
            import threading

            url = os.getenv("PIPELINE_LOG_SERVICE_URL", "http://127.0.0.1:3003")
            payload = {"job_id": self.job_id, **entry}

            def _post() -> None:
                try:
                    req = urllib.request.Request(
                        f"{url}/emit",
                        data=__import__("json").dumps(payload).encode("utf-8"),
                        headers={"Content-Type": "application/json"},
                        method="POST",
                    )
                    urllib.request.urlopen(req, timeout=1.0).read()
                except Exception:
                    pass  # Best-effort — don't fail the pipeline.

            threading.Thread(target=_post, daemon=True).start()
        except Exception:
            pass

    def set_stage(self, name: str, result: Any) -> None:
        self.stages[name] = result
        self.updated_at = time.time()

    def to_dict(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "kind": self.kind,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "elapsed_seconds": time.time() - self.created_at,
            "log": list(self.log),
            "stages": dict(self.stages),
            "summary": self.summary,
            "error": self.error,
            "cancelled": self._cancel.is_set(),
        }


class JobStore:
    """Thread-safe in-memory store of job records."""

    def __init__(self, max_jobs: int = 100) -> None:
        self._jobs: dict[str, JobRecord] = {}
        self._lock = threading.RLock()
        self._max_jobs = max_jobs

    def create(self, kind: str) -> JobRecord:
        job_id = str(uuid4())
        record = JobRecord(job_id=job_id, kind=kind, status="pending")
        with self._lock:
            self._jobs[job_id] = record
            # Evict oldest if over capacity.
            if len(self._jobs) > self._max_jobs:
                oldest = min(self._jobs.values(), key=lambda r: r.created_at)
                self._jobs.pop(oldest.job_id, None)
        return record

    def get(self, job_id: str) -> JobRecord | None:
        with self._lock:
            return self._jobs.get(job_id)

    def list(self) -> list[JobRecord]:
        with self._lock:
            return sorted(self._jobs.values(), key=lambda r: r.created_at, reverse=True)

    def cancel(self, job_id: str) -> bool:
        with self._lock:
            record = self._jobs.get(job_id)
            if record is None:
                return False
            if record.status in {"ok", "failed", "cancelled"}:
                return False
            record._cancel.set()
            record.status = "cancelled"
            record.updated_at = time.time()
            return True

    def delete(self, job_id: str) -> bool:
        with self._lock:
            return self._jobs.pop(job_id, None) is not None
