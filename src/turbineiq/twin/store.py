"""One database connection for a long-running service, opened again when it is lost.

The ingest and health services write from the MQTT client's network thread. An error
that escapes there ends that thread without ending the process: the service looks alive
and stores nothing more. So a lost connection is opened again, and a statement the
database refuses is rolled back, which leaves the connection usable for the next one.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import TypeVar

_log = logging.getLogger(__name__)
T = TypeVar("T")


class StoreError(RuntimeError):
    """The database could not take this write. The service carries on with the next one."""


class Store:
    def __init__(self, connection, reconnect: Callable[[], object] | None = None) -> None:
        self.connection = connection
        self._reconnect = reconnect

    def run(self, work: Callable[[object], T]) -> T:
        """``work(connection)`` with its own commit. Raises ``StoreError`` when it cannot be done."""

        for last_try in (False, True):
            try:
                if self.connection is None:
                    self.connection = self._reconnect()
                    _log.info("connected to the database again")
                return work(self.connection)
            except Exception as exc:  # noqa: BLE001 - whatever failed must not end the network thread
                lost = self._discard_if_lost()
                if last_try or not lost:
                    raise StoreError(f"{type(exc).__name__}: {str(exc).strip()}") from exc
        raise AssertionError("unreachable")

    def _discard_if_lost(self) -> bool:
        """Rolls back. True when the connection is gone and a new one can be opened."""

        if self.connection is not None:
            try:
                self.connection.rollback()
                if not getattr(self.connection, "closed", False):
                    return False
            except Exception:  # noqa: BLE001 - a broken connection cannot roll back either
                pass
            if self._reconnect is None:
                return False
            self.connection = None
        return True

    def close(self) -> None:
        if self.connection is not None:
            self.connection.close()
