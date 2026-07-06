import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import app
from backend.services.connection_store import StoredConnection
from backend.services.catalog import lookup_metric, validate_semantic_catalog


class SemanticCatalogEndpointTests(unittest.TestCase):
    def setUp(self) -> None:
        self.client = TestClient(app)

    def test_semantic_catalog_returns_ctr_metric(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-ctr",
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
                        {"name": "clicks", "type": "INTEGER", "nullable": False},
                        {"name": "impressions", "type": "INTEGER", "nullable": False},
                        {"name": "performance_date", "type": "DATE", "nullable": False},
                    ],
                    "primary_keys": [],
                    "foreign_keys": [],
                    "indexes": [],
                    "row_count": 10,
                    "sample_rows": [],
                    "scan_warnings": [],
                },
                {
                    "table_name": "campaigns",
                    "columns": [
                        {"name": "campaign_id", "type": "INTEGER", "nullable": False},
                        {"name": "campaign_name", "type": "TEXT", "nullable": False},
                        {"name": "channel", "type": "TEXT", "nullable": False},
                    ],
                    "primary_keys": [],
                    "foreign_keys": [],
                    "indexes": [],
                    "row_count": 2,
                    "sample_rows": [],
                    "scan_warnings": [],
                },
            ],
        )

        with patch("backend.main.connection_store.get", return_value=stored_connection):
            response = self.client.post("/semantic-catalog", json={"connection_id": "conn-ctr"})

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["metrics"]["ctr"]["definition"], "Click-through rate")
        self.assertEqual(
            payload["metrics"]["ctr"]["formula"],
            "SUM(clicks) / NULLIF(SUM(impressions), 0)",
        )

    def test_catalog_validation_warns_for_missing_reference(self) -> None:
        catalog = {
            "tables": {"missing_table": {"purpose": "x", "primary_grain": "y", "joins": []}},
            "columns": {"missing_table.id": {"meaning": "Identifier"}},
            "metrics": {"broken_metric": {"definition": "x", "formula": "1", "tables": ["missing_table"]}},
            "synonyms": {},
        }
        schema = [
            {
                "table_name": "campaigns",
                "columns": [{"name": "campaign_id", "type": "INTEGER", "nullable": False}],
            }
        ]

        validation = validate_semantic_catalog(catalog, schema)

        self.assertFalse(validation["valid"])
        self.assertTrue(any("missing_table" in warning for warning in validation["warnings"]))

    def test_metric_lookup_resolves_synonym(self) -> None:
        catalog = {
            "metrics": {
                "ctr": {
                    "definition": "Click-through rate",
                    "formula": "SUM(clicks) / NULLIF(SUM(impressions), 0)",
                    "tables": ["daily_performance"],
                }
            },
            "synonyms": {"click rate": "ctr"},
        }

        resolved = lookup_metric(catalog, "click rate")

        self.assertIsNotNone(resolved)
        metric_name, metric = resolved
        self.assertEqual(metric_name, "ctr")
        self.assertEqual(metric["definition"], "Click-through rate")

    def test_metric_definition_endpoint_returns_ctr_by_synonym(self) -> None:
        stored_connection = StoredConnection(
            connection_id="conn-metric",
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
                "/metric-definition",
                json={"connection_id": "conn-metric", "metric_name": "click rate"},
            )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertEqual(payload["metric_name"], "ctr")
        self.assertEqual(payload["definition"], "Click-through rate")


if __name__ == "__main__":
    unittest.main()
