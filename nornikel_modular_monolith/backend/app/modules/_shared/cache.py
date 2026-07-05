"""TTL cache helper for /status endpoints.

Reading `/api/v1/{module}/status` walks the filesystem (globbing metadata.json
files). With 100+ documents this becomes noticeable. A short TTL cache (5s by
default) collapses repeated calls within the same window into a single FS scan.
"""
from __future__ import annotations

import time
from collections.abc import Callable, Hashable
from threading import RLock
from typing import Any, TypeVar

T = TypeVar("T")


def status_cache_key(module: str, *extra: Any) -> tuple[Any, ...]:
    """Build a cache key from the module name plus any extra discriminating args."""
    return (module, *extra)


class StatusCache:
    """Per-process TTL cache for /status responses.

    Usage in a router::

        from app.modules._shared.cache import StatusCache
        _cache = StatusCache(ttl_seconds=5.0)

        @router.get("/status")
        def status_endpoint(service = Depends(...)):
            return _cache.get_or_compute("documents", service.status)

    The cache is intentionally simple (in-process, single instance). When the
    process restarts the cache is empty — that's fine, /status is cheap on a
    cold start (just slower than warm).
    """

    def __init__(self, ttl_seconds: float = 5.0) -> None:
        self.ttl = ttl_seconds
        self._store: dict[Any, tuple[float, Any]] = {}
        self._lock = RLock()

    def get_or_compute(self, key: Any, compute_fn: Callable[[], T]) -> T:
        now = time.monotonic()
        with self._lock:
            cached = self._store.get(key)
            if cached is not None:
                expires_at, value = cached
                if now < expires_at:
                    return value  # type: ignore[return-value]
                self._store.pop(key, None)
        value = compute_fn()
        now = time.monotonic()
        with self._lock:
            self._store[key] = (now + self.ttl, value)
            # Opportunistic cleanup: drop expired entries to bound memory.
            if len(self._store) > 64:
                expired = [k for k, (exp, _) in self._store.items() if now >= exp]
                for k in expired:
                    self._store.pop(k, None)
        return value  # type: ignore[return-value]

    def invalidate(self, key: Any | None = None) -> None:
        with self._lock:
            if key is None:
                self._store.clear()
            else:
                self._store.pop(key, None)


def ttl_cached(
    ttl_seconds: float = 5.0,
) -> Callable[[Callable[..., T]], Callable[..., T]]:
    """Decorator: cache the result of a method/function for `ttl_seconds`.

    Thread-safe via a single RLock guarding the internal store.
    The cache key is built from ALL call args (positional + keyword).
    Use only for methods whose result is cheap to recompute within the TTL
    but expensive to compute cold (e.g. /status walking the filesystem).
    """
    def decorator(fn: Callable[..., T]) -> Callable[..., T]:
        store: dict[tuple[Any, ...], tuple[float, T]] = {}
        lock = RLock()

        def wrapper(*args: Any, **kwargs: Any) -> T:
            # Drop `self` from args if present — it's not hashable but its id is.
            key_args = args[1:] if args and hasattr(args[0], "__dict__") else args
            try:
                key = (*key_args, tuple(sorted(kwargs.items())))
            except TypeError:
                # Non-hashable args — bypass cache.
                return fn(*args, **kwargs)

            now = time.monotonic()
            with lock:
                cached = store.get(key)
                if cached is not None:
                    expires_at, value = cached
                    if now < expires_at:
                        return value
                    store.pop(key, None)

            value = fn(*args, **kwargs)
            with lock:
                store[key] = (now + ttl_seconds, value)
                # Opportunistic cleanup: drop expired entries to bound memory.
                if len(store) > 64:
                    expired = [k for k, (exp, _) in store.items() if now >= exp]
                    for k in expired:
                        store.pop(k, None)
            return value

        # Expose a manual invalidation hook for tests / admin endpoints.
        def invalidate() -> None:
            with lock:
                store.clear()

        wrapper.invalidate = invalidate  # type: ignore[attr-defined]
        return wrapper

    return decorator
