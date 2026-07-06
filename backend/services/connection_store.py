from dataclasses import dataclass
from collections import OrderedDict
from threading import Lock
from typing import Any
from uuid import uuid4


@dataclass
class StoredConnection:
    connection_id: str
    database_type: str
    host: str
    port: int
    database_name: str
    username: str
    database_url: str
    schema_cache: list[dict[str, Any]] | None = None
    query_cache: OrderedDict[str, Any] | None = None
    workflow_runs: OrderedDict[str, Any] | None = None
    workflow_history: list[dict[str, Any]] | None = None


class InMemoryConnectionStore:
    def __init__(self) -> None:
        self._lock = Lock()
        self._connections: dict[str, StoredConnection] = {}

    def save(
        self,
        *,
        database_type: str,
        host: str,
        port: int,
        database_name: str,
        username: str,
        database_url: str,
    ) -> StoredConnection:
        connection = StoredConnection(
            connection_id=str(uuid4()),
            database_type=database_type,
            host=host,
            port=port,
            database_name=database_name,
            username=username,
            database_url=database_url,
            query_cache=OrderedDict(),
            workflow_runs=OrderedDict(),
            workflow_history=[],
        )
        with self._lock:
            self._connections[connection.connection_id] = connection
        return connection

    def get(self, connection_id: str) -> StoredConnection | None:
        with self._lock:
            return self._connections.get(connection_id)

    def set_schema_cache(self, connection_id: str, tables: list[dict[str, Any]]) -> bool:
        with self._lock:
            connection = self._connections.get(connection_id)
            if connection is None:
                return False
            connection.schema_cache = tables
            return True

    def get_cached_query_result(self, connection_id: str, cache_key: str) -> Any | None:
        with self._lock:
            connection = self._connections.get(connection_id)
            if connection is None or connection.query_cache is None:
                return None
            cached = connection.query_cache.get(cache_key)
            if cached is not None:
                connection.query_cache.move_to_end(cache_key)
            return cached

    def set_cached_query_result(
        self,
        connection_id: str,
        cache_key: str,
        value: Any,
        *,
        max_cache_size: int,
    ) -> bool:
        with self._lock:
            connection = self._connections.get(connection_id)
            if connection is None:
                return False
            if connection.query_cache is None:
                connection.query_cache = OrderedDict()
            connection.query_cache[cache_key] = value
            connection.query_cache.move_to_end(cache_key)
            while len(connection.query_cache) > max_cache_size:
                connection.query_cache.popitem(last=False)
            return True

    def set_workflow_run(
        self,
        connection_id: str,
        run_id: str,
        payload: Any,
        *,
        max_runs: int,
    ) -> bool:
        with self._lock:
            connection = self._connections.get(connection_id)
            if connection is None:
                return False
            if connection.workflow_runs is None:
                connection.workflow_runs = OrderedDict()
            connection.workflow_runs[run_id] = payload
            connection.workflow_runs.move_to_end(run_id)
            while len(connection.workflow_runs) > max_runs:
                connection.workflow_runs.popitem(last=False)
            return True

    def get_workflow_run(self, connection_id: str, run_id: str) -> Any | None:
        with self._lock:
            connection = self._connections.get(connection_id)
            if connection is None or connection.workflow_runs is None:
                return None
            return connection.workflow_runs.get(run_id)

    def append_workflow_history(
        self,
        connection_id: str,
        *,
        run_id: str,
        question: str,
        intent: str,
        final_answer: str,
    ) -> bool:
        with self._lock:
            connection = self._connections.get(connection_id)
            if connection is None:
                return False
            if connection.workflow_history is None:
                connection.workflow_history = []
            connection.workflow_history.append(
                {
                    "run_id": run_id,
                    "question": question,
                    "intent": intent,
                    "final_answer": final_answer,
                }
            )
            connection.workflow_history = connection.workflow_history[-20:]
            return True

    def get_workflow_history(self, connection_id: str, *, limit: int = 5) -> list[dict[str, Any]]:
        with self._lock:
            connection = self._connections.get(connection_id)
            if connection is None or connection.workflow_history is None:
                return []
            return list(connection.workflow_history[-limit:])


connection_store = InMemoryConnectionStore()
