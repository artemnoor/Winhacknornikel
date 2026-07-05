"""Entity Verifier dependencies."""
from __future__ import annotations

from app.modules.entity_verifier.config import EntityVerifierSettings
from app.modules.entity_verifier.repository import EntityVerifierRepository
from app.modules.entity_verifier.service import EntityVerifierService


_settings: EntityVerifierSettings | None = None
_repository: EntityVerifierRepository | None = None
_service: EntityVerifierService | None = None


def get_settings() -> EntityVerifierSettings:
    global _settings
    if _settings is None:
        _settings = EntityVerifierSettings()
    return _settings


def get_repository() -> EntityVerifierRepository:
    global _repository
    if _repository is None:
        _repository = EntityVerifierRepository(cache_dir=get_settings().cache_dir)
    return _repository


def get_entity_verifier_service() -> EntityVerifierService:
    global _service
    if _service is None:
        _service = EntityVerifierService(
            repository=get_repository(),
            settings=get_settings(),
        )
    return _service
