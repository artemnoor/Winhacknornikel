from __future__ import annotations

import os
import tempfile
from dataclasses import dataclass, field
from pathlib import Path


def _read_bool(name: str, default: str = "1") -> bool:
    raw = os.getenv(name, default).strip().lower()
    return raw not in {"0", "false", "no", "off"}


@dataclass(frozen=True)
class ExpertReviewSettings:
    module_name: str = "expert_review"
    version: str = "1.0.0"
    use_real_expert_review: bool = field(default_factory=lambda: _read_bool("USE_REAL_EXPERT_REVIEW", "1"))
    cache_dir: Path = field(
        default_factory=lambda: Path(
            os.getenv(
                "EXPERT_REVIEW_CACHE_DIR",
                str(Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "expert_review"),
            )
        )
    )
    approved_roles: tuple[str, ...] = ("expert", "lead_expert", "admin")
