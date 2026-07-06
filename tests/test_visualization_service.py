import unittest

from backend.services.visualization import choose_chart_spec


class VisualizationServiceTests(unittest.TestCase):
    def test_date_category_and_numeric_results_choose_multi_line_chart(self) -> None:
        chart = choose_chart_spec(
            [
                {"event_date": "2026-07-01", "channel": "Search", "ctr": 0.05},
                {"event_date": "2026-07-02", "channel": "Search", "ctr": 0.06},
            ]
        )
        self.assertEqual(chart["type"], "multi_line")
        self.assertEqual(chart["x_axis"], "event_date")
        self.assertEqual(chart["series_column"], "channel")
        self.assertEqual(chart["y_axis"], "ctr")

    def test_date_and_numeric_results_choose_line_chart(self) -> None:
        chart = choose_chart_spec(
            [
                {"event_date": "2026-07-01", "ctr": 0.05},
                {"event_date": "2026-07-02", "ctr": 0.06},
            ]
        )
        self.assertEqual(chart["type"], "line")
        self.assertEqual(chart["x_axis"], "event_date")
        self.assertEqual(chart["y_axis"], "ctr")

    def test_category_and_numeric_results_choose_bar_chart(self) -> None:
        chart = choose_chart_spec(
            [
                {"campaign_name": "Campaign A", "ctr": 0.05},
                {"campaign_name": "Campaign B", "ctr": 0.06},
            ]
        )
        self.assertEqual(chart["type"], "bar")
        self.assertEqual(chart["x_axis"], "campaign_name")
        self.assertEqual(chart["y_axis"], "ctr")

    def test_single_numeric_result_chooses_kpi(self) -> None:
        chart = choose_chart_spec([{"ctr": 0.058}])
        self.assertEqual(chart["type"], "kpi")
        self.assertEqual(chart["y_axis"], "ctr")

    def test_category_and_two_numeric_results_choose_grouped_bar(self) -> None:
        chart = choose_chart_spec(
            [
                {"campaign_name": "Campaign A", "clicks": 100, "impressions": 1000},
                {"campaign_name": "Campaign B", "clicks": 120, "impressions": 1100},
            ]
        )
        self.assertEqual(chart["type"], "grouped_bar")
        self.assertEqual(chart["x_axis"], "campaign_name")
        self.assertEqual(chart["value_columns"], ["clicks", "impressions"])

    def test_two_numeric_columns_choose_scatter(self) -> None:
        chart = choose_chart_spec(
            [
                {"clicks": 100, "impressions": 1000},
                {"clicks": 120, "impressions": 1100},
            ]
        )
        self.assertEqual(chart["type"], "scatter")
        self.assertEqual(chart["x_axis"], "clicks")
        self.assertEqual(chart["y_axis"], "impressions")

    def test_date_column_name_detection_works_for_month_column(self) -> None:
        chart = choose_chart_spec(
            [
                {"report_month": "Jan 2026", "ctr": 0.05},
                {"report_month": "Feb 2026", "ctr": 0.06},
            ]
        )
        self.assertEqual(chart["type"], "line")
        self.assertEqual(chart["x_axis"], "report_month")


if __name__ == "__main__":
    unittest.main()
