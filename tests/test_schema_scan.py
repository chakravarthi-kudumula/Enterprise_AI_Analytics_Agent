import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import app
from backend.services.connection_store import InMemoryConnectionStore, StoredConnection


class SchemaScanEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_scan_schema_returns_cached_result_when_available(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-1",
            database_type="postgresql",
            host="localhost",
            port=5432,
            database_name="demo",
            username="postgres",
            database_url="postgresql+psycopg://postgres:secret@localhost:5432/demo",
            schema_cache=[
                {
                    "table_name": "campaigns",
                    "columns": [],
                    "primary_keys": [],
                    "foreign_keys": [],
                    "indexes": [],
                    "row_count": 3,
                    "sample_rows": [],
                    "scan_warnings": [],
                }
            ],
        )

        with patch("backend.main.connection_store.get", return_value=stored_connection):
            response = self.client.post("/scan-schema", json={"connection_id": "conn-1"})

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["cached"])
        self.assertEqual(payload["tables"][0]["table_name"], "campaigns")

    def test_scan_schema_refreshes_and_saves_result(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-2",
            database_type="postgresql",
            host="localhost",
            port=5432,
            database_name="demo",
            username="postgres",
            database_url="postgresql+psycopg://postgres:secret@localhost:5432/demo",
        )
        scanned_tables = [
            {
                "table_name": "performance",
                "columns": [{"name": "id", "type": "INTEGER", "nullable": False}],
                "primary_keys": ["id"],
                "foreign_keys": [],
                "indexes": ["idx_performance_id"],
                "row_count": None,
                "sample_rows": [],
                "scan_warnings": ["Row count unavailable: timeout"],
            }
        ]

        with patch("backend.main.connection_store.get", return_value=stored_connection), patch(
            "backend.main.scan_database_schema", return_value=scanned_tables
        ), patch("backend.main.connection_store.set_schema_cache", return_value=True) as cache_mock:
            response = self.client.post(
                "/scan-schema", json={"connection_id": "conn-2", "refresh": True}
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertFalse(payload["cached"])
        self.assertEqual(payload["tables"][0]["scan_warnings"][0], "Row count unavailable: timeout")
        cache_mock.assert_called_once_with("conn-2", scanned_tables)


class ConnectionStoreTests(unittest.TestCase):
    def test_connection_store_saves_and_returns_schema_cache(self) -> None:
        store = InMemoryConnectionStore()
        saved = store.save(
            database_type="postgresql",
            host="localhost",
            port=5432,
            database_name="demo",
            username="postgres",
            database_url="postgresql+psycopg://postgres:secret@localhost:5432/demo",
        )

        updated = store.set_schema_cache(
            saved.connection_id,
            [
                {
                    "table_name": "campaigns",
                    "columns": [],
                    "primary_keys": [],
                    "foreign_keys": [],
                    "indexes": [],
                    "row_count": 1,
                    "sample_rows": [],
                    "scan_warnings": [],
                }
            ],
        )

        self.assertTrue(updated)
        fetched = store.get(saved.connection_id)
        self.assertIsNotNone(fetched)
        self.assertEqual(fetched.schema_cache[0]["table_name"], "campaigns")


if __name__ == "__main__":
    unittest.main()
