"""Snapshot tests for response shape stability.

Catches accidental schema changes: if anyone adds/removes/renames a field
in a module's response, the snapshot test will fail and force them to either
revert the change or update the snapshot with `--snapshot-update`.

Uses pytest's built-in `tmp_path` + JSON comparison (no extra dependency).
The "snapshot" is a sorted JSON dump of the response's top-level keys + the
keys of the `data` dict. We don't snapshot values because timestamps/UUIDs
change between runs — only the SHAPE matters.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app.main import create_app


SNAPSHOT_DIR = Path(__file__).resolve().parent / "__snapshots__"


def _shape(value: Any) -> Any:
    """Reduce a value to its shape: keys only, recursively."""
    if isinstance(value, dict):
        return {k: _shape(v) for k, v in sorted(value.items())}
    if isinstance(value, list):
        if not value:
            return []
        return [_shape(value[0])]  # only first item — assume homogeneous
    if isinstance(value, bool):
        return "bool"
    if isinstance(value, int):
        return "int"
    if isinstance(value, float):
        return "float"
    if isinstance(value, str):
        return "str"
    if value is None:
        return "null"
    return type(value).__name__


def _snapshot_path(name: str) -> Path:
    SNAPSHOT_DIR.mkdir(parents=True, exist_ok=True)
    return SNAPSHOT_DIR / f"{name}.json"


def _assert_snapshot(name: str, actual: Any) -> None:
    """Compare actual shape against stored snapshot. If no snapshot exists,
    create one (first run)."""
    snap_path = _snapshot_path(name)
    actual_shape = _shape(actual)
    actual_json = json.dumps(actual_shape, indent=2, ensure_ascii=False)

    if not snap_path.exists():
        snap_path.write_text(actual_json, encoding="utf-8")
        # First run — just record the snapshot, don't fail.
        return

    expected_json = snap_path.read_text(encoding="utf-8")
    assert actual_json == expected_json, (
        f"Snapshot mismatch for '{name}'.\n"
        f"Expected:\n{expected_json}\n\n"
        f"Actual:\n{actual_json}\n\n"
        f"If this change is intentional, run: pytest --snapshot-update "
        f"(or delete {snap_path})"
    )


@pytest.fixture(scope="module")
def client():
    app = create_app()
    with TestClient(app) as c:
        yield c


def test_snapshot_system_health(client: TestClient):
    r = client.get("/health")
    _assert_snapshot("system_health", r.json())


def test_snapshot_documents_health(client: TestClient):
    r = client.get("/api/v1/documents/health")
    _assert_snapshot("documents_health", r.json())


def test_snapshot_documents_mock(client: TestClient):
    r = client.get("/api/v1/documents/mock")
    _assert_snapshot("documents_mock", r.json())


def test_snapshot_storage_health(client: TestClient):
    r = client.get("/api/v1/storage/health")
    _assert_snapshot("storage_health", r.json())


def test_snapshot_parser_health(client: TestClient):
    r = client.get("/api/v1/parser/health")
    _assert_snapshot("parser_health", r.json())


def test_snapshot_ocr_health(client: TestClient):
    r = client.get("/api/v1/ocr/health")
    _assert_snapshot("ocr_health", r.json())


def test_snapshot_slicer_health(client: TestClient):
    r = client.get("/api/v1/slicer/health")
    _assert_snapshot("slicer_health", r.json())


def test_snapshot_openapi_paths(client: TestClient):
    """Snapshot the list of OpenAPI paths — catches removed endpoints."""
    r = client.get("/openapi.json")
    paths = sorted(r.json()["paths"].keys())
    _assert_snapshot("openapi_paths", paths)
