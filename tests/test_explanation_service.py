import unittest
from unittest.mock import patch

from backend.services.explanation import (
    build_explanation_cache_key,
    build_result_statistics,
    generate_result_explanation,
)


class ExplanationServiceTests(unittest.TestCase):
    def test_build_result_statistics_for_ranking_includes_top_vs_average(self) -> None:
        results = [
            {"campaign_name": "A", "ctr": 0.058},
            {"campaign_name": "B", "ctr": 0.044},
            {"campaign_name": "C", "ctr": 0.039},
        ]

        statistics = build_result_statistics(results, "bar")

        self.assertEqual(statistics["analysis_type"], "ranking")
        self.assertEqual(statistics["top_row"]["dimension"], "A")
        self.assertIn("top_vs_average_pct", statistics)
        self.assertIn("numeric_columns", statistics)

    def test_generate_result_explanation_uses_template_fallback_and_confidence(self) -> None:
        results = [{"campaign_name": "A", "ctr": 0.058}, {"campaign_name": "B", "ctr": 0.044}]

        with patch(
            "backend.services.explanation.generate_local_model_response",
            return_value=(False, "Local model request failed"),
        ):
            explanation, warnings = generate_result_explanation(
                base_url="http://127.0.0.1:11434",
                model="llama3.1:8b",
                question="Show top campaigns by CTR",
                sql="SELECT campaign_name, ctr FROM t LIMIT 10",
                results=results,
                semantic_catalog={"metrics": {"ctr": {"definition": "click-through rate", "formula": "...", "tables": ["t"]}}},
                matched_metrics=["ctr"],
                chart_type="bar",
            )

        self.assertTrue(warnings)
        self.assertEqual(explanation["analysis_type"], "ranking")
        self.assertIn("leads", explanation["business_summary"])
        self.assertIn(explanation["confidence"], {"medium", "low"})

    def test_explanation_cache_key_changes_with_chart_type(self) -> None:
        results = [{"campaign_name": "A", "ctr": 0.058}]
        key_one = build_explanation_cache_key(
            question="Show top campaigns by CTR",
            sql="SELECT campaign_name, ctr FROM t LIMIT 10",
            results=results,
            chart_type="bar",
        )
        key_two = build_explanation_cache_key(
            question="Show top campaigns by CTR",
            sql="SELECT campaign_name, ctr FROM t LIMIT 10",
            results=results,
            chart_type="line",
        )
        self.assertNotEqual(key_one, key_two)


if __name__ == "__main__":
    unittest.main()
