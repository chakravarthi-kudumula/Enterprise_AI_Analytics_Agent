import unittest
from unittest.mock import MagicMock, patch

from sqlalchemy.exc import OperationalError

from backend.services.execution import execute_validated_sql


class ExecutionEngineTests(unittest.TestCase):
    def test_shapes_results_and_caps_columns(self) -> None:
        fake_rows = [
            {"a": 1, "b": 2, "c": 3},
            {"a": 4, "b": 5, "c": 6},
        ]
        fake_result = MagicMock()
        fake_result.fetchmany.return_value = [MagicMock(_mapping=row) for row in fake_rows]
        fake_connection = MagicMock()
        fake_connection.execute.side_effect = [None, fake_result]
        fake_connect_context = MagicMock()
        fake_connect_context.__enter__.return_value = fake_connection
        fake_engine = MagicMock()
        fake_engine.connect.return_value = fake_connect_context

        with patch("backend.services.execution.create_engine", return_value=fake_engine):
            result = execute_validated_sql(
                "postgresql://example",
                "SELECT a, b, c FROM demo LIMIT 1000",
                max_rows=1000,
                max_columns=2,
            )

        self.assertTrue(result.ok)
        self.assertEqual(result.returned_rows, 2)
        self.assertEqual(result.returned_columns, 2)
        self.assertTrue(result.column_limit_applied)
        self.assertEqual(list(result.results[0].keys()), ["a", "b"])
        self.assertTrue(result.csv_data.startswith("a,b"))

    def test_reports_timeout_error(self) -> None:
        fake_connection = MagicMock()
        fake_connection.execute.side_effect = OperationalError("stmt", {}, Exception("statement timeout"))
        fake_connect_context = MagicMock()
        fake_connect_context.__enter__.return_value = fake_connection
        fake_engine = MagicMock()
        fake_engine.connect.return_value = fake_connect_context

        with patch("backend.services.execution.create_engine", return_value=fake_engine):
            result = execute_validated_sql(
                "postgresql://example",
                "SELECT * FROM demo LIMIT 1000",
            )

        self.assertFalse(result.ok)
        self.assertTrue(result.timed_out)
        self.assertEqual(result.error_type, "timeout")


if __name__ == "__main__":
    unittest.main()
