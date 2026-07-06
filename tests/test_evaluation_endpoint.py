import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import app
from backend.services.connection_store import StoredConnection


class EvaluationEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_evaluation_cases_endpoint_returns_case_list(self) -> None:
        with patch(
            "backend.main.load_evaluation_cases",
            return_value=[
                {
                    "id": "ask_001",
                    "workflow_type": "ask",
                    "question": "Show top campaigns by CTR",
                    "tags": ["ranking"],
                    "expected_chart_type": "bar",
                }
            ],
        ):
            response = self.client.get("/evaluation-cases")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["cases"][0]["id"], "ask_001")
        self.assertIn("ranking", payload["cases"][0]["tags"])

    def test_run_evaluation_endpoint_returns_summary(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-eval",
            database_type="postgresql",
            host="localhost",
            port=5432,
            database_name="ctr_sample",
            username="postgres",
            database_url="postgresql+psycopg://postgres:secret@localhost:5432/ctr_sample",
            schema_cache=[{"table_name": "daily_performance", "columns": []}],
        )
        with patch("backend.main.connection_store.get", return_value=stored_connection), patch(
            "backend.main.load_evaluation_cases",
            return_value=[{"id": "ask_001", "workflow_type": "ask", "question": "Show CTR", "tags": ["ask"]}],
        ), patch(
            "backend.main.run_evaluation_cases",
            return_value={
                "run_id": "eval_test_1",
                "summary": {
                    "total_cases": 1,
                    "sql_validity_rate": 1.0,
                    "execution_success_rate": 1.0,
                    "answer_accuracy": 1.0,
                    "chart_correctness": 1.0,
                    "average_latency_ms": 12.0,
                    "latency_p50_ms": 12.0,
                    "latency_p95_ms": 12.0,
                    "unsafe_query_block_rate": 0.0,
                    "clarification_correctness_rate": 0.0,
                    "benchmark_pass_rate": 1.0,
                    "by_workflow": {"ask": {"count": 1, "pass_rate": 1.0}},
                },
                "report_paths": {"json_path": "backend/data/evaluation_reports/eval_test_1.json", "markdown_path": "backend/data/evaluation_reports/eval_test_1.md"},
                "results": [
                    {
                        "id": "ask_001",
                        "workflow_type": "ask",
                        "question": "Show CTR",
                        "tags": ["ask"],
                        "passed": True,
                        "status_code": 200,
                        "latency_ms": 12,
                        "sql_valid": True,
                        "execution_success": True,
                        "chart_correct": True,
                        "chart_axes_correct": True,
                        "summary_correct": True,
                        "sql_patterns_correct": True,
                        "metric_terms_correct": True,
                        "intent_correct": True,
                        "result_shape_correct": True,
                        "clarification_correct": None,
                        "unsafe_block_correct": None,
                        "accuracy_score": 1.0,
                        "chart_type": "bar",
                        "intent": "",
                        "sql": "SELECT 1",
                        "summary": "CTR summary",
                        "error_detail": "",
                        "from_feedback_fixture": False,
                    }
                ],
            },
        ):
            response = self.client.post(
                "/run-evaluation",
                json={"connection_id": "conn-eval", "include_feedback_fixtures": False, "workflow_type": "ask"},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["run_id"], "eval_test_1")
        self.assertEqual(payload["summary"]["total_cases"], 1)
        self.assertEqual(payload["results"][0]["id"], "ask_001")
        self.assertIn("json_path", payload["report_paths"])

    def test_evaluation_reports_endpoint_returns_saved_reports(self) -> None:
        with patch(
            "backend.main.list_evaluation_reports",
            return_value=[
                {
                    "run_id": "eval_1",
                    "generated_at": "2026-07-05T00:00:00+00:00",
                    "total_cases": 10,
                    "benchmark_pass_rate": 0.8,
                    "json_path": "backend/data/evaluation_reports/eval_1.json",
                    "markdown_path": "backend/data/evaluation_reports/eval_1.md",
                }
            ],
        ):
            response = self.client.get("/evaluation-reports")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["reports"][0]["run_id"], "eval_1")

    def test_evaluation_compare_endpoint_returns_metric_deltas(self) -> None:
        with patch(
            "backend.main.list_evaluation_reports",
            return_value=[
                {"run_id": "candidate"},
                {"run_id": "baseline"},
            ],
        ), patch(
            "backend.main.load_evaluation_report",
            side_effect=[
                {"run_id": "baseline", "summary": {}, "results": []},
                {"run_id": "candidate", "summary": {}, "results": []},
            ],
        ), patch(
            "backend.main.compare_evaluation_reports",
            return_value={
                "baseline_run_id": "baseline",
                "candidate_run_id": "candidate",
                "metric_deltas": {"benchmark_pass_rate": 0.1},
                "regressions": [],
                "improvements": ["ask_001"],
            },
        ):
            response = self.client.get("/evaluation-compare")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["baseline_run_id"], "baseline")
        self.assertIn("benchmark_pass_rate", payload["metric_deltas"])


if __name__ == "__main__":
    unittest.main()
