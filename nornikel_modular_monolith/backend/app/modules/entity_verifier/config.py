"""Entity Verifier configuration."""
from __future__ import annotations

import os
from dataclasses import dataclass, field


def _read_bool(env_var: str, default: str = "1") -> bool:
    return os.getenv(env_var, default).strip().lower() in ("1", "true", "yes", "on")


@dataclass
class EntityVerifierSettings:
    module_name: str = "entity_verifier"
    version: str = "1.0.0"
    use_real_verifier: bool = field(default_factory=lambda: _read_bool("USE_REAL_ENTITY_VERIFIER", "1"))
    cache_dir: str = field(default_factory=lambda: os.getenv(
        "ENTITY_VERIFIER_CACHE_DIR",
        "/home/z/my-project/nornikel_modular_monolith/data/entity_verifier",
    ))
    # Batch size: send all entities in ONE LLM call (not multiple batches)
    max_entities_per_batch: int = field(default_factory=lambda: int(os.getenv("ENTITY_VERIFIER_BATCH_SIZE", "50")))
    max_context_expansions: int = field(default_factory=lambda: int(os.getenv("ENTITY_VERIFIER_MAX_EXPANSIONS", "1")))
    # LLM timeout: reduced from 90 to 45 seconds
    llm_timeout: int = field(default_factory=lambda: int(os.getenv("ENTITY_VERIFIER_LLM_TIMEOUT", "45")))
    prompt_version: str = "v1.0"
