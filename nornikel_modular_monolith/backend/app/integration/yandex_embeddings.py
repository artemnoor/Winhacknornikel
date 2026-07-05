"""Yandex Embeddings adapter — uses Yandex text-embeddings-v2 API.

Yandex uses separate models for documents and queries:
  - emb://{folder_id}/text-embeddings-v2-doc/latest   (for indexing)
  - emb://{folder_id}/text-embeddings-v2-query/latest  (for queries)

Uses urllib (not requests/openai SDK) to avoid dependency issues.
Falls back to None if credentials not configured.
"""
from __future__ import annotations

import json
import os
import urllib.request
import urllib.error
from typing import Any

_API_KEY = os.getenv("YANDEX_API_KEY", "")
_FOLDER_ID = os.getenv("YANDEX_FOLDER_ID", "")
# OpenAI-compatible endpoint (works, unlike the native /foundationModels/v1/embedding)
_EMBED_URL = "https://ai.api.cloud.yandex.net/v1/embeddings"
_DOC_MODEL = f"emb://{_FOLDER_ID}/text-embeddings-v2-doc/latest"
_QUERY_MODEL = f"emb://{_FOLDER_ID}/text-embeddings-v2-query/latest"


def is_available() -> bool:
    return bool(_API_KEY and _FOLDER_ID)


def get_embedding(text: str, model_type: str = "doc") -> list[float] | None:
    """Get embedding from Yandex API.

    Args:
        text: Text to embed.
        model_type: "doc" for documents, "query" for queries.

    Returns:
        Embedding vector (list of floats) or None if failed.
    """
    if not is_available():
        return None

    model = _DOC_MODEL if model_type == "doc" else _QUERY_MODEL
    text = " ".join(text.split())  # normalize whitespace

    # OpenAI-compatible request format
    payload = json.dumps({
        "model": model,
        "input": text,
        "encoding_format": "float",
    }).encode("utf-8")

    req = urllib.request.Request(
        _EMBED_URL,
        data=payload,
        headers={
            "Authorization": f"Bearer {_API_KEY}",
            "x-folder-id": _FOLDER_ID,
            "Content-Type": "application/json",
        },
        method="POST",
    )

    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            # OpenAI format: {"data": [{"embedding": [...]}]}
            return data.get("data", [{}])[0].get("embedding")
    except Exception as e:
        print(f"[yandex_embeddings] error: {e}")
        return None


def cosine_similarity(a: list[float], b: list[float]) -> float:
    """Compute cosine similarity between two vectors."""
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(y * y for y in b) ** 0.5
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def embed_documents(texts: list[str]) -> list[list[float] | None]:
    """Embed multiple documents. Returns list of embeddings (or None for failures)."""
    return [get_embedding(text, "doc") for text in texts]


def embed_query(text: str) -> list[float] | None:
    """Embed a search query."""
    return get_embedding(text, "query")


def search_similar(
    query: str,
    documents: list[dict[str, Any]],
    text_field: str = "text",
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Search for documents similar to query using Yandex embeddings.

    Args:
        query: Search query text.
        documents: List of document dicts with text_field.
        text_field: Field name containing text to match.
        limit: Max results.

    Returns:
        List of {document, score} sorted by similarity.
    """
    if not is_available():
        return []

    query_emb = embed_query(query)
    if not query_emb:
        return []

    # Embed all documents
    doc_texts = [doc.get(text_field, "") for doc in documents]
    doc_embeddings = embed_documents(doc_texts)

    # Compute scores
    scored = []
    for i, (doc, emb) in enumerate(zip(documents, doc_embeddings)):
        if emb is None:
            continue
        score = cosine_similarity(query_emb, emb)
        scored.append({**doc, "_score": score, "_index": i})

    scored.sort(key=lambda x: x["_score"], reverse=True)
    return scored[:limit]
