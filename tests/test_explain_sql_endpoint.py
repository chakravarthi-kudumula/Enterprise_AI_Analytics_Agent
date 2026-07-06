import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import app
from backend.services.connection_store import StoredConnection


class ExplainSQLEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_explain_sql_returns_plan(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-explain",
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
            "backend.main.explain_validated_sql",
            return_value=(True, ["Seq Scan on campaigns"], ""),
        ):
            response = self.client.post(
                "/explain-sql",
                json={
                    "connection_id": "conn-explain",
                    "sql": "SELECT campaign_name FROM campaigns",
                },
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["explain_plan"][0], "Seq Scan on campaigns")


if __name__ == "__main__":
    unittest.main()
