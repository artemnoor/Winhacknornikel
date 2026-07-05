from __future__ import annotations

from typing import Any


def normalize_text(value: str | None) -> str:
    if not value:
        return ""
    return " ".join(str(value).strip().split())


def unique(values: list[str]) -> list[str]:
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value in seen:
            continue
        seen.add(value)
        result.append(value)
    return result


def diff_values(old: Any, new: Any, prefix: str = "") -> tuple[dict[str, dict[str, Any]], dict[str, Any], dict[str, Any]]:
    changed: dict[str, dict[str, Any]] = {}
    added: dict[str, Any] = {}
    removed: dict[str, Any] = {}

    old_is_dict = isinstance(old, dict)
    new_is_dict = isinstance(new, dict)
    if old_is_dict and new_is_dict:
        keys = set(old) | set(new)
        for key in sorted(keys):
            path = f"{prefix}.{key}" if prefix else str(key)
            if key not in old:
                added[path] = new[key]
                continue
            if key not in new:
                removed[path] = old[key]
                continue
            sub_changed, sub_added, sub_removed = diff_values(old[key], new[key], path)
            changed.update(sub_changed)
            added.update(sub_added)
            removed.update(sub_removed)
        return changed, added, removed

    if old != new:
        changed[prefix or "value"] = {"old_value": old, "new_value": new}
    return changed, added, removed
