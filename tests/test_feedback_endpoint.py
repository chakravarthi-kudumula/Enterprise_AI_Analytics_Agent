import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import app
from backend.services.feedback_store import FeedbackEntry


class FeedbackEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_feedback_endpoint_stores_feedback_entry(self) -> None:
        fake_entry = type(
            "FeedbackEntry",
            (),
            {
                "feedback_id": "fb-1",
                "run_id": "run-ask-1",
                "workflow_type": "ask",
                "feedback_label": "helpful",
            },
        )()

        with patch("backend.main.feedback_store.save_feedback", return_value=fake_entry) as save_feedback:
            response = self.client.post(
                "/feedback",
                json={
                    "connection_id": "conn-1",
                    "run_id": "run-ask-1",
                    "workflow_type": "ask",
                    "feedback_label": "helpful",
                    "question": "Show top campaigns by CTR",
                    "generated_sql": "SELECT campaign_id FROM daily_performance LIMIT 10",
                    "final_answer": "Campaign 1 leads.",
                    "user_note": "This was accurate.",
                    "corrected_sql": "",
                    "error_message": "",
                    "prompt_version": "v2.0",
                    "graph_version": "",
                    "metadata": {"analysis_type": "ranking"},
                },
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["feedback_id"], "fb-1")
        self.assertEqual(payload["workflow_type"], "ask")
        self.assertEqual(payload["feedback_label"], "helpful")
        save_feedback.assert_called_once()

    def test_feedback_summary_endpoint_returns_aggregates(self) -> None:
        with patch(
            "backend.main.feedback_store.summarize_feedback",
            return_value={
                "total_feedback": 8,
                "latest_feedback_entries": 5,
                "helpful_rate": 0.75,
                "incorrect_rate": 0.25,
                "by_workflow": {"ask": 3, "multi_agent": 2},
                "by_label": [{"label": "helpful", "count": 3}, {"label": "incorrect", "count": 1}],
                "correction_count": 2,
            },
        ):
            response = self.client.post("/feedback-summary", json={"workflow_type": "ask"})

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["total_feedback"], 8)
        self.assertEqual(payload["correction_count"], 2)

    def test_feedback_records_endpoint_returns_filtered_records(self) -> None:
        fake_record = FeedbackEntry(
            feedback_id="fb-2",
            created_at="2026-07-05T12:00:00+00:00",
            connection_id="conn-1",
            run_id="run-2",
            workflow_type="analysis",
            feedback_label="wrong_sql",
            question="Why did CTR drop last month?",
            generated_sql="SELECT 1",
            final_answer="Summary",
            user_note="Join was wrong.",
            corrected_sql="SELECT 2",
            error_message="",
            prompt_version="v2.0",
            graph_version="",
            metadata={"metric_name": "ctr"},
        )
        with patch("backend.main.feedback_store.list_feedback", return_value=[fake_record]):
            response = self.client.get("/feedback-records", params={"workflow_type": "analysis", "feedback_label": "wrong_sql"})

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(len(payload["records"]), 1)
        self.assertEqual(payload["records"][0]["feedback_label"], "wrong_sql")

    def test_feedback_export_endpoint_returns_csv(self) -> None:
        with patch("backend.main.feedback_store.export_feedback", return_value="feedback_id,workflow_type\nfb-1,ask\n"):
            response = self.client.get("/feedback-export", params={"export_format": "csv"})

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(payload["format"], "csv")
        self.assertIn("feedback_id", payload["content"])

    def test_feedback_evaluation_fixtures_endpoint_returns_fixtures(self) -> None:
        with patch(
            "backend.main.feedback_store.build_evaluation_fixtures",
            return_value=[
                {
                    "name": "ask_run-1",
                    "workflow_type": "ask",
                    "question": "Show CTR by campaign",
                    "expected_sql": "SELECT campaign_id FROM daily_performance",
                    "generated_sql": "SELECT campaign_name FROM daily_performance",
                    "feedback_label": "wrong_sql",
                    "note": "Use campaign_id instead.",
                }
            ],
        ):
            response = self.client.get("/feedback-evaluation-fixtures")

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertTrue(payload["ok"])
        self.assertEqual(len(payload["fixtures"]), 1)
        self.assertEqual(payload["fixtures"][0]["feedback_label"], "wrong_sql")


if __name__ == "__main__":
    unittest.main()
