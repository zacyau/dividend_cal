"""线程安全的 TTL 缓存，带按 key 的加载互斥（避免缓存失效时同一 key 被并发重复加载）。"""

from __future__ import annotations

import threading
import time
from typing import Any, Callable

_MISS = object()


class TTLCache:
    def __init__(self, ttl: float, maxsize: int = 512):
        self.ttl = ttl
        self.maxsize = maxsize
        self._data: dict[Any, tuple[float, Any]] = {}
        self._locks: dict[Any, threading.Lock] = {}
        self._guard = threading.Lock()
        self.hits = 0
        self.misses = 0

    def _lock_for(self, key: Any) -> threading.Lock:
        with self._guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = threading.Lock()
                self._locks[key] = lock
            return lock

    def get(self, key: Any, default: Any = None) -> Any:
        with self._guard:
            item = self._data.get(key)
            if item is None:
                return default
            expires_at, value = item
            if time.monotonic() > expires_at:
                del self._data[key]
                return default
            return value

    def set(self, key: Any, value: Any, ttl: float | None = None) -> None:
        with self._guard:
            if len(self._data) >= self.maxsize:
                # 简单淘汰：删掉最早过期的条目
                oldest = min(self._data, key=lambda k: self._data[k][0])
                del self._data[oldest]
            self._data[key] = (time.monotonic() + (ttl if ttl is not None else self.ttl), value)

    def has(self, key: Any) -> bool:
        return self.get(key, _MISS) is not _MISS

    def get_or_load(self, key: Any, loader: Callable[[], Any]) -> Any:
        value = self.get(key, _MISS)
        if value is not _MISS:
            with self._guard:
                self.hits += 1
            return value
        with self._lock_for(key):
            value = self.get(key, _MISS)  # 等锁期间可能已被别的线程加载
            if value is not _MISS:
                with self._guard:
                    self.hits += 1
                return value
            with self._guard:
                self.misses += 1
            value = loader()
            self.set(key, value)
            return value

    def stats(self) -> dict:
        with self._guard:
            return {"size": len(self._data), "hits": self.hits, "misses": self.misses}
