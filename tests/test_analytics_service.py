import unittest
from datetime import date

from backend.services.analytics import build_analysis_plan, parse_root_cause_period, run_root_cause_workflow, summarize_analysis


class AnalyticsServiceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.schema_tables = [
            {
                "table_name": "campaigns",
                "columns": [
                    {"name": "campaign_id"},
                    {"name": "campaign_name"},
                    {"name": "channel"},
                ],
            },
            {
                "table_name": "daily_performance",
                "columns": [
                    {"name": "campaign_id"},
                    {"name": "performance_date"},
                    {"name": "impressions"},
                    {"name": "clicks"},
                ],
            },
        ]
        self.semantic_catalog = {
            "tables": {
                "campaigns": {
                    "joins": [{"to_table": "daily_performance", "on": "campaigns.campaign_id = daily_performance.campaign_id"}]
                },
                "daily_performance": {
                    "joins": [{"to_table": "campaigns", "on": "daily_performance.campaign_id = campaigns.campaign_id"}]
                },
            },
            "metrics": {
                "ctr": {
                    "definition": "Click-through rate",
                    "formula": "SUM(clicks) / NULLIF(SUM(impressions), 0)",
                    "tables": ["daily_performance"],
                }
            },
            "synonyms": {"click rate": "ctr", "click-through rate": "ctr"},
        }

    def test_build_analysis_plan_for_mom_question(self) -> None:
        plan = build_analysis_plan(
            "Why did CTR drop last month?",
            self.schema_tables,
            self.semantic_catalog,
        )
        self.assertEqual(plan["analysis_type"], "mom_change_diagnosis")
        self.assertEqual(plan["metric_name"], "ctr")
        self.assertTrue(any(query["name"] == "overall_month_comparison" for query in plan["queries"]))

    def test_summarize_analysis_for_ranking(self) -> None:
        plan = {
            "analysis_type": "ranking",
            "metric_name": "ctr",
            "warnings": [],
        }
        result = summarize_analysis(
            plan,
            {
                "dimension_metric_breakdown": [
                    {"dimension_value": "Campaign A", "metric_value": 0.058},
                    {"dimension_value": "Campaign B", "metric_value": 0.044},
                ]
            },
        )
        self.assertIn("Campaign A", result["summary"])
        self.assertEqual(result["chart"]["type"], "bar")
        self.assertTrue(result["drivers"])

    def test_parse_root_cause_period_for_named_month(self) -> None:
        current_period, previous_period, grain = parse_root_cause_period(
            "Why did CTR decline in May?",
            today=date(2026, 7, 5),
        )
        self.assertEqual(current_period, date(2026, 5, 1))
        self.assertEqual(previous_period, date(2026, 4, 1))
        self.assertEqual(grain, "month")

    def test_parse_root_cause_period_for_quarter(self) -> None:
        current_period, previous_period, grain = parse_root_cause_period(
            "Why did CTR decline in Q2 2026?",
            today=date(2026, 7, 5),
        )
        self.assertEqual(current_period, date(2026, 4, 1))
        self.assertEqual(previous_period, date(2026, 1, 1))
        self.assertEqual(grain, "quarter")

    def test_root_cause_workflow_summarizes_negative_drivers(self) -> None:
        from unittest.mock import patch

        with patch(
            "backend.services.analytics._execute_analysis_query",
            side_effect=[
                (
                    "sql-total",
                    [{"current_value": 0.041, "previous_value": 0.052}],
                    {"name": "root_cause_period_comparison", "sql": "sql-total", "row_count": 1, "returned_rows": 1},
                ),
                (
                    "sql-campaign",
                    [{"dimension_value": "Campaign X", "current_value": 0.021, "previous_value": 0.039}],
                    {"name": "root_cause_campaign", "sql": "sql-campaign", "row_count": 1, "returned_rows": 1},
                ),
                (
                    "sql-channel",
                    [{"dimension_value": "Search", "current_value": 0.033, "previous_value": 0.041}],
                    {"name": "root_cause_channel", "sql": "sql-channel", "row_count": 1, "returned_rows": 1},
                ),
                (
                    "sql-campaign-id",
                    [{"dimension_value": "42", "current_value": 0.019, "previous_value": 0.025}],
                    {"name": "root_cause_campaign_id", "sql": "sql-campaign-id", "row_count": 1, "returned_rows": 1},
                ),
                (
                    "sql-drill-channel",
                    [{"child_dimension_value": "Search", "current_value": 0.021, "previous_value": 0.031}],
                    {"name": "root_cause_drilldown_campaign_channel", "sql": "sql-drill-channel", "row_count": 1, "returned_rows": 1},
                ),
                (
                    "sql-drill-campaign-id",
                    [{"child_dimension_value": "42", "current_value": 0.019, "previous_value": 0.025}],
                    {"name": "root_cause_drilldown_campaign_campaign_id", "sql": "sql-drill-campaign-id", "row_count": 1, "returned_rows": 1},
                ),
            ],
        ):
            result = run_root_cause_workflow(
                connection_id="conn-root",
                database_url="postgresql://example",
                schema_tables=self.schema_tables,
                semantic_catalog=self.semantic_catalog,
                question="Why did CTR decline in May?",
            )

        self.assertEqual(result["analysis_type"], "root_cause_diagnosis")
        self.assertEqual(result["period_grain"], "month")
        self.assertEqual(result["current_period"], "2026-05")
        self.assertEqual(result["previous_period"], "2026-04")
        self.assertTrue(result["drivers"])
        self.assertTrue(result["drilldowns"])
        self.assertIn(result["confidence"], {"medium", "high"})
        self.assertIn("Campaign X", result["summary"])


if __name__ == "__main__":
    unittest.main()
