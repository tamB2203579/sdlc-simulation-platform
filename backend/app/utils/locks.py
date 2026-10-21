"""Process-local lock registries keyed by resource ID."""

import threading
from typing import Callable, Dict, Generic, TypeVar

LockT = TypeVar("LockT")


class KeyedLocks(Generic[LockT]):
    """Hands out one lock per key, created on first use and reused afterwards."""

    def __init__(self, factory: Callable[[], LockT]) -> None:
        self._factory = factory
        self._locks: Dict[str, LockT] = {}
        self._guard = threading.Lock()

    def get(self, key: str) -> LockT:
        """Return the lock for ``key``, creating it if needed."""
        with self._guard:
            lock = self._locks.get(key)
            if lock is None:
                lock = self._locks[key] = self._factory()
            return lock
