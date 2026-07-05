"""Embedding cache + provider abstraction.

Supports multiple embedding providers:
  - yandex: Yandex text-embeddings-v2 (256 dim, via OpenAI-compatible API)
  - local:  sentence-transformers (if installed) or lexical TF-IDF fallback
  - tfidf:  sklearn TF-IDF (keyword-based, no model download needed)
  - mock:   deterministic hash-based vectors (for testing)
  - auto:   tries yandex → local → tfidf → mock

Cache key: hash(text + provider + model_version).
Cache is file-backed (JSONL) and survives process restarts.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
from collections import Counter
from pathlib import Path
from threading import RLock
from typing import Any

# ---- Provider selection ----

_PROVIDER = os.getenv("SEMANTIC_SEARCH_PROVIDER", "auto").strip().lower()

def get_provider() -> str:
    """Return the active embedding provider."""
    if _PROVIDER == "auto":
        if _yandex_available():
            return "yandex"
        if _local_available():
            return "local"
        if _tfidf_available():
            return "tfidf"
        return "mock"
    return _PROVIDER


def _yandex_available() -> bool:
    return bool(os.getenv("YANDEX_API_KEY") and os.getenv("YANDEX_FOLDER_ID"))


def _local_available() -> bool:
    try:
        import importlib
        return importlib.util.find_spec("sentence_transformers") is not None
    except Exception:
        return False


def _tfidf_available() -> bool:
    """sklearn TF-IDF is always available if sklearn is installed."""
    try:
        import importlib.util
        return importlib.util.find_spec("sklearn") is not None
    except Exception:
        try:
            import sklearn  # noqa
            return True
        except Exception:
            return False


# ---- Cache ----

_CACHE_DIR = Path(
    os.getenv("EMBEDDING_CACHE_DIR", str(Path(tempfile.gettempdir()) / "nornikel_modular_monolith" / "embeddings"))
)
_CACHE_DIR.mkdir(parents=True, exist_ok=True)
_CACHE_FILE = _CACHE_DIR / "embeddings_cache.jsonl"
_CACHE_LOCK = RLock()
_CACHE_INDEX: dict[str, dict[str, Any]] = {}  # key → {embedding, provider, model, text_hash, doc_id, slice_id}


def _load_cache():
    """Load cache index from file (lazy, once)."""
    if _CACHE_INDEX:
        return
    if not _CACHE_FILE.exists():
        return
    with _CACHE_LOCK:
        with _CACHE_FILE.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    entry = json.loads(line)
                    key = entry.get("key")
                    if key:
                        _CACHE_INDEX[key] = entry
                except Exception:
                    continue


def _cache_key(text: str, provider: str, model: str, input_type: str = "doc") -> str:
    """Build cache key from text hash + provider + model + input_type.

    input_type is critical: query and document embeddings use different models
    (e.g. Yandex text-embeddings-v2-doc vs text-embeddings-v2-query).
    Mixing them in the same cache key would return wrong embeddings.
    """
    text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    return f"{provider}:{model}:{input_type}:{text_hash}"


def _get_cached(key: str) -> list[float] | None:
    _load_cache()
    entry = _CACHE_INDEX.get(key)
    if entry:
        return entry.get("embedding")
    return None


def _set_cached(key: str, embedding: list[float], provider: str, model: str, doc_id: str = "", slice_id: str = ""):
    entry = {
        "key": key,
        "embedding": embedding,
        "provider": provider,
        "model": model,
        "doc_id": doc_id,
        "slice_id": slice_id,
    }
    with _CACHE_LOCK:
        _CACHE_INDEX[key] = entry
        with _CACHE_FILE.open("a", encoding="utf-8") as f:
            f.write(json.dumps(entry, ensure_ascii=False) + "\n")


# ---- Public API ----

def embed_text(text: str, model_type: str = "doc", doc_id: str = "", slice_id: str = "") -> list[float] | None:
    """Embed text using the configured provider. Returns None on failure.

    Args:
        text: Text to embed.
        model_type: "doc" for documents, "query" for queries.
        doc_id: Optional document_id for cache key.
        slice_id: Optional slice_id for cache key.
    """
    provider = get_provider()
    text = " ".join(text.split())  # normalize whitespace

    # Build model name for cache key
    if provider == "yandex":
        model = f"yandex-v2-{model_type}"
    elif provider == "local":
        model = f"local-{model_type}"
    elif provider == "tfidf":
        model = f"tfidf-{model_type}"
    else:
        model = f"mock-{model_type}"

    key = _cache_key(text, provider, model, input_type=model_type)
    cached = _get_cached(key)
    if cached is not None:
        return cached

    # Compute embedding
    embedding = None
    if provider == "yandex":
        embedding = _embed_yandex(text, model_type)
    elif provider == "local":
        embedding = _embed_local(text, model_type)
    elif provider == "tfidf":
        embedding = _embed_tfidf(text, model_type)
    elif provider == "mock":
        embedding = _embed_mock(text)

    if embedding is not None:
        _set_cached(key, embedding, provider, model, doc_id, slice_id)

    return embedding


def embed_batch(texts: list[str], model_type: str = "doc", doc_id: str = "") -> list[list[float] | None]:
    """Embed multiple texts. Uses cache for each. No limit on count."""
    return [embed_text(text, model_type, doc_id=doc_id, slice_id=f"slice-{i}") for i, text in enumerate(texts)]


def embed_query(text: str) -> list[float] | None:
    """Embed a search query."""
    return embed_text(text, model_type="query")


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = sum(x * x for x in a) ** 0.5
    norm_b = sum(y * y for y in b) ** 0.5
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def cache_stats() -> dict[str, Any]:
    """Return cache statistics."""
    _load_cache()
    return {
        "total_cached": len(_CACHE_INDEX),
        "cache_file": str(_CACHE_FILE),
        "provider": get_provider(),
        "cache_dir": str(_CACHE_DIR),
    }


# ---- Provider implementations ----

def _embed_yandex(text: str, model_type: str) -> list[float] | None:
    """Yandex text-embeddings-v2 via OpenAI-compatible API (urllib)."""
    import urllib.request

    folder_id = os.getenv("YANDEX_FOLDER_ID", "")
    api_key = os.getenv("YANDEX_API_KEY", "")
    model = f"emb://{folder_id}/text-embeddings-v2-{model_type}/latest"

    payload = json.dumps({
        "model": model,
        "input": text,
        "encoding_format": "float",
    }).encode("utf-8")

    req = urllib.request.Request(
        "https://ai.api.cloud.yandex.net/v1/embeddings",
        data=payload,
        headers={
            "Authorization": f"Bearer {api_key}",
            "x-folder-id": folder_id,
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
            return data.get("data", [{}])[0].get("embedding")
    except Exception as e:
        print(f"[embeddings] yandex error: {e}")
        return None


def _embed_local(text: str, model_type: str) -> list[float] | None:
    """Local sentence-transformers (if installed)."""
    try:
        from sentence_transformers import SentenceTransformer
        model_name = os.getenv("SEMANTIC_SEARCH_MODEL", "paraphrase-multilingual-MiniLM-L12-v2")
        model = SentenceTransformer(model_name)
        emb = model.encode(text, normalize_embeddings=True)
        return emb.tolist()
    except Exception:
        return None


# ---- TF-IDF vocabulary (shared across all texts) ----

# Global vocabulary: token → index. Built incrementally as texts are embedded.
_TFIDF_VOCAB: dict[str, int] = {}
_TFIDF_DF: Counter = Counter()  # document frequency
_TFIDF_DOC_COUNT = 0
_TFIDF_LOCK = RLock()
_TFIDF_DIM = 256  # vocabulary size (truncated)

def _tokenize(text: str) -> list[str]:
    """Simple tokenizer for TF-IDF: lowercase, split on non-alphanumeric."""
    text = text.lower().strip()
    tokens = re.findall(r'[a-zа-яё0-9]+', text)
    # Filter very short tokens
    return [t for t in tokens if len(t) >= 2]


def _embed_tfidf(text: str, model_type: str) -> list[float] | None:
    """sklearn-free TF-IDF embedding (keyword-based, 256 dim).

    Not truly semantic — it's a bag-of-words approach. But it works offline,
    requires no model download, and provides reasonable keyword-based search.
    """
    global _TFIDF_DOC_COUNT

    tokens = _tokenize(text)
    if not tokens:
        # Return zero vector for empty text
        return [0.0] * _TFIDF_DIM

    with _TFIDF_LOCK:
        # Add new tokens to vocabulary
        for token in tokens:
            if token not in _TFIDF_VOCAB and len(_TFIDF_VOCAB) < _TFIDF_DIM:
                _TFIDF_VOCAB[token] = len(_TFIDF_VOCAB)
            # Update document frequency
            _TFIDF_DF[token] += 1
        _TFIDF_DOC_COUNT += 1

        # Build TF-IDF vector
        tf = Counter(tokens)
        vec = [0.0] * _TFIDF_DIM
        for token, count in tf.items():
            idx = _TFIDF_VOCAB.get(token)
            if idx is None or idx >= _TFIDF_DIM:
                continue
            # TF (term frequency)
            tf_val = count / len(tokens)
            # IDF (inverse document frequency)
            df = _TFIDF_DF.get(token, 1)
            idf_val = math.log((_TFIDF_DOC_COUNT + 1) / (df + 1)) + 1
            vec[idx] = tf_val * idf_val

        # Normalize (L2)
        norm = sum(v * v for v in vec) ** 0.5
        if norm > 0:
            vec = [v / norm for v in vec]

    return vec


def _embed_mock(text: str) -> list[float]:
    """Deterministic mock embedding (hash-based, 64 dim)."""
    h = hashlib.sha256(text.encode("utf-8")).digest()
    # Use first 64 bytes as float values (normalized)
    vec = [(b / 255.0) * 2 - 1 for b in h[:64]]
    # Pad to 64 if short
    while len(vec) < 64:
        vec.append(0.0)
    # Normalize
    norm = sum(v * v for v in vec) ** 0.5
    if norm > 0:
        vec = [v / norm for v in vec]
    return vec
