import unittest
from unittest.mock import patch

from backend.services.agent_graph import AGENT_GRAPH_EVALUATION_FIXTURES, run_multi_agent_workflow
from backend.services.connection_store import StoredConnection
from backend.schemas import SQLExecutionResult


class AgentGraphTests(unittest.TestCase):
    def test_multi_agent_sql_path_uses_fallback_runner(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-agent-sql",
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
        with patch("backend.services.agent_graph.connection_store.get", return_value=stored_connection), patch(
            "backend.services.agent_graph.connection_store.set_workflow_run",
            return_value=True,
        ), patch(
            "backend.services.agent_graph.connection_store.append_workflow_history",
            return_value=True,
        ), patch(
            "backend.services.agent_graph.generate_local_model_response", return_value=(True, model_json)
        ), patch(
            "backend.services.agent_graph.execute_validated_sql",
            return_value=SQLExecutionResult(
                ok=True,
                results=[{"campaign_id": 1, "ctr": 0.12}],
                row_count=1,
                returned_rows=1,
                returned_columns=2,
                execution_ms=10,
                timed_out=False,
                row_limit_applied=False,
                column_limit_applied=False,
                warnings=[],
                error_type="",
                error_message="",
            ),
        ), patch(
            "backend.services.agent_graph.generate_result_explanation",
            return_value=(
                {
                    "business_summary": "Campaign 1 leads the CTR ranking.",
                    "key_findings": ["Campaign 1 delivered the top CTR."],
                    "possible_reasons": [],
                    "next_recommended_question": "",
                    "sample_size": 1,
                    "statistics": {"row_count": 1, "columns": ["campaign_id", "ctr"], "numeric_columns": {}},
                    "analysis_type": "ranking",
                    "confidence": "medium",
                    "cache_hit": False,
                },
                [],
            ),
        ):
            result = run_multi_agent_workflow("conn-agent-sql", "Show CTR by campaign_id")

        self.assertEqual(result["graph_runtime"], "fallback")
        self.assertEqual(result["intent"], "sql_query")
        self.assertTrue(result["trace"])
        self.assertIn("Campaign 1", result["final_answer"])
        self.assertTrue(result["state_persisted"])
        self.assertIn("Visualization Agent", result["path_taken"])
        self.assertIn("Insight Agent", result["path_taken"])

    def test_multi_agent_clarification_branch_triggers_for_ambiguous_question(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-agent-clarify",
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
                    "row_count": 10,
                    "sample_rows": [],
                    "scan_warnings": [],
                }
            ],
            workflow_runs=None,
            workflow_history=[],
        )
        with patch("backend.services.agent_graph.connection_store.get", return_value=stored_connection), patch(
            "backend.services.agent_graph.connection_store.get_workflow_history",
            return_value=[],
        ), patch(
            "backend.services.agent_graph.connection_store.set_workflow_run",
            return_value=True,
        ), patch(
            "backend.services.agent_graph.connection_store.append_workflow_history",
            return_value=True,
        ):
            result = run_multi_agent_workflow("conn-agent-clarify", "Show performance")

        self.assertTrue(result["needs_clarification"])
        self.assertIn("Which metric should I analyze", result["clarification_question"])
        self.assertIn("Clarification Agent", result["path_taken"])
        self.assertNotIn("SQL Agent", result["path_taken"])

    def test_multi_agent_repairs_invalid_sql_using_validator_feedback(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-agent-repair",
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
            workflow_runs=None,
            workflow_history=[],
        )
        bad_sql = (
            '{"sql":"SELECT daily_performance.campaign_name, SUM(clicks) * 1.0 / NULLIF(SUM(impressions), 0) AS ctr '
            'FROM daily_performance GROUP BY daily_performance.campaign_name ORDER BY ctr DESC LIMIT 10","assumptions":[]}'
        )
        repaired_sql = (
            '{"sql":"SELECT daily_performance.campaign_id, SUM(clicks) * 1.0 / NULLIF(SUM(impressions), 0) AS ctr '
            'FROM daily_performance GROUP BY daily_performance.campaign_id ORDER BY ctr DESC LIMIT 10","assumptions":[]}'
        )
        with patch("backend.services.agent_graph.connection_store.get", return_value=stored_connection), patch(
            "backend.services.agent_graph.connection_store.get_workflow_history",
            return_value=[],
        ), patch(
            "backend.services.agent_graph.connection_store.set_workflow_run",
            return_value=True,
        ), patch(
            "backend.services.agent_graph.connection_store.append_workflow_history",
            return_value=True,
        ), patch(
            "backend.services.agent_graph.generate_local_model_response",
            side_effect=[(True, bad_sql), (True, repaired_sql)],
        ), patch(
            "backend.services.agent_graph.execute_validated_sql",
            return_value=SQLExecutionResult(
                ok=True,
                results=[{"campaign_id": 2, "ctr": 0.16}],
                row_count=1,
                returned_rows=1,
                returned_columns=2,
                execution_ms=11,
                timed_out=False,
                row_limit_applied=False,
                column_limit_applied=False,
                warnings=[],
                error_type="",
                error_message="",
            ),
        ), patch(
            "backend.services.agent_graph.generate_result_explanation",
            return_value=(
                {
                    "business_summary": "Campaign 2 leads the CTR ranking.",
                    "key_findings": ["Campaign 2 delivered the top CTR."],
                    "possible_reasons": [],
                    "next_recommended_question": "",
                    "analysis_type": "ranking",
                    "confidence": "medium",
                },
                [],
            ),
        ):
            result = run_multi_agent_workflow("conn-agent-repair", "Show CTR by campaign")

        self.assertFalse(result["needs_clarification"])
        self.assertEqual(result["retry_counts"].get("SQL Repair Agent"), 1)
        self.assertIn("SQL Repair Agent", result["path_taken"])
        self.assertIn("campaign_id", result["sql"])

    def test_multi_agent_uses_previous_workflow_question_for_follow_up(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-agent-followup",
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
                        {"name": "device", "type": "TEXT", "nullable": True},
                        {"name": "clicks", "type": "INTEGER", "nullable": False},
                    ],
                    "primary_keys": [],
                    "foreign_keys": [],
                    "indexes": [],
                    "row_count": 10,
                    "sample_rows": [],
                    "scan_warnings": [],
                }
            ],
            workflow_runs=None,
            workflow_history=[],
        )
        model_json = '{"sql":"SELECT device, SUM(clicks) AS clicks FROM daily_performance GROUP BY device LIMIT 10","assumptions":[]}'
        with patch("backend.services.agent_graph.connection_store.get", return_value=stored_connection), patch(
            "backend.services.agent_graph.connection_store.get_workflow_history",
            return_value=[
                {
                    "run_id": "prev-run",
                    "question": "Show clicks by device in the last 30 days",
                    "intent": "sql_query",
                    "final_answer": "Done.",
                }
            ],
        ), patch(
            "backend.services.agent_graph.connection_store.set_workflow_run",
            return_value=True,
        ), patch(
            "backend.services.agent_graph.connection_store.append_workflow_history",
            return_value=True,
        ), patch(
            "backend.services.agent_graph.generate_local_model_response",
            return_value=(True, model_json),
        ), patch(
            "backend.services.agent_graph.execute_validated_sql",
            return_value=SQLExecutionResult(
                ok=True,
                results=[{"device": "mobile", "clicks": 120}],
                row_count=1,
                returned_rows=1,
                returned_columns=2,
                execution_ms=9,
                timed_out=False,
                row_limit_applied=False,
                column_limit_applied=False,
                warnings=[],
                error_type="",
                error_message="",
            ),
        ), patch(
            "backend.services.agent_graph.generate_result_explanation",
            return_value=(
                {
                    "business_summary": "Mobile generated the highest clicks.",
                    "key_findings": ["Mobile led the click total."],
                    "possible_reasons": [],
                    "next_recommended_question": "",
                    "analysis_type": "ranking",
                    "confidence": "medium",
                },
                [],
            ),
        ):
            result = run_multi_agent_workflow("conn-agent-followup", "now show only mobile")

        self.assertIn("Used the previous workflow question as follow-up context.", result["warnings"])
        self.assertIn("Schema Agent", result["path_taken"])

    def test_agent_graph_evaluation_fixtures_cover_core_paths(self) -> None:
        fixture_names = {fixture["name"] for fixture in AGENT_GRAPH_EVALUATION_FIXTURES}
        self.assertIn("clarification_missing_metric", fixture_names)
        self.assertIn("repair_blocked_column", fixture_names)
        self.assertIn("root_cause_period_diagnosis", fixture_names)


if __name__ == "__main__":
    unittest.main()
