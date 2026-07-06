import unittest

from backend.services.sql_validator import validate_sql_against_schema


class SQLValidatorTests(unittest.TestCase):
    def setUp(self) -> None:
        self.schema_tables = [
            {
                "table_name": "daily_performance",
                "columns": [
                    {"name": "campaign_id", "type": "INTEGER", "nullable": False},
                    {"name": "clicks", "type": "INTEGER", "nullable": False},
                    {"name": "impressions", "type": "INTEGER", "nullable": False},
                ],
            },
            {
                "table_name": "campaigns",
                "columns": [
                    {"name": "campaign_id", "type": "INTEGER", "nullable": False},
                    {"name": "campaign_name", "type": "TEXT", "nullable": False},
                ],
            },
        ]

    def test_blocks_unsafe_sql_operation(self) -> None:
        result = validate_sql_against_schema("DROP TABLE users", self.schema_tables, max_rows=200)
        self.assertFalse(result.safe)
        self.assertIn("Blocked: unsafe SQL operation", result.blocked_reason)

    def test_blocks_multiple_statements(self) -> None:
        result = validate_sql_against_schema(
            "SELECT * FROM campaigns; SELECT * FROM daily_performance",
            self.schema_tables,
            max_rows=200,
        )
        self.assertFalse(result.safe)
        self.assertIn("multiple SQL statements", result.blocked_reason)

    def test_blocks_missing_table(self) -> None:
        result = validate_sql_against_schema(
            "SELECT * FROM imaginary_table",
            self.schema_tables,
            max_rows=200,
        )
        self.assertFalse(result.safe)
        self.assertIn("referenced table does not exist", result.blocked_reason)

    def test_blocks_missing_column(self) -> None:
        result = validate_sql_against_schema(
            "SELECT dp.fake_column FROM daily_performance dp",
            self.schema_tables,
            max_rows=200,
        )
        self.assertFalse(result.safe)
        self.assertIn("referenced column does not exist", result.blocked_reason)

    def test_applies_limit_and_timeout_warning(self) -> None:
        result = validate_sql_against_schema(
            "SELECT * FROM campaigns",
            self.schema_tables,
            max_rows=200,
        )
        self.assertTrue(result.safe)
        self.assertTrue(result.row_limit_applied)
        self.assertIn("LIMIT 200", result.normalized_sql)
        self.assertTrue(any("30-second timeout" in warning for warning in result.warnings))
        self.assertTrue(any("SELECT *" in warning for warning in result.warnings))

    def test_accepts_unqualified_column_when_unambiguous(self) -> None:
        result = validate_sql_against_schema(
            "SELECT campaign_name FROM campaigns",
            self.schema_tables,
            max_rows=200,
        )
        self.assertTrue(result.safe)

    def test_blocks_unqualified_column_when_ambiguous(self) -> None:
        result = validate_sql_against_schema(
            "SELECT campaign_id FROM campaigns c JOIN daily_performance dp ON c.campaign_id = dp.campaign_id",
            self.schema_tables,
            max_rows=200,
        )
        self.assertFalse(result.safe)
        self.assertIn("unqualified column is ambiguous", result.blocked_reason)

    def test_adds_expensive_query_warning(self) -> None:
        result = validate_sql_against_schema(
            "SELECT campaign_name FROM campaigns ORDER BY campaign_name",
            self.schema_tables,
            max_rows=200,
        )
        self.assertTrue(result.safe)
        self.assertTrue(any("expensive" in warning.lower() for warning in result.warnings))


if __name__ == "__main__":
    unittest.main()
