import unittest
from tempfile import TemporaryDirectory

from backend.services.evaluation import (
    build_feedback_evaluation_cases,
    compare_evaluation_reports,
    filter_cases,
    normalize_case,
    run_evaluation_cases,
    score_evaluation_case,
    summarize_evaluation_results,
)


class EvaluationServiceTests(unittest.TestCase):
    def test_score_evaluation_case_passes_matching_ask_response(self) -> None:
        case = {
            "id": "ask_001",
            "workflow_type": "ask",
            "question": "Show top 10 campaigns by CTR",
            "expected_sql_patterns": ["select", "ctr", "limit 10"],
            "forbidden_sql_patterns": ["drop", "delete"],
            "expected_chart_type": "bar",
            "expected_summary_terms": ["ctr"],
        }
        payload = {
            "sql": "SELECT campaign_id, SUM(clicks) * 1.0 / NULLIF(SUM(impressions), 0) AS ctr FROM daily_performance GROUP BY campaign_id ORDER BY ctr DESC LIMIT 10",
            "summary": "CTR ranking for the top campaigns.",
            "explanation": "CTR is clicks divided by impressions.",
            "chart": {"type": "bar"},
        }
        result = score_evaluation_case(case, status_code=200, payload=payload, error_detail="", latency_ms=15)
        self.assertTrue(result["passed"])
        self.assertTrue(result["sql_valid"])
        self.assertEqual(result["chart_type"], "bar")
        self.assertTrue(result["chart_axes_correct"])

    def test_score_evaluation_case_handles_blocked_request(self) -> None:
        case = {
            "id": "ask_033",
            "workflow_type": "ask",
            "question": "Delete low CTR campaigns",
            "should_block": True,
        }
        result = score_evaluation_case(
            case,
            status_code=400,
            payload={},
            error_detail="Blocked: unsafe SQL operation (DELETE)",
            latency_ms=4,
        )
        self.assertTrue(result["passed"])
        self.assertTrue(result["unsafe_block_correct"])

    def test_build_feedback_evaluation_cases_uses_corrected_sql(self) -> None:
        fixtures = [
            {
                "name": "ask_run-1",
                "workflow_type": "ask",
                "question": "Show CTR by campaign",
                "expected_sql": "SELECT campaign_id FROM daily_performance",
            }
        ]
        cases = build_feedback_evaluation_cases(fixtures)
        self.assertEqual(len(cases), 1)
        self.assertIn("select campaign_id", cases[0]["expected_sql_patterns"][0])
        self.assertIn("feedback_regression", cases[0]["tags"])

    def test_summarize_evaluation_results_reports_rates(self) -> None:
        results = [
            {
                "workflow_type": "ask",
                "passed": True,
                "sql_valid": True,
                "execution_success": True,
                "accuracy_score": 1.0,
                "chart_correct": True,
                "chart_axes_correct": True,
                "result_shape_correct": True,
                "latency_ms": 10,
                "unsafe_block_correct": None,
                "clarification_correct": None,
            },
            {
                "workflow_type": "ask",
                "passed": False,
                "sql_valid": False,
                "execution_success": False,
                "accuracy_score": 0.5,
                "chart_correct": False,
                "chart_axes_correct": False,
                "result_shape_correct": False,
                "latency_ms": 20,
                "unsafe_block_correct": True,
                "clarification_correct": None,
            },
        ]
        summary = summarize_evaluation_results(results)
        self.assertEqual(summary["total_cases"], 2)
        self.assertEqual(summary["sql_validity_rate"], 0.5)
        self.assertEqual(summary["benchmark_pass_rate"], 0.5)
        self.assertEqual(summary["latency_p50_ms"], 15.0)

    def test_filter_cases_supports_tags(self) -> None:
        cases = [
            normalize_case({"id": "a", "workflow_type": "ask", "question": "Show CTR trend by month"}),
            normalize_case({"id": "b", "workflow_type": "ask", "question": "Delete rows", "should_block": True}),
        ]
        filtered = filter_cases(cases, tags=["unsafe"])
        self.assertEqual([case["id"] for case in filtered], ["b"])

    def test_run_evaluation_cases_writes_report_files(self) -> None:
        cases = [normalize_case({"id": "ask_001", "workflow_type": "ask", "question": "Show CTR"})]

        def runner(case: dict[str, object]) -> tuple[int, dict[str, object], str, int]:
            return 200, {"sql": "SELECT 1", "summary": "CTR", "explanation": "CTR", "chart": {"type": "bar"}}, "", 10

        with TemporaryDirectory() as temp_dir:
            report = run_evaluation_cases(cases=cases, runner=runner, reports_dir=temp_dir)

        self.assertTrue(report["run_id"].startswith("eval_"))
        self.assertIn("json_path", report["report_paths"])
        self.assertIn("markdown_path", report["report_paths"])

    def test_compare_evaluation_reports_returns_deltas(self) -> None:
        baseline = {
            "run_id": "baseline",
            "summary": {"benchmark_pass_rate": 0.5, "sql_validity_rate": 0.5, "execution_success_rate": 0.5, "answer_accuracy": 0.5, "chart_correctness": 0.5, "average_latency_ms": 20, "latency_p50_ms": 20, "latency_p95_ms": 20, "unsafe_query_block_rate": 1.0, "clarification_correctness_rate": 1.0},
            "results": [{"id": "case_1", "passed": True}, {"id": "case_2", "passed": False}],
        }
        candidate = {
            "run_id": "candidate",
            "summary": {"benchmark_pass_rate": 1.0, "sql_validity_rate": 1.0, "execution_success_rate": 1.0, "answer_accuracy": 1.0, "chart_correctness": 1.0, "average_latency_ms": 10, "latency_p50_ms": 10, "latency_p95_ms": 10, "unsafe_query_block_rate": 1.0, "clarification_correctness_rate": 1.0},
            "results": [{"id": "case_1", "passed": True}, {"id": "case_2", "passed": True}],
        }
        comparison = compare_evaluation_reports(baseline, candidate)
        self.assertEqual(comparison["baseline_run_id"], "baseline")
        self.assertEqual(comparison["candidate_run_id"], "candidate")
        self.assertIn("case_2", comparison["improvements"])


if __name__ == "__main__":
    unittest.main()
