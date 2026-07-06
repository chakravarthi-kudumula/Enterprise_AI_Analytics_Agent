import json
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import app
from backend.services.ask import (
    FEW_SHOT_EXAMPLES,
    PROMPT_CHAR_BUDGET,
    PROMPT_EVALUATION_FIXTURES,
    PROMPT_VERSION,
    build_prompt_payload,
    build_question_prompt,
)
from backend.services.connection_store import StoredConnection


class PromptDesignTests(unittest.TestCase):
    def setUp(self) -> None:
        self.schema_tables = [
            {
                "table_name": "daily_performance",
                "columns": [
                    {"name": "clicks", "type": "INTEGER", "nullable": False},
                    {"name": "impressions", "type": "INTEGER", "nullable": False},
                    {"name": "performance_date", "type": "DATE", "nullable": False},
                ],
                "primary_keys": ["performance_id"],
                "foreign_keys": [],
            },
            {
                "table_name": "campaigns",
                "columns": [
                    {"name": "campaign_id", "type": "INTEGER", "nullable": False},
                    {"name": "campaign_name", "type": "TEXT", "nullable": False},
                    {"name": "channel", "type": "TEXT", "nullable": False},
                ],
                "primary_keys": ["campaign_id"],
                "foreign_keys": [],
            },
        ]
        self.semantic_catalog = {
            "metrics": {
                "ctr": {
                    "definition": "Click-through rate",
                    "formula": "SUM(clicks) / NULLIF(SUM(impressions), 0)",
                    "tables": ["daily_performance"],
                }
            },
            "synonyms": {"click rate": "ctr"},
            "tables": {
                "daily_performance": {"purpose": "Performance facts", "primary_grain": "daily", "joins": []},
                "campaigns": {"purpose": "Campaign dimension", "primary_grain": "campaign", "joins": []},
            },
            "columns": {"daily_performance.clicks": {"meaning": "Ad clicks"}},
        }

    def test_prompt_contains_rules_schema_catalog_and_examples(self) -> None:
        prompt_text = build_question_prompt(
            question="Show CTR trend by day",
            schema_tables=self.schema_tables,
            semantic_catalog=self.semantic_catalog,
        )
        prompt_payload = json.loads(prompt_text)

        self.assertEqual(prompt_payload["role"], "You are an enterprise analytics SQL agent.")
        self.assertEqual(prompt_payload["prompt_version"], PROMPT_VERSION)
        self.assertTrue(any("Generate only one SELECT query." == rule for rule in prompt_payload["rules"]))
        self.assertIn("daily_performance", prompt_payload["allowed_tables"])
        self.assertIn("daily_performance.clicks", prompt_payload["allowed_columns"])
        self.assertIn("ctr", prompt_payload["business_definitions"]["metrics"])
        self.assertGreaterEqual(len(prompt_payload["few_shot_examples"]), 1)

    def test_prompt_selects_relevant_few_shot_examples(self) -> None:
        prompt_payload = build_prompt_payload(
            question="Show top 10 campaigns by CTR in the last 90 days",
            schema_tables=self.schema_tables,
            semantic_catalog=self.semantic_catalog,
        )
        selected_names = [example["name"] for example in prompt_payload["few_shot_examples"]]
        self.assertIn("top_ctr_last_90_days", selected_names)

    def test_prompt_respects_character_budget(self) -> None:
        oversized_schema = [
            {
                "table_name": f"table_{index}",
                "columns": [
                    {"name": f"column_{column_index}", "type": "TEXT", "nullable": True}
                    for column_index in range(40)
                ],
                "primary_keys": [],
                "foreign_keys": [],
            }
            for index in range(30)
        ]
        prompt_text = build_question_prompt(
            question="Show CTR trend by day",
            schema_tables=oversized_schema,
            semantic_catalog=self.semantic_catalog,
        )
        self.assertLessEqual(len(prompt_text), PROMPT_CHAR_BUDGET * 2)

    def test_prompt_evaluation_fixtures_have_expected_patterns(self) -> None:
        fixture_names = {fixture["name"] for fixture in PROMPT_EVALUATION_FIXTURES}
        self.assertIn("ctr_top_campaigns", fixture_names)
        self.assertIn("ctr_trend", fixture_names)
        for fixture in PROMPT_EVALUATION_FIXTURES:
            self.assertTrue(fixture["expected_sql_patterns"])

    def test_few_shot_examples_are_defined(self) -> None:
        self.assertGreaterEqual(len(FEW_SHOT_EXAMPLES), 3)


class PromptDebugEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_prompt_debug_returns_prompt_metadata(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-debug",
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

        with patch("backend.main.connection_store.get", return_value=stored_connection):
            response = self.client.post(
                "/prompt-debug",
                json={"connection_id": "conn-debug", "question": "Show clicks"},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["prompt_version"], PROMPT_VERSION)
        self.assertIn("prompt_version", payload["prompt"])
        self.assertIsInstance(payload["selected_examples"], list)


class ClarificationFlowTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_ask_returns_clarification_error_when_model_requests_it(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-clarify",
            database_type="postgresql",
            host="localhost",
            port=5432,
            database_name="ctr_sample",
            username="postgres",
            database_url="postgresql+psycopg://postgres:secret@localhost:5432/ctr_sample",
            schema_cache=[
                {
                    "table_name": "daily_performance",
                    "columns": [{"name": "performance_date", "type": "DATE", "nullable": False}],
                    "primary_keys": [],
                    "foreign_keys": [],
                    "indexes": [],
                    "row_count": 1,
                    "sample_rows": [],
                    "scan_warnings": [],
                }
            ],
        )
        model_json = json.dumps(
            {
                "needs_clarification": True,
                "clarification_question": "Which metric should I use for performance?",
                "sql": "",
                "summary": "",
                "explanation": "",
                "assumptions": [],
            }
        )

        with patch("backend.main.connection_store.get", return_value=stored_connection), patch(
            "backend.main.generate_local_model_response", return_value=(True, model_json)
        ):
            response = self.client.post(
                "/ask",
                json={"connection_id": "conn-clarify", "question": "Show performance"},
            )

        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["detail"], "Which metric should I use for performance?")


if __name__ == "__main__":
    unittest.main()
