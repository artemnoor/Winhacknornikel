"""Dictionary module — exposes the term dictionary (Wikidata + aliases.json)
as an API for the frontend."""
from .router import get_dictionary_router

__all__ = ["get_dictionary_router"]
