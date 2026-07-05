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


def is_approved_role(role: str | None) -> bool:
    return (role or "").strip().lower() in {"expert", "lead_expert", "admin"}


def status_for_action(action: str, reviewer_role: str | None, previous_status: str | None) -> tuple[str, bool]:
    action = (action or "").strip().lower()
    if action == "approve":
        if is_approved_role(reviewer_role):
            return "green", True
        return "needs_review", False
    if action == "reject":
        return "rejected", False
    if action == "request_changes":
        return "needs_revision", False
    if action == "mark_as_disputed":
        return "disputed", False
    if action == "resolve_contradiction":
        return "resolved", False
    if action == "add_comment":
        return previous_status or "commented", False
    return previous_status or "needs_review", False


def build_change_summary(previous_status: str | None, new_status: str | None, action: str) -> str:
    return f"{action}: {previous_status or 'unknown'} -> {new_status or 'unknown'}"
