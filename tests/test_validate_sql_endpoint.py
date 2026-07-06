import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import app
from backend.services.connection_store import StoredConnection


class ValidateSQLEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_validate_sql_returns_rich_report(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-validate",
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

        with patch("backend.main.connection_store.get", return_value=stored_connection):
            response = self.client.post(
                "/validate-sql",
                json={
                    "connection_id": "conn-validate",
                    "sql": "SELECT campaign_name FROM campaigns",
                },
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["validation"]["safe"])
        self.assertIn("campaigns", payload["validation"]["referenced_tables"])
        self.assertTrue(payload["validation"]["row_limit_applied"])


if __name__ == "__main__":
    unittest.main()
