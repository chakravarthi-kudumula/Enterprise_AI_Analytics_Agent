import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import app
from backend.services.connection_store import StoredConnection


class RootCauseEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_root_cause_returns_structured_diagnosis(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-root-cause",
            database_type="postgresql",
            host="localhost",
            port=5432,
            database_name="ctr_sample",
            username="postgres",
            database_url="postgresql+psycopg://postgres:secret@localhost:5432/ctr_sample",
            schema_cache=[{"table_name": "daily_performance", "columns": []}],
        )

        with patch("backend.main.connection_store.get", return_value=stored_connection), patch(
            "backend.main.run_root_cause_workflow",
            return_value={
                "analysis_type": "root_cause_diagnosis",
                "metric_name": "ctr",
                "period_grain": "month",
                "requested_period_label": "May 2026",
                "current_period": "2026-05",
                "previous_period": "2026-04",
                "summary": "CTR declined in 2026-05, mainly driven by Campaign X and Search.",
                "narrative": "CTR declined in 2026-05, mainly driven by Campaign X and Search. Confidence in this diagnosis is medium.",
                "key_findings": ["Campaign X had the largest negative impact."],
                "calculated_metrics": {"current_value": 0.041, "previous_value": 0.052, "pct_change": -21.15},
                "drivers": [
                    {
                        "dimension": "campaign",
                        "value": "Campaign X",
                        "current_value": 0.021,
                        "previous_value": 0.039,
                        "pct_change": -46.15,
                        "contribution_pct": 52.0,
                        "impact": -0.018,
                        "weighted_contribution_pct": -34.62,
                    }
                ],
                "positive_drivers": [
                    {
                        "dimension": "channel",
                        "value": "Search",
                        "current_value": 0.044,
                        "previous_value": 0.041,
                        "pct_change": 7.32,
                        "contribution_pct": 28.0,
                        "impact": 0.003,
                        "weighted_contribution_pct": 5.77,
                    }
                ],
                "drilldowns": [
                    {
                        "parent_dimension": "campaign",
                        "parent_value": "Campaign X",
                        "child_dimension": "Search",
                        "current_value": 0.021,
                        "previous_value": 0.031,
                        "pct_change": -32.26,
                        "impact": -0.01,
                    }
                ],
                "supporting_queries": [{"name": "root_cause_period_comparison", "sql": "SELECT 1", "row_count": 1, "returned_rows": 1}],
                "primary_results": [{"dimension_value": "Campaign X", "impact": -0.018, "contribution_pct": 52.0}],
                "chart": {
                    "type": "bar",
                    "x_axis": "dimension_value",
                    "y_axis": "impact",
                    "series": ["impact"],
                    "series_column": "",
                    "value_columns": ["impact"],
                    "title": "CTR root-cause drivers",
                    "subtitle": "",
                    "reason": "Driver comparison.",
                    "orientation": "vertical",
                    "point_limit_applied": False,
                    "sort_applied": "",
                    "format_hint": "number",
                    "warnings": [],
                    "render_config": {},
                },
                "confidence": "medium",
                "cache_hit": False,
                "warnings": [],
            },
        ):
            response = self.client.post(
                "/root-cause",
                json={
                    "connection_id": "conn-root-cause",
                    "question": "Why did CTR decline in May?",
                    "period_grain": "month",
                    "period_label": "May 2026",
                    "period_year": 2026,
                },
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["analysis_type"], "root_cause_diagnosis")
        self.assertEqual(payload["period_grain"], "month")
        self.assertEqual(payload["requested_period_label"], "May 2026")
        self.assertEqual(payload["current_period"], "2026-05")
        self.assertEqual(payload["previous_period"], "2026-04")
        self.assertEqual(payload["confidence"], "medium")
        self.assertEqual(payload["chart"]["type"], "bar")
        self.assertTrue(payload["drivers"])
        self.assertTrue(payload["positive_drivers"])
        self.assertTrue(payload["drilldowns"])


if __name__ == "__main__":
    unittest.main()
