import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import app
from backend.services.connection_store import StoredConnection


class MultiAgentEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_multi_agent_returns_traceable_response(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-multi-agent",
            database_type="postgresql",
            host="localhost",
            port=5432,
            database_name="ctr_sample",
            username="postgres",
            database_url="postgresql+psycopg://postgres:secret@localhost:5432/ctr_sample",
            schema_cache=[{"table_name": "daily_performance", "columns": []}],
        )

        with patch("backend.main.connection_store.get", return_value=stored_connection), patch(
            "backend.main.run_multi_agent_workflow",
            return_value={
                "run_id": "run-multi-agent",
                "graph_runtime": "fallback",
                "graph_version": "v2.1",
                "intent": "root_cause",
                "final_answer": "CTR declined and the largest negative contributor was Campaign X.",
                "chart": {
                    "type": "bar",
                    "x_axis": "dimension_value",
                    "y_axis": "impact",
                    "series": ["impact"],
                    "series_column": "",
                    "value_columns": ["impact"],
                    "title": "Multi-Agent Result",
                    "subtitle": "",
                    "reason": "Driver comparison.",
                    "orientation": "vertical",
                    "point_limit_applied": False,
                    "sort_applied": "",
                    "format_hint": "number",
                    "warnings": [],
                    "render_config": {},
                },
                "sql": "",
                "results": [{"dimension_value": "Campaign X", "impact": -0.018}],
                "analysis_summary": "Root-cause diagnosis completed.",
                "needs_clarification": False,
                "clarification_question": "",
                "report_sections": {
                    "summary": "CTR declined and the largest negative contributor was Campaign X.",
                    "key_findings": ["Campaign X contributed the most negative impact."],
                    "recommended_next_step": "Review Campaign X by device.",
                },
                "path_taken": ["Intent Agent", "Schema Agent", "Analytics Agent", "Visualization Agent", "Insight Agent", "Report Agent"],
                "retry_counts": {},
                "total_latency_ms": 24,
                "state_persisted": True,
                "trace": [
                    {"node": "Intent Agent", "status": "completed", "detail": "Classified request as root_cause.", "latency_ms": 1},
                    {"node": "Analytics Agent", "status": "completed", "detail": "Ran root-cause diagnosis workflow.", "latency_ms": 12},
                ],
                "warnings": [],
            },
        ):
            response = self.client.post(
                "/multi-agent",
                json={"connection_id": "conn-multi-agent", "question": "Why did CTR decline in May?"},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["intent"], "root_cause")
        self.assertEqual(payload["graph_runtime"], "fallback")
        self.assertTrue(payload["trace"])
        self.assertEqual(payload["chart"]["type"], "bar")
        self.assertEqual(payload["run_id"], "run-multi-agent")
        self.assertTrue(payload["state_persisted"])


if __name__ == "__main__":
    unittest.main()
