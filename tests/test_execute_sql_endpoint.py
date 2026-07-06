import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import app
from backend.schemas import SQLExecutionResult
from backend.services.connection_store import StoredConnection


class ExecuteSQLEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_execute_sql_returns_execution_report(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-execute",
            database_type="postgresql",
            host="localhost",
            port=5432,
            database_name="ctr_sample",
            username="postgres",
            database_url="postgresql+psycopg://postgres:secret@localhost:5432/ctr_sample",
            schema_cache=[
                {
                    "table_name": "campaigns",
                    "columns": [
                        {"name": "campaign_id", "type": "INTEGER", "nullable": False},
                        {"name": "campaign_name", "type": "TEXT", "nullable": False},
                    ],
                    "primary_keys": [],
                    "foreign_keys": [],
                    "indexes": [],
                    "row_count": 1,
                    "sample_rows": [],
                    "scan_warnings": [],
                }
            ],
        )

        with patch("backend.main.connection_store.get", return_value=stored_connection), patch(
            "backend.main.connection_store.get_cached_query_result", return_value=None
        ), patch(
            "backend.main.execute_validated_sql",
            return_value=SQLExecutionResult(
                ok=True,
                results=[{"campaign_name": "Brand Search"}],
                row_count=1,
                returned_rows=1,
                returned_columns=1,
                execution_ms=9,
                timed_out=False,
                row_limit_applied=False,
                column_limit_applied=False,
                warnings=[],
                error_type="",
                error_message="",
                page=1,
                page_size=100,
                total_available_rows=1,
                cache_hit=False,
                query_fingerprint="abc123",
                csv_data="campaign_name\r\nBrand Search\r\n",
            ),
        ), patch("backend.main.connection_store.set_cached_query_result", return_value=True):
            response = self.client.post(
                "/execute-sql",
                json={
                    "connection_id": "conn-execute",
                    "sql": "SELECT campaign_name FROM campaigns",
                    "page": 1,
                    "page_size": 100,
                },
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["execution"]["ok"])
        self.assertEqual(payload["execution"]["execution_ms"], 9)
        self.assertIn("campaign_name", payload["execution"]["csv_data"])


if __name__ == "__main__":
    unittest.main()
