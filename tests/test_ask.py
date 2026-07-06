import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import app
from backend.services.connection_store import StoredConnection
from backend.schemas import SQLExecutionResult


class AskEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_ask_returns_sql_results_and_summary(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-ask",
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
                        {"name": "clicks", "type": "INTEGER", "nullable": False},
                        {"name": "impressions", "type": "INTEGER", "nullable": False},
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
        model_json = (
            '{"sql":"SELECT campaign_id, SUM(clicks) * 1.0 / NULLIF(SUM(impressions), 0) AS ctr '
            'FROM daily_performance GROUP BY campaign_id ORDER BY ctr DESC LIMIT 10",'
            '"chart_type":"bar","summary":"Top campaigns by CTR.","explanation":"CTR is clicks divided by impressions."}'
        )
        rows = [{"campaign_id": 1, "ctr": 0.12}, {"campaign_id": 2, "ctr": 0.09}]

        with patch("backend.main.connection_store.get", return_value=stored_connection), patch(
            "backend.main.generate_local_model_response", return_value=(True, model_json)
        ), patch(
            "backend.main.execute_validated_sql",
            return_value=SQLExecutionResult(
                ok=True,
                results=rows,
                row_count=2,
                returned_rows=2,
                returned_columns=2,
                execution_ms=12,
                timed_out=False,
                row_limit_applied=False,
                column_limit_applied=False,
                warnings=[],
                error_type="",
                error_message="",
            ),
        ), patch(
            "backend.main.generate_result_explanation",
            return_value=(
                {
                    "business_summary": "Campaign 1 leads the CTR ranking.",
                    "key_findings": ["Campaign 1 delivered the top CTR at 12%."],
                    "possible_reasons": ["This may suggest stronger creative or audience fit."],
                    "next_recommended_question": "Which channel drove Campaign 1 CTR?",
                    "sample_size": 2,
                    "statistics": {"row_count": 2, "columns": ["campaign_id", "ctr"], "numeric_columns": {}},
                },
                [],
            ),
        ):
            response = self.client.post(
                "/ask",
                json={
                    "connection_id": "conn-ask",
                    "question": "Show top 10 campaigns by CTR in the last 90 days",
                },
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["run_id"])
        self.assertEqual(payload["chart_type"], "bar")
        self.assertEqual(payload["chart"]["type"], "bar")
        self.assertEqual(payload["chart"]["x_axis"], "campaign_id")
        self.assertEqual(payload["chart"]["y_axis"], "ctr")
        self.assertEqual(payload["results"][0]["campaign_id"], 1)
        self.assertEqual(payload["summary"], "Campaign 1 leads the CTR ranking.")
        self.assertIn("Campaign 1 delivered the top CTR at 12%.", payload["key_findings"])
        self.assertEqual(payload["next_recommended_question"], "Which channel drove Campaign 1 CTR?")
        self.assertFalse(payload["row_limit_applied"])
        self.assertIn("ctr", payload["matched_metrics"])
        self.assertTrue(payload["validation_report"]["safe"])
        self.assertEqual(payload["execution_report"]["execution_ms"], 12)

    def test_ask_rejects_unsafe_sql(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-unsafe",
            database_type="postgresql",
            host="localhost",
            port=5432,
            database_name="ctr_sample",
            username="postgres",
            database_url="postgresql+psycopg://postgres:secret@localhost:5432/ctr_sample",
            schema_cache=[{"table_name": "daily_performance", "columns": []}],
        )
        model_json = (
            '{"sql":"DELETE FROM daily_performance","chart_type":"table","summary":"bad","explanation":"bad"}'
        )

        with patch("backend.main.connection_store.get", return_value=stored_connection), patch(
            "backend.main.generate_local_model_response", return_value=(True, model_json)
        ):
            response = self.client.post(
                "/ask",
                json={"connection_id": "conn-unsafe", "question": "Delete bad rows"},
            )

        self.assertEqual(response.status_code, 400)
        self.assertIn("Blocked: unsafe SQL operation (DELETE)", response.json()["detail"])

    def test_ask_uses_sql_fallback_when_model_json_is_invalid(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-fallback",
            database_type="postgresql",
            host="localhost",
            port=5432,
            database_name="ctr_sample",
            username="postgres",
            database_url="postgresql+psycopg://postgres:secret@localhost:5432/ctr_sample",
            schema_cache=[
                {
                    "table_name": "daily_performance",
                    "columns": [{"name": "clicks", "type": "INTEGER", "nullable": False}],
                    "primary_keys": [],
                    "foreign_keys": [],
                    "indexes": [],
                    "row_count": 1,
                    "sample_rows": [],
                    "scan_warnings": [],
                }
            ],
        )
        model_text = "SELECT clicks FROM daily_performance"

        with patch("backend.main.connection_store.get", return_value=stored_connection), patch(
            "backend.main.generate_local_model_response", return_value=(True, model_text)
        ), patch(
            "backend.main.execute_validated_sql",
            return_value=SQLExecutionResult(
                ok=True,
                results=[{"clicks": 100}],
                row_count=1,
                returned_rows=1,
                returned_columns=1,
                execution_ms=7,
                timed_out=False,
                row_limit_applied=True,
                column_limit_applied=False,
                warnings=[],
                error_type="",
                error_message="",
            ),
        ), patch(
            "backend.main.generate_result_explanation",
            return_value=(
                {
                    "business_summary": "The query returned 1 row across 1 column.",
                    "key_findings": [],
                    "possible_reasons": [],
                    "next_recommended_question": "",
                    "sample_size": 1,
                    "statistics": {"row_count": 1, "columns": ["clicks"], "numeric_columns": {}},
                },
                [],
            ),
        ):
            response = self.client.post(
                "/ask",
                json={"connection_id": "conn-fallback", "question": "Show clicks"},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["results"][0]["clicks"], 100)
        self.assertTrue(any("valid JSON" in warning for warning in payload["warnings"]))

    def test_ask_applies_row_limit_when_missing(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-limit",
            database_type="postgresql",
            host="localhost",
            port=5432,
            database_name="ctr_sample",
            username="postgres",
            database_url="postgresql+psycopg://postgres:secret@localhost:5432/ctr_sample",
            schema_cache=[
                {
                    "table_name": "daily_performance",
                    "columns": [{"name": "clicks", "type": "INTEGER", "nullable": False}],
                    "primary_keys": [],
                    "foreign_keys": [],
                    "indexes": [],
                    "row_count": 1,
                    "sample_rows": [],
                    "scan_warnings": [],
                }
            ],
        )
        model_json = (
            '{"sql":"SELECT clicks FROM daily_performance","chart_type":"table","summary":"Clicks.","explanation":"Raw clicks."}'
        )

        with patch("backend.main.connection_store.get", return_value=stored_connection), patch(
            "backend.main.generate_local_model_response", return_value=(True, model_json)
        ), patch(
            "backend.main.execute_validated_sql",
            return_value=SQLExecutionResult(
                ok=True,
                results=[{"clicks": 100}],
                row_count=1,
                returned_rows=1,
                returned_columns=1,
                execution_ms=8,
                timed_out=False,
                row_limit_applied=True,
                column_limit_applied=False,
                warnings=[],
                error_type="",
                error_message="",
            ),
        ), patch(
            "backend.main.generate_result_explanation",
            return_value=(
                {
                    "business_summary": "The query returned 1 row across 1 column.",
                    "key_findings": [],
                    "possible_reasons": [],
                    "next_recommended_question": "",
                    "sample_size": 1,
                    "statistics": {"row_count": 1, "columns": ["clicks"], "numeric_columns": {}},
                },
                [],
            ),
        ):
            response = self.client.post(
                "/ask",
                json={"connection_id": "conn-limit", "question": "Show clicks"},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["row_limit_applied"])
        self.assertIn("LIMIT 1000", payload["sql"])
        self.assertEqual(payload["execution_report"]["page_size"], 100)


if __name__ == "__main__":
    unittest.main()
