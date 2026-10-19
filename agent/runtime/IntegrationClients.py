"""Reference-counted integration generations, retired off the backend loop."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import RLock
from typing import Any, Iterator
import logging


class IntegrationClients:
    def __init__(self, **clients: Any) -> None:
        self._clients = clients
        self._uses: dict[int, int] = {}
        self._retired: dict[int, Any] = {}
        self._lock = RLock()
        self._closing = False
        self._closer = ThreadPoolExecutor(max_workers=2, thread_name_prefix="integration-close")

    def replace(self, **clients: Any) -> None:
        with self._lock:
            if self._closing:
                raise RuntimeError("Runtime integrations are closed")
            old = dict(self._clients)
            self._clients.update(clients)
            live = {id(value) for value in self._clients.values() if value is not None}
            for value in old.values():
                if value is not None and id(value) not in live:
                    self._retired[id(value)] = value
            self._collect()

    @contextmanager
    def acquire(self) -> Iterator[dict[str, Any]]:
        with self._lock:
            if self._closing:
                raise RuntimeError("Runtime integrations are closed")
            snapshot = dict(self._clients)
            unique = {id(value): value for value in snapshot.values() if value is not None}
            for key in unique:
                self._uses[key] = self._uses.get(key, 0) + 1
        try:
            yield snapshot
        finally:
            with self._lock:
                for key in unique:
                    self._uses[key] -= 1
                    if not self._uses[key]:
                        del self._uses[key]
                self._collect()

    def _collect(self) -> None:
        for key, value in list(self._retired.items()):
            if self._uses.get(key, 0):
                continue
            del self._retired[key]
            if callable(getattr(value, "close", None)):
                self._closer.submit(self._close, value)
        if self._closing and not self._uses:
            self._closer.shutdown(wait=False)

    def close(self) -> None:
        with self._lock:
            if self._closing:
                return
            self._closing = True
            self._retired.update({id(value):value for value in self._clients.values() if value is not None})
            self._clients.clear()
            self._collect()

    @staticmethod
    def _close(value: Any) -> None:
        close = getattr(value, "close", None)
        if close is not None:
            try:
                close()
            except Exception:
                logging.getLogger(__name__).exception("Closing a retired integration failed")
