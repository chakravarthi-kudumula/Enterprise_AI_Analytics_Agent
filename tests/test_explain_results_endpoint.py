import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import app
from backend.services.connection_store import StoredConnection


class ExplainResultsEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_explain_results_returns_structured_business_output(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-explain-results",
            database_type="postgresql",
            host="localhost",
            port=5432,
            database_name="ctr_sample",
            username="postgres",
            database_url="postgresql+psycopg://postgres:secret@localhost:5432/ctr_sample",
            schema_cache=[
                {
                    "table_name": "daily_performance",
                    "columns": [
                        {"name": "campaign_id", "type": "INTEGER", "nullable": False},
                        {"name": "ctr", "type": "FLOAT", "nullable": False},
                    ],
                    "primary_keys": [],
                    "foreign_keys": [],
                    "indexes": [],
                    "row_count": 10,
                    "sample_rows": [],
                    "scan_warnings": [],
                }
            ],
        )

        with patch("backend.main.connection_store.get", return_value=stored_connection), patch(
            "backend.main.generate_result_explanation",
            return_value=(
                {
                    "business_summary": "Campaign A leads with the highest CTR.",
                    "key_findings": ["Campaign A reached 5.8% CTR."],
                    "possible_reasons": ["This may suggest stronger audience targeting."],
                    "next_recommended_question": "How has Campaign A CTR changed week over week?",
                    "sample_size": 2,
                    "statistics": {"row_count": 2, "columns": ["campaign_name", "ctr"], "numeric_columns": {}},
                },
                [],
            ),
        ):
            response = self.client.post(
                "/explain-results",
                json={
                    "connection_id": "conn-explain-results",
                    "question": "Show top campaigns by CTR",
                    "sql": "SELECT campaign_name, ctr FROM daily_performance LIMIT 10",
                    "results": [
                        {"campaign_name": "Campaign A", "ctr": 0.058},
                        {"campaign_name": "Campaign B", "ctr": 0.044},
                    ],
                },
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["explanation"]["business_summary"], "Campaign A leads with the highest CTR.")
        self.assertEqual(payload["explanation"]["next_recommended_question"], "How has Campaign A CTR changed week over week?")

    def test_explain_results_uses_cached_explanation_when_available(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-explain-cache",
            database_type="postgresql",
            host="localhost",
            port=5432,
            database_name="ctr_sample",
            username="postgres",
            database_url="postgresql+psycopg://postgres:secret@localhost:5432/ctr_sample",
            schema_cache=[
                {
                    "table_name": "daily_performance",
                    "columns": [{"name": "ctr", "type": "FLOAT", "nullable": False}],
                    "primary_keys": [],
                    "foreign_keys": [],
                    "indexes": [],
                    "row_count": 10,
                    "sample_rows": [],
                    "scan_warnings": [],
                }
            ],
        )

        cached_explanation = {
            "business_summary": "Cached explanation.",
            "key_findings": ["Cached finding."],
            "possible_reasons": [],
            "next_recommended_question": "Cached next question?",
            "sample_size": 1,
            "statistics": {"row_count": 1, "columns": ["ctr"], "numeric_columns": {}},
            "analysis_type": "ranking",
            "confidence": "high",
            "cache_hit": False,
        }

        with patch("backend.main.connection_store.get", return_value=stored_connection), patch(
            "backend.main.connection_store.get_cached_query_result",
            return_value=cached_explanation,
        ), patch("backend.main.generate_result_explanation") as mocked_generate:
            response = self.client.post(
                "/explain-results",
                json={
                    "connection_id": "conn-explain-cache",
                    "question": "Show top campaigns by CTR",
                    "sql": "SELECT ctr FROM daily_performance LIMIT 10",
                    "results": [{"ctr": 0.05}],
                    "chart_type": "bar",
                },
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["explanation"]["cache_hit"])
        mocked_generate.assert_not_called()


if __name__ == "__main__":
    unittest.main()
