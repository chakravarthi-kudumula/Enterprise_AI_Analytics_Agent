import json
from pathlib import Path
from typing import Any


CATALOG_PATH = Path("engine/semantic_catalog.json")
_catalog_cache: dict[str, Any] | None = None
_catalog_cache_mtime: float | None = None


def load_semantic_catalog() -> dict[str, Any]:
    global _catalog_cache, _catalog_cache_mtime

    current_mtime = CATALOG_PATH.stat().st_mtime
    if _catalog_cache is not None and _catalog_cache_mtime == current_mtime:
        return _catalog_cache

    with CATALOG_PATH.open("r", encoding="utf-8") as catalog_file:
        _catalog_cache = json.load(catalog_file)
    _catalog_cache_mtime = current_mtime
    return _catalog_cache


def validate_semantic_catalog(
    catalog: dict[str, Any], scanned_tables: list[dict[str, Any]]
) -> dict[str, Any]:
    warnings: list[str] = []
    catalog_table_names = set(catalog.get("tables", {}).keys())
    catalog_column_names = set(catalog.get("columns", {}).keys())
    available_tables = {table["table_name"] for table in scanned_tables}
    available_columns = {
        f"{table['table_name']}.{column['name']}"
        for table in scanned_tables
        for column in table.get("columns", [])
    }

    for table_name, table_profile in catalog.get("tables", {}).items():
        if table_name not in available_tables:
            warnings.append(f"Catalog table '{table_name}' was not found in the scanned schema.")
        for join in table_profile.get("joins", []):
            to_table = join.get("to_table")
            if to_table and to_table not in available_tables:
                warnings.append(
                    f"Catalog join target '{to_table}' for table '{table_name}' was not found in the scanned schema."
                )

    for column_name in catalog_column_names:
        if column_name not in available_columns:
            warnings.append(f"Catalog column '{column_name}' was not found in the scanned schema.")

    for metric_name, metric_profile in catalog.get("metrics", {}).items():
        for table_name in metric_profile.get("tables", []):
            if table_name not in available_tables:
                warnings.append(
                    f"Metric '{metric_name}' references missing table '{table_name}'."
                )

    uncataloged_tables = sorted(list(available_tables - catalog_table_names))
    uncataloged_columns = sorted(list(available_columns - catalog_column_names))

    for table_name in uncataloged_tables:
        warnings.append(f"Scanned table '{table_name}' does not yet have catalog coverage.")
    for column_name in uncataloged_columns:
        warnings.append(f"Scanned column '{column_name}' does not yet have catalog coverage.")

    return {
        "valid": not warnings,
        "warnings": warnings,
        "uncataloged_tables": uncataloged_tables,
        "uncataloged_columns": uncataloged_columns,
    }


def lookup_metric(catalog: dict[str, Any], metric_name: str) -> tuple[str, dict[str, Any]] | None:
    metrics = catalog.get("metrics", {})
    normalized_name = metric_name.strip().lower()
    if normalized_name in metrics:
        return normalized_name, metrics[normalized_name]

    synonym_target = catalog.get("synonyms", {}).get(normalized_name)
    if synonym_target and synonym_target in metrics:
        return synonym_target, metrics[synonym_target]

    return None
