import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import app
from backend.services.connection_store import StoredConnection


class VisualizeResultsEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_visualize_results_returns_chart_spec(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-visualize",
            database_type="postgresql",
            host="localhost",
            port=5432,
            database_name="ctr_sample",
            username="postgres",
            database_url="postgresql+psycopg://postgres:secret@localhost:5432/ctr_sample",
            schema_cache=[{"table_name": "daily_performance", "columns": []}],
        )

        with patch("backend.main.connection_store.get", return_value=stored_connection):
            response = self.client.post(
                "/visualize-results",
                json={
                    "connection_id": "conn-visualize",
                    "results": [
                        {"campaign_name": "Campaign A", "ctr": 0.05},
                        {"campaign_name": "Campaign B", "ctr": 0.06},
                    ],
                    "title": "CTR by Campaign",
                },
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["chart"]["type"], "bar")
        self.assertEqual(payload["chart"]["title"], "CTR by Campaign")


if __name__ == "__main__":
    unittest.main()
