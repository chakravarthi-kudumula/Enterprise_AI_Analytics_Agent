import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import app
from backend.services.connection_store import StoredConnection


class AnalyzeEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_analyze_returns_structured_analysis(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-analyze",
            database_type="postgresql",
            host="localhost",
            port=5432,
            database_name="ctr_sample",
            username="postgres",
            database_url="postgresql+psycopg://postgres:secret@localhost:5432/ctr_sample",
            schema_cache=[{"table_name": "daily_performance", "columns": []}],
        )

        with patch("backend.main.connection_store.get", return_value=stored_connection), patch(
            "backend.main.run_analytics_workflow",
            return_value={
                "analysis_type": "mom_change_diagnosis",
                "metric_name": "ctr",
                "summary": "CTR shows a drop of 21.15% last month versus the previous month.",
                "key_findings": ["Campaign A had the largest negative impact."],
                "calculated_metrics": {"current_value": 0.041, "previous_value": 0.052, "pct_change": -21.15},
                "drivers": [
                    {
                        "dimension": "campaign",
                        "value": "Campaign A",
                        "current_value": 0.032,
                        "previous_value": 0.048,
                        "pct_change": -33.33,
                        "contribution_pct": None,
                        "impact": -0.016,
                    }
                ],
                "primary_results": [{"dimension_value": "Campaign A", "impact": -0.016, "pct_change": -33.33}],
                "supporting_queries": [{"name": "overall_month_comparison", "sql": "SELECT 1", "row_count": 1, "returned_rows": 1}],
                "chart": {
                    "type": "bar",
                    "x_axis": "dimension_value",
                    "y_axis": "impact",
                    "series": ["impact"],
                    "series_column": "",
                    "value_columns": ["impact"],
                    "title": "CTR change drivers",
                    "subtitle": "",
                    "reason": "Driver comparison.",
                    "orientation": "vertical",
                    "point_limit_applied": False,
                    "sort_applied": "",
                    "format_hint": "number",
                    "warnings": [],
                    "render_config": {},
                },
                "warnings": [],
            },
        ):
            response = self.client.post(
                "/analyze",
                json={"connection_id": "conn-analyze", "question": "Why did CTR drop last month?"},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["analysis_type"], "mom_change_diagnosis")
        self.assertEqual(payload["metric_name"], "ctr")
        self.assertEqual(payload["chart"]["type"], "bar")
        self.assertTrue(payload["drivers"])


if __name__ == "__main__":
    unittest.main()
