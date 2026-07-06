from calendar import month_name
from datetime import date, timedelta
import json
import re
from typing import Any

from backend.config import settings
from backend.services.catalog import lookup_metric
from backend.services.connection_store import connection_store
from backend.services.execution import execute_validated_sql
from backend.services.sql_validator import validate_sql_against_schema
from backend.services.visualization import choose_chart_spec


DEFAULT_ANALYSIS_PAGE_SIZE = 100
ROOT_CAUSE_PAGE_SIZE = 100
MONTH_NAME_TO_NUMBER = {
    name.lower(): index
    for index, name in enumerate(month_name)
    if name
}
QUARTER_TO_MONTH = {"q1": 1, "q2": 4, "q3": 7, "q4": 10}


def detect_analysis_type(question: str) -> str:
    normalized = question.lower()
    if (
        "month-over-month" in normalized
        or "month over month" in normalized
        or "mom" in normalized
        or ("last month" in normalized and any(token in normalized for token in ["drop", "decline", "decrease", "growth", "increase"]))
    ):
        return "mom_change_diagnosis"
    if any(token in normalized for token in ["contribution", "share", "mix"]):
        return "contribution_breakdown"
    if any(token in normalized for token in ["average", "vs average", "compared to average"]):
        return "average_comparison"
    if any(token in normalized for token in ["top", "bottom", "best", "worst", "rank", "ranking", "performer"]):
        return "ranking"
    return "performance_overview"


def _schema_map(schema_tables: list[dict[str, Any]]) -> dict[str, set[str]]:
    return {
        table["table_name"]: {column["name"] for column in table.get("columns", [])}
        for table in schema_tables
    }


def _find_metric_name(question: str, semantic_catalog: dict[str, Any]) -> str:
    metric_match = lookup_metric(semantic_catalog, question)
    if metric_match is not None:
        return metric_match[0]

    lowered = question.lower()
    for metric_name in semantic_catalog.get("metrics", {}):
        if metric_name in lowered:
            return metric_name

    if "click-through rate" in lowered or "click rate" in lowered:
        return "ctr"
    return next(iter(semantic_catalog.get("metrics", {})), "")


def _find_date_column(fact_table: str, schema_map: dict[str, set[str]]) -> str:
    preferred = ("performance_date", "event_date", "date", "created_at", "updated_at")
    for candidate in preferred:
        if candidate in schema_map.get(fact_table, set()):
            return f"{fact_table}.{candidate}"
    for column_name in schema_map.get(fact_table, set()):
        if "date" in column_name or "month" in column_name or "time" in column_name:
            return f"{fact_table}.{column_name}"
    return ""


def _find_join_clause(fact_table: str, target_table: str, semantic_catalog: dict[str, Any]) -> str:
    fact_profile = semantic_catalog.get("tables", {}).get(fact_table, {})
    for join in fact_profile.get("joins", []):
        if join.get("to_table") == target_table:
            return f"JOIN {target_table} ON {join['on']}"

    target_profile = semantic_catalog.get("tables", {}).get(target_table, {})
    for join in target_profile.get("joins", []):
        if join.get("to_table") == fact_table:
            return f"JOIN {target_table} ON {join['on']}"
    return ""


def _find_dimension_configs(
    fact_table: str,
    schema_map: dict[str, set[str]],
    semantic_catalog: dict[str, Any],
) -> list[dict[str, str]]:
    dimensions: list[dict[str, str]] = []

    if "campaigns" in schema_map and "campaign_name" in schema_map["campaigns"]:
        join_clause = _find_join_clause(fact_table, "campaigns", semantic_catalog)
        if join_clause:
            dimensions.append(
                {
                    "label": "campaign",
                    "select_expr": "campaigns.campaign_name",
                    "join_clause": join_clause,
                }
            )
    if "campaigns" in schema_map and "channel" in schema_map["campaigns"]:
        join_clause = _find_join_clause(fact_table, "campaigns", semantic_catalog)
        if join_clause:
            dimensions.append(
                {
                    "label": "channel",
                    "select_expr": "campaigns.channel",
                    "join_clause": join_clause,
                }
            )

    for column_name in [
        "advertiser",
        "advertiser_name",
        "device",
        "device_type",
        "category",
        "audience_segment",
        "segment",
        "placement",
        "country",
        "geo",
        "region",
    ]:
        if column_name in schema_map.get(fact_table, set()):
            dimensions.append(
                {
                    "label": column_name,
                    "select_expr": f"{fact_table}.{column_name}",
                    "join_clause": "",
                }
            )

    if "campaign_id" in schema_map.get(fact_table, set()):
        dimensions.append(
            {
                "label": "campaign_id",
                "select_expr": f"{fact_table}.campaign_id",
                "join_clause": "",
            }
        )

    seen: set[str] = set()
    unique_dimensions: list[dict[str, str]] = []
    for dimension in dimensions:
        if dimension["label"] in seen:
            continue
        seen.add(dimension["label"])
        unique_dimensions.append(dimension)
    return unique_dimensions


def _build_total_mom_sql(fact_table: str, date_column: str, metric_expr: str) -> str:
    return f"""
WITH monthly AS (
    SELECT
        DATE_TRUNC('month', {date_column}) AS month_start,
        {metric_expr} AS metric_value
    FROM {fact_table}
    WHERE DATE_TRUNC('month', {date_column}) IN (
        DATE_TRUNC('month', CURRENT_DATE) - INTERVAL '1 month',
        DATE_TRUNC('month', CURRENT_DATE) - INTERVAL '2 month'
    )
    GROUP BY 1
)
SELECT
    MAX(CASE WHEN month_start = DATE_TRUNC('month', CURRENT_DATE) - INTERVAL '1 month' THEN metric_value END) AS current_value,
    MAX(CASE WHEN month_start = DATE_TRUNC('month', CURRENT_DATE) - INTERVAL '2 month' THEN metric_value END) AS previous_value
FROM monthly
""".strip()


def _build_total_period_sql(
    fact_table: str,
    date_column: str,
    metric_expr: str,
    current_period_start: date,
    previous_period_start: date,
) -> str:
    current_period_literal = current_period_start.isoformat()
    previous_period_literal = previous_period_start.isoformat()
    return f"""
WITH monthly AS (
    SELECT
        DATE_TRUNC('month', {date_column}) AS month_start,
        {metric_expr} AS metric_value
    FROM {fact_table}
    WHERE DATE_TRUNC('month', {date_column}) IN (
        DATE '{current_period_literal}',
        DATE '{previous_period_literal}'
    )
    GROUP BY 1
)
SELECT
    MAX(CASE WHEN month_start = DATE '{current_period_literal}' THEN metric_value END) AS current_value,
    MAX(CASE WHEN month_start = DATE '{previous_period_literal}' THEN metric_value END) AS previous_value
FROM monthly
""".strip()


def _build_segment_mom_sql(
    fact_table: str,
    date_column: str,
    metric_expr: str,
    dimension: dict[str, str],
) -> str:
    join_clause = dimension["join_clause"]
    return f"""
WITH monthly AS (
    SELECT
        {dimension['select_expr']} AS dimension_value,
        DATE_TRUNC('month', {date_column}) AS month_start,
        {metric_expr} AS metric_value
    FROM {fact_table}
    {join_clause}
    WHERE DATE_TRUNC('month', {date_column}) IN (
        DATE_TRUNC('month', CURRENT_DATE) - INTERVAL '1 month',
        DATE_TRUNC('month', CURRENT_DATE) - INTERVAL '2 month'
    )
    GROUP BY 1, 2
)
SELECT
    dimension_value,
    MAX(CASE WHEN month_start = DATE_TRUNC('month', CURRENT_DATE) - INTERVAL '1 month' THEN metric_value END) AS current_value,
    MAX(CASE WHEN month_start = DATE_TRUNC('month', CURRENT_DATE) - INTERVAL '2 month' THEN metric_value END) AS previous_value
FROM monthly
GROUP BY 1
ORDER BY current_value DESC NULLS LAST
LIMIT 25
""".strip()


def _build_segment_period_sql(
    fact_table: str,
    date_column: str,
    metric_expr: str,
    dimension: dict[str, str],
    current_period_start: date,
    previous_period_start: date,
) -> str:
    join_clause = dimension["join_clause"]
    current_period_literal = current_period_start.isoformat()
    previous_period_literal = previous_period_start.isoformat()
    return f"""
WITH monthly AS (
    SELECT
        {dimension['select_expr']} AS dimension_value,
        DATE_TRUNC('month', {date_column}) AS month_start,
        {metric_expr} AS metric_value
    FROM {fact_table}
    {join_clause}
    WHERE DATE_TRUNC('month', {date_column}) IN (
        DATE '{current_period_literal}',
        DATE '{previous_period_literal}'
    )
    GROUP BY 1, 2
)
SELECT
    dimension_value,
    MAX(CASE WHEN month_start = DATE '{current_period_literal}' THEN metric_value END) AS current_value,
    MAX(CASE WHEN month_start = DATE '{previous_period_literal}' THEN metric_value END) AS previous_value
FROM monthly
GROUP BY 1
ORDER BY current_value DESC NULLS LAST
LIMIT 25
""".strip()


def _build_segment_period_detail_sql(
    fact_table: str,
    date_column: str,
    metric_expr: str,
    dimension: dict[str, str],
    current_period_start: date,
    previous_period_start: date,
    period_grain: str,
) -> str:
    join_clause = dimension["join_clause"]
    current_filter = _period_filter_sql(date_column, current_period_start, period_grain)
    previous_filter = _period_filter_sql(date_column, previous_period_start, period_grain)
    return f"""
SELECT
    {dimension['select_expr']} AS dimension_value,
    {metric_expr} FILTER (WHERE {current_filter}) AS current_value,
    {metric_expr} FILTER (WHERE {previous_filter}) AS previous_value
FROM {fact_table}
{join_clause}
GROUP BY 1
ORDER BY current_value DESC NULLS LAST
LIMIT 25
""".strip()


def _build_dimension_metric_sql(
    fact_table: str,
    metric_expr: str,
    dimension: dict[str, str],
    *,
    limit: int = 25,
) -> str:
    join_clause = dimension["join_clause"]
    return f"""
SELECT
    {dimension['select_expr']} AS dimension_value,
    {metric_expr} AS metric_value
FROM {fact_table}
{join_clause}
GROUP BY 1
ORDER BY metric_value DESC NULLS LAST
LIMIT {limit}
""".strip()


def _build_ctr_drilldown_sql(
    fact_table: str,
    date_column: str,
    parent_dimension: dict[str, str],
    parent_value: str,
    child_dimension: dict[str, str],
    current_period_start: date,
    previous_period_start: date,
    period_grain: str,
) -> str:
    parent_join = parent_dimension["join_clause"]
    child_join = child_dimension["join_clause"]
    join_clause = parent_join if parent_join == child_join else "\n".join(filter(None, [parent_join, child_join]))
    parent_filter = parent_dimension["select_expr"]
    escaped_value = parent_value.replace("'", "''")
    current_filter = _period_filter_sql(date_column, current_period_start, period_grain)
    previous_filter = _period_filter_sql(date_column, previous_period_start, period_grain)
    return f"""
SELECT
    {child_dimension['select_expr']} AS child_dimension_value,
    (SUM(clicks) FILTER (WHERE {current_filter}) * 1.0 / NULLIF(SUM(impressions) FILTER (WHERE {current_filter}), 0)) AS current_value,
    (SUM(clicks) FILTER (WHERE {previous_filter}) * 1.0 / NULLIF(SUM(impressions) FILTER (WHERE {previous_filter}), 0)) AS previous_value,
    SUM(clicks) FILTER (WHERE {current_filter}) AS current_clicks,
    SUM(clicks) FILTER (WHERE {previous_filter}) AS previous_clicks,
    SUM(impressions) FILTER (WHERE {current_filter}) AS current_impressions,
    SUM(impressions) FILTER (WHERE {previous_filter}) AS previous_impressions
FROM {fact_table}
{join_clause}
WHERE {parent_filter} = '{escaped_value}'
GROUP BY 1
ORDER BY current_value DESC NULLS LAST
LIMIT 20
""".strip()


def _safe_pct_change(current_value: float | None, previous_value: float | None) -> float | None:
    if current_value is None or previous_value in (None, 0, 0.0):
        return None
    return round(((current_value - previous_value) / previous_value) * 100, 2)


def _to_float(value: Any) -> float | None:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _period_label(period_start: date) -> str:
    return period_start.strftime("%Y-%m")


def _previous_month_start(period_start: date) -> date:
    if period_start.month == 1:
        return date(period_start.year - 1, 12, 1)
    return date(period_start.year, period_start.month - 1, 1)


def _quarter_start(year: int, quarter_text: str) -> date:
    return date(year, QUARTER_TO_MONTH[quarter_text], 1)


def _quarter_label(period_start: date) -> str:
    quarter = ((period_start.month - 1) // 3) + 1
    return f"{period_start.year}-Q{quarter}"


def _previous_quarter_start(period_start: date) -> date:
    quarter_start_month = ((period_start.month - 1) // 3) * 3 + 1
    quarter_start = date(period_start.year, quarter_start_month, 1)
    if quarter_start.month == 1:
        return date(quarter_start.year - 1, 10, 1)
    return date(quarter_start.year, quarter_start.month - 3, 1)


def _period_bounds(period_start: date, period_grain: str) -> tuple[date, date]:
    if period_grain == "rolling_30d":
        return period_start, period_start + timedelta(days=30)
    if period_grain == "week":
        return period_start, period_start + timedelta(days=7)
    if period_grain == "quarter":
        if period_start.month == 10:
            return period_start, date(period_start.year + 1, 1, 1)
        return period_start, date(period_start.year, period_start.month + 3, 1)
    if period_grain == "year":
        return period_start, date(period_start.year + 1, 1, 1)
    return period_start, date(period_start.year + (1 if period_start.month == 12 else 0), 1 if period_start.month == 12 else period_start.month + 1, 1)


def _previous_period_start(period_start: date, period_grain: str) -> date:
    if period_grain == "rolling_30d":
        return period_start - timedelta(days=30)
    if period_grain == "week":
        return period_start - timedelta(days=7)
    if period_grain == "quarter":
        return _previous_quarter_start(period_start)
    if period_grain == "year":
        return date(period_start.year - 1, 1, 1)
    return _previous_month_start(period_start)


def _period_comparison_label(period_start: date, period_grain: str) -> str:
    if period_grain == "rolling_30d":
        return period_start.isoformat()
    if period_grain == "week":
        return period_start.isoformat()
    if period_grain == "quarter":
        return _quarter_label(period_start)
    if period_grain == "year":
        return str(period_start.year)
    return _period_label(period_start)


def _period_filter_sql(date_column: str, period_start: date, period_grain: str) -> str:
    period_end = _period_bounds(period_start, period_grain)[1]
    return f"{date_column} >= DATE '{period_start.isoformat()}' AND {date_column} < DATE '{period_end.isoformat()}'"


def parse_root_cause_period(
    question: str,
    today: date | None = None,
    *,
    period_grain: str = "month",
    period_label: str = "",
    period_year: int | None = None,
) -> tuple[date, date, str]:
    reference_date = today or date.today()
    lowered = question.lower()
    normalized_label = period_label.strip().lower()

    if period_grain == "year":
        year_value = period_year
        if year_value is None:
            year_match = re.search(r"\b(20\d{2})\b", lowered)
            year_value = int(year_match.group(1)) if year_match else reference_date.year - 1
        current_period_start = date(year_value, 1, 1)
        return current_period_start, _previous_period_start(current_period_start, "year"), "year"

    if period_grain == "quarter" or re.search(r"\bq[1-4]\b", lowered) or re.search(r"\bq[1-4]\b", normalized_label):
        quarter_source = normalized_label or lowered
        quarter_match = re.search(r"\b(q[1-4])\b", quarter_source)
        quarter_text = quarter_match.group(1) if quarter_match else "q4"
        year_match = re.search(r"\b(20\d{2})\b", normalized_label or lowered)
        year_value = int(year_match.group(1)) if year_match else reference_date.year
        if quarter_text in QUARTER_TO_MONTH and QUARTER_TO_MONTH[quarter_text] > reference_date.month and year_match is None:
            year_value -= 1
        current_period_start = _quarter_start(year_value, quarter_text)
        return current_period_start, _previous_period_start(current_period_start, "quarter"), "quarter"

    if "week over week" in lowered or "wow" in lowered:
        current_period_start = reference_date - timedelta(days=reference_date.weekday() + 7)
        current_period_start = current_period_start
        previous_period_start = current_period_start - timedelta(days=7)
        return current_period_start, previous_period_start, "week"

    if "year over year" in lowered or "yoy" in lowered:
        current_period_start = date(reference_date.year - 1, reference_date.month, 1)
        previous_period_start = date(reference_date.year - 2, reference_date.month, 1)
        return current_period_start, previous_period_start, "year"

    if "last 30 days" in lowered:
        current_period_start = reference_date - timedelta(days=30)
        previous_period_start = current_period_start - timedelta(days=30)
        return current_period_start, previous_period_start, "rolling_30d"

    if "last month" in lowered and not normalized_label:
        current_period_start = _previous_month_start(date(reference_date.year, reference_date.month, 1))
        previous_period_start = _previous_month_start(current_period_start)
        return current_period_start, previous_period_start, "month"

    month_source = normalized_label or lowered
    month_match = None
    for month_text, month_number in MONTH_NAME_TO_NUMBER.items():
        if month_text in month_source:
            month_match = (month_text, month_number)
            break
    if month_match:
        month_text, month_number = month_match
        year_match = re.search(r"\b(20\d{2})\b", month_source)
        year = int(year_match.group(1)) if year_match else reference_date.year
        if month_number > reference_date.month and year_match is None:
            year -= 1
        current_period_start = date(year, month_number, 1)
        previous_period_start = _previous_month_start(current_period_start)
        return current_period_start, previous_period_start, "month"

    current_period_start = _previous_month_start(date(reference_date.year, reference_date.month, 1))
    previous_period_start = _previous_month_start(current_period_start)
    return current_period_start, previous_period_start, "month"


def _execute_analysis_query(
    *,
    connection_id: str,
    database_url: str,
    schema_tables: list[dict[str, Any]],
    sql: str,
    cache_name: str,
) -> tuple[str, list[dict[str, Any]], dict[str, Any]]:
    validation = validate_sql_against_schema(
        sql=sql,
        schema_tables=schema_tables,
        max_rows=settings.max_result_rows,
    )
    if not validation.safe:
        raise ValueError(validation.blocked_reason)

    cache_key = f"analysis|{cache_name}|{validation.normalized_sql}|1|{DEFAULT_ANALYSIS_PAGE_SIZE}"
    cached_execution = connection_store.get_cached_query_result(connection_id, cache_key)
    execution = execute_validated_sql(
        database_url,
        validation.normalized_sql,
        page=1,
        page_size=DEFAULT_ANALYSIS_PAGE_SIZE,
        max_rows=settings.max_result_rows,
        max_columns=settings.max_result_columns,
        timeout_ms=settings.query_timeout_ms,
        row_limit_applied=validation.row_limit_applied,
        cached_result=cached_execution,
    )
    if execution.ok and not execution.cache_hit:
        connection_store.set_cached_query_result(
            connection_id,
            cache_key,
            execution,
            max_cache_size=settings.query_cache_size,
        )
    if not execution.ok:
        raise ValueError(f"SQL execution {execution.error_type} error: {execution.error_message}")

    supporting = {
        "name": cache_name,
        "sql": validation.normalized_sql,
        "row_count": execution.row_count,
        "returned_rows": execution.returned_rows,
    }
    return validation.normalized_sql, execution.results, supporting


def build_analysis_plan(
    question: str,
    schema_tables: list[dict[str, Any]],
    semantic_catalog: dict[str, Any],
) -> dict[str, Any]:
    schema_map = _schema_map(schema_tables)
    metric_name = _find_metric_name(question, semantic_catalog)
    metric_profile = semantic_catalog.get("metrics", {}).get(metric_name)
    if not metric_profile:
        raise ValueError("No supported metric could be resolved from the question.")

    fact_table = metric_profile["tables"][0]
    metric_expr = metric_profile["formula"]
    analysis_type = detect_analysis_type(question)
    dimensions = _find_dimension_configs(fact_table, schema_map, semantic_catalog)
    warnings: list[str] = []

    requested_dimension_tokens = {
        "advertiser": any(token in question.lower() for token in ["advertiser", "brand"]),
        "device": "device" in question.lower(),
        "category": "category" in question.lower(),
    }
    for token_name, requested in requested_dimension_tokens.items():
        if requested and not any(dimension["label"] == token_name or dimension["label"] == f"{token_name}_name" for dimension in dimensions):
            warnings.append(f"The scanned schema does not expose a '{token_name}' dimension for this analysis.")

    queries: list[dict[str, Any]] = []
    if analysis_type == "mom_change_diagnosis":
        date_column = _find_date_column(fact_table, schema_map)
        if not date_column:
            raise ValueError("A date column is required for month-over-month analysis but was not found.")
        queries.append(
            {
                "name": "overall_month_comparison",
                "sql": _build_total_mom_sql(fact_table, date_column, metric_expr),
                "required": True,
            }
        )
        for dimension in dimensions[:3]:
            queries.append(
                {
                    "name": f"{dimension['label']}_month_comparison",
                    "sql": _build_segment_mom_sql(fact_table, date_column, metric_expr, dimension),
                    "required": False,
                    "dimension": dimension["label"],
                }
            )
    else:
        primary_dimension = dimensions[0] if dimensions else {
            "label": "metric",
            "select_expr": f"'{metric_name}'",
            "join_clause": "",
        }
        queries.append(
            {
                "name": "dimension_metric_breakdown",
                "sql": _build_dimension_metric_sql(fact_table, metric_expr, primary_dimension),
                "required": True,
                "dimension": primary_dimension["label"],
            }
        )

    return {
        "analysis_type": analysis_type,
        "metric_name": metric_name,
        "metric_definition": metric_profile["definition"],
        "queries": queries,
        "warnings": warnings,
    }


def summarize_analysis(
    plan: dict[str, Any],
    query_results: dict[str, list[dict[str, Any]]],
) -> dict[str, Any]:
    analysis_type = plan["analysis_type"]
    metric_name = plan["metric_name"]
    warnings = list(plan.get("warnings", []))

    if analysis_type == "mom_change_diagnosis":
        overall_rows = query_results.get("overall_month_comparison", [])
        if not overall_rows:
            raise ValueError("The month-over-month comparison query returned no rows.")
        overall = overall_rows[0]
        current_value = _to_float(overall.get("current_value"))
        previous_value = _to_float(overall.get("previous_value"))
        pct_change = _safe_pct_change(current_value, previous_value)

        driver_rows: list[dict[str, Any]] = []
        for query in plan["queries"][1:]:
            rows = query_results.get(query["name"], [])
            for row in rows:
                current_dimension_value = str(row.get("dimension_value", "Unknown"))
                row_current = _to_float(row.get("current_value"))
                row_previous = _to_float(row.get("previous_value"))
                row_pct = _safe_pct_change(row_current, row_previous)
                impact = None
                if row_current is not None and row_previous is not None:
                    impact = round(row_current - row_previous, 6)
                driver_rows.append(
                    {
                        "dimension": query.get("dimension", "dimension"),
                        "value": current_dimension_value,
                        "current_value": row_current,
                        "previous_value": row_previous,
                        "pct_change": row_pct,
                        "contribution_pct": None,
                        "impact": impact,
                    }
                )

        driver_rows = sorted(
            [row for row in driver_rows if row["impact"] is not None],
            key=lambda row: row["impact"],
        )
        top_negative_drivers = driver_rows[:5]
        key_findings = []
        if pct_change is not None:
            direction = "fell" if pct_change < 0 else "grew"
            key_findings.append(
                f"{metric_name.upper()} {direction} by {abs(pct_change)}% versus the prior month."
            )
        if top_negative_drivers:
            first_driver = top_negative_drivers[0]
            key_findings.append(
                f"The largest negative driver was {first_driver['dimension']} = {first_driver['value']} with an impact of {first_driver['impact']}."
            )

        summary = "Month-over-month analysis completed."
        if pct_change is not None:
            direction = "drop" if pct_change < 0 else "increase"
            summary = (
                f"{metric_name.upper()} shows a {direction} of {abs(pct_change)}% last month versus the previous month."
            )

        primary_results = [
            {
                "dimension_value": driver["value"],
                "impact": driver["impact"],
                "pct_change": driver["pct_change"],
            }
            for driver in top_negative_drivers
        ]
        chart = choose_chart_spec(primary_results, title=f"{metric_name.upper()} change drivers")
        return {
            "summary": summary,
            "key_findings": key_findings,
            "calculated_metrics": {
                "current_value": current_value,
                "previous_value": previous_value,
                "pct_change": pct_change,
            },
            "drivers": top_negative_drivers,
            "primary_results": primary_results,
            "chart": chart,
            "warnings": warnings,
        }

    breakdown_rows = query_results.get("dimension_metric_breakdown", [])
    if not breakdown_rows:
        raise ValueError("The analysis query returned no rows.")

    enriched_rows: list[dict[str, Any]] = []
    metric_values = [_to_float(row.get("metric_value")) or 0.0 for row in breakdown_rows]
    total_metric = round(sum(metric_values), 6)
    average_metric = round(total_metric / len(metric_values), 6) if metric_values else 0.0
    for row in breakdown_rows:
        metric_value = _to_float(row.get("metric_value")) or 0.0
        contribution_pct = round((metric_value / total_metric) * 100, 2) if total_metric else None
        difference_vs_average_pct = _safe_pct_change(metric_value, average_metric) if average_metric else None
        enriched_rows.append(
            {
                "dimension_value": str(row.get("dimension_value", "Unknown")),
                "metric_value": metric_value,
                "contribution_pct": contribution_pct,
                "difference_vs_average_pct": difference_vs_average_pct,
            }
        )

    enriched_rows = sorted(enriched_rows, key=lambda row: row["metric_value"], reverse=True)
    top_row = enriched_rows[0]
    bottom_row = enriched_rows[-1]
    key_findings = [
        f"Top performer: {top_row['dimension_value']} at {top_row['metric_value']}.",
        f"Bottom performer: {bottom_row['dimension_value']} at {bottom_row['metric_value']}.",
    ]

    calculated_metrics = {
        "average_value": average_metric,
        "total_value": total_metric,
        "top_value": top_row["metric_value"],
        "bottom_value": bottom_row["metric_value"],
    }

    drivers: list[dict[str, Any]] = []
    summary = "Performance analysis completed."
    if analysis_type == "contribution_breakdown":
        summary = (
            f"{top_row['dimension_value']} contributes the most to {metric_name.upper()} at {top_row['contribution_pct']}% of the returned total."
        )
        drivers = [
            {
                "dimension": "dimension",
                "value": row["dimension_value"],
                "current_value": row["metric_value"],
                "previous_value": None,
                "pct_change": None,
                "contribution_pct": row["contribution_pct"],
                "impact": None,
            }
            for row in enriched_rows[:5]
        ]
    elif analysis_type == "average_comparison":
        summary = (
            f"{top_row['dimension_value']} is the strongest result and sits above the returned average of {average_metric}."
        )
        key_findings.append(f"The returned average across the comparison set is {average_metric}.")
        drivers = [
            {
                "dimension": "dimension",
                "value": row["dimension_value"],
                "current_value": row["metric_value"],
                "previous_value": average_metric,
                "pct_change": row["difference_vs_average_pct"],
                "contribution_pct": row["contribution_pct"],
                "impact": None,
            }
            for row in enriched_rows[:5]
        ]
    else:
        summary = f"{top_row['dimension_value']} ranks highest for {metric_name.upper()} in the returned comparison set."
        drivers = [
            {
                "dimension": "dimension",
                "value": row["dimension_value"],
                "current_value": row["metric_value"],
                "previous_value": None,
                "pct_change": None,
                "contribution_pct": row["contribution_pct"],
                "impact": None,
            }
            for row in enriched_rows[:5]
        ]

    primary_results = enriched_rows[:10]
    chart_rows = primary_results
    if analysis_type == "ranking":
        chart_rows = [
            {
                "dimension_value": row["dimension_value"],
                "metric_value": row["metric_value"],
            }
            for row in primary_results
        ]
    elif analysis_type == "contribution_breakdown":
        chart_rows = [
            {
                "dimension_value": row["dimension_value"],
                "contribution_pct": row["contribution_pct"],
            }
            for row in primary_results
        ]
    elif analysis_type == "average_comparison":
        chart_rows = [
            {
                "dimension_value": row["dimension_value"],
                "difference_vs_average_pct": row["difference_vs_average_pct"],
            }
            for row in primary_results
        ]
    chart = choose_chart_spec(chart_rows, title=f"{metric_name.upper()} analysis")
    return {
        "summary": summary,
        "key_findings": key_findings,
        "calculated_metrics": calculated_metrics,
        "drivers": drivers,
        "primary_results": primary_results,
        "chart": chart,
        "warnings": warnings,
    }


def run_analytics_workflow(
    *,
    connection_id: str,
    database_url: str,
    schema_tables: list[dict[str, Any]],
    semantic_catalog: dict[str, Any],
    question: str,
) -> dict[str, Any]:
    plan = build_analysis_plan(question, schema_tables, semantic_catalog)
    query_results: dict[str, list[dict[str, Any]]] = {}
    supporting_queries: list[dict[str, Any]] = []
    warnings = list(plan.get("warnings", []))

    for query in plan["queries"]:
        try:
            _, rows, supporting = _execute_analysis_query(
                connection_id=connection_id,
                database_url=database_url,
                schema_tables=schema_tables,
                sql=query["sql"],
                cache_name=query["name"],
            )
            query_results[query["name"]] = rows
            supporting_queries.append(supporting)
        except ValueError as exc:
            if query.get("required", False):
                raise
            warnings.append(f"Supporting analysis query '{query['name']}' failed: {exc}")

    summarized = summarize_analysis(plan, query_results)
    summarized["warnings"] = warnings + summarized.get("warnings", [])
    summarized["analysis_type"] = plan["analysis_type"]
    summarized["metric_name"] = plan["metric_name"]
    summarized["supporting_queries"] = supporting_queries
    return summarized


def _root_cause_cache_key(
    *,
    question: str,
    metric_name: str,
    current_period: str,
    previous_period: str,
    period_grain: str,
) -> str:
    payload = json.dumps(
        {
            "question": question,
            "metric_name": metric_name,
            "current_period": current_period,
            "previous_period": previous_period,
            "period_grain": period_grain,
        },
        sort_keys=True,
    )
    return f"root-cause|{payload}"


def _diagnosis_confidence(
    *,
    negative_drivers: list[dict[str, Any]],
    positive_drivers: list[dict[str, Any]],
    supporting_queries: list[dict[str, Any]],
    warnings: list[str],
) -> str:
    score = 0
    if negative_drivers:
        score += 2
    if len(negative_drivers) >= 3:
        score += 1
    if positive_drivers:
        score += 1
    if len(supporting_queries) >= 3:
        score += 1
    if warnings:
        score -= 1
    if score >= 4:
        return "high"
    if score >= 2:
        return "medium"
    return "low"


def _weighted_contribution(
    overall_change: float | None,
    impact: float | None,
    previous_value: float | None,
) -> float | None:
    if impact is None or previous_value in (None, 0, 0.0):
        return None
    if overall_change in (None, 0, 0.0):
        return None
    return round((impact / previous_value) * 100, 2)


def _build_root_cause_narrative(
    *,
    metric_name: str,
    current_period_label: str,
    previous_period_label: str,
    pct_change: float | None,
    negative_drivers: list[dict[str, Any]],
    positive_drivers: list[dict[str, Any]],
    confidence: str,
) -> str:
    direction = "declined" if (pct_change or 0) < 0 else "increased"
    headline = f"{metric_name.upper()} {direction}"
    if pct_change is not None:
        headline = f"{headline} by {abs(pct_change)}% in {current_period_label} versus {previous_period_label}."
    else:
        headline = f"{headline} between {previous_period_label} and {current_period_label}."

    negative_parts = []
    for driver in negative_drivers[:3]:
        part = f"{driver['dimension']} {driver['value']}"
        if driver.get("pct_change") is not None:
            part += f" ({abs(driver['pct_change'])}% change)"
        negative_parts.append(part)

    positive_parts = []
    for driver in positive_drivers[:2]:
        part = f"{driver['dimension']} {driver['value']}"
        if driver.get("pct_change") is not None:
            part += f" ({abs(driver['pct_change'])}% improvement)"
        positive_parts.append(part)

    narrative = headline
    if negative_parts:
        narrative += " The strongest negative contributors appear to be " + ", ".join(negative_parts) + "."
    if positive_parts:
        narrative += " Offsetting support came from " + ", ".join(positive_parts) + "."
    narrative += f" Confidence in this diagnosis is {confidence} based on the available segmented evidence."
    return narrative


def run_root_cause_workflow(
    *,
    connection_id: str,
    database_url: str,
    schema_tables: list[dict[str, Any]],
    semantic_catalog: dict[str, Any],
    question: str,
    period_grain: str = "month",
    period_label: str = "",
    period_year: int | None = None,
) -> dict[str, Any]:
    schema_map = _schema_map(schema_tables)
    metric_name = _find_metric_name(question, semantic_catalog)
    metric_profile = semantic_catalog.get("metrics", {}).get(metric_name)
    if not metric_profile:
        raise ValueError("No supported metric could be resolved from the question.")

    date_column = _find_date_column(metric_profile["tables"][0], schema_map)
    if not date_column:
        raise ValueError("A date column is required for root-cause diagnosis but was not found.")

    current_period_start, previous_period_start, resolved_grain = parse_root_cause_period(
        question,
        period_grain=period_grain,
        period_label=period_label,
        period_year=period_year,
    )
    current_period_label = _period_comparison_label(current_period_start, resolved_grain if resolved_grain in {"month", "quarter", "year"} else "month")
    previous_period_label = _period_comparison_label(previous_period_start, resolved_grain if resolved_grain in {"month", "quarter", "year"} else "month")
    cache_key = _root_cause_cache_key(
        question=question,
        metric_name=metric_name,
        current_period=current_period_label,
        previous_period=previous_period_label,
        period_grain=resolved_grain,
    )
    cached_diagnosis = connection_store.get_cached_query_result(connection_id, cache_key)
    if cached_diagnosis is not None:
        cached_copy = dict(cached_diagnosis)
        cached_copy["cache_hit"] = True
        return cached_copy

    fact_table = metric_profile["tables"][0]
    metric_expr = metric_profile["formula"]
    dimensions = _find_dimension_configs(fact_table, schema_map, semantic_catalog)
    warnings: list[str] = []
    requested_dimension_tokens = {
        "advertiser": any(token in question.lower() for token in ["advertiser", "brand"]),
        "device": "device" in question.lower(),
        "category": "category" in question.lower(),
        "geography": any(token in question.lower() for token in ["geo", "geography", "country", "region"]),
        "placement": "placement" in question.lower(),
        "audience_segment": any(token in question.lower() for token in ["audience", "segment"]),
    }
    for token_name, requested in requested_dimension_tokens.items():
        if requested and not any(token_name in dimension["label"] for dimension in dimensions):
            warnings.append(f"The scanned schema does not expose a '{token_name}' dimension for this diagnosis.")

    query_specs = [
        {
            "name": "root_cause_period_comparison",
            "sql": _build_total_period_sql(
                fact_table,
                date_column,
                metric_expr,
                current_period_start,
                previous_period_start,
            ),
            "required": True,
        }
    ]
    selected_dimensions = dimensions[:6]
    for dimension in selected_dimensions:
        query_specs.append(
            {
                "name": f"root_cause_{dimension['label']}",
                "sql": _build_segment_period_detail_sql(
                    fact_table,
                    date_column,
                    metric_expr,
                    dimension,
                    current_period_start,
                    previous_period_start,
                    resolved_grain if resolved_grain in {"month", "quarter", "year"} else "month",
                ),
                "required": False,
                "dimension": dimension["label"],
            }
        )

    query_results: dict[str, list[dict[str, Any]]] = {}
    supporting_queries: list[dict[str, Any]] = []
    for query in query_specs:
        try:
            _, rows, supporting = _execute_analysis_query(
                connection_id=connection_id,
                database_url=database_url,
                schema_tables=schema_tables,
                sql=query["sql"],
                cache_name=query["name"],
            )
            query_results[query["name"]] = rows
            supporting_queries.append(supporting)
        except ValueError as exc:
            if query.get("required", False):
                raise
            warnings.append(f"Supporting diagnosis query '{query['name']}' failed: {exc}")

    overall_rows = query_results.get("root_cause_period_comparison", [])
    if not overall_rows:
        raise ValueError("The requested period comparison returned no rows.")

    overall = overall_rows[0]
    current_value = _to_float(overall.get("current_value"))
    previous_value = _to_float(overall.get("previous_value"))
    pct_change = _safe_pct_change(current_value, previous_value)

    driver_rows: list[dict[str, Any]] = []
    for query in query_specs[1:]:
        rows = query_results.get(query["name"], [])
        for row in rows:
            row_current = _to_float(row.get("current_value"))
            row_previous = _to_float(row.get("previous_value"))
            impact = None
            if row_current is not None and row_previous is not None:
                impact = round(row_current - row_previous, 6)
            row_pct = _safe_pct_change(row_current, row_previous)
            driver_rows.append(
                {
                    "dimension": query.get("dimension", "dimension"),
                    "value": str(row.get("dimension_value", "Unknown")),
                    "current_value": row_current,
                    "previous_value": row_previous,
                    "pct_change": row_pct,
                    "contribution_pct": None,
                    "impact": impact,
                    "weighted_contribution_pct": _weighted_contribution(current_value, impact, previous_value),
                }
            )

    negative_drivers = sorted(
        [row for row in driver_rows if row["impact"] is not None and row["impact"] < 0],
        key=lambda row: row["impact"],
    )
    positive_drivers = sorted(
        [row for row in driver_rows if row["impact"] is not None and row["impact"] > 0],
        key=lambda row: row["impact"],
        reverse=True,
    )

    total_negative_impact = abs(sum(row["impact"] for row in negative_drivers if row["impact"] is not None))
    total_positive_impact = abs(sum(row["impact"] for row in positive_drivers if row["impact"] is not None))
    top_negative_drivers: list[dict[str, Any]] = []
    for row in negative_drivers[:5]:
        contribution_pct = None
        if total_negative_impact > 0 and row["impact"] is not None:
            contribution_pct = round((abs(row["impact"]) / total_negative_impact) * 100, 2)
        top_negative_drivers.append({**row, "contribution_pct": contribution_pct})

    top_positive_drivers: list[dict[str, Any]] = []
    for row in positive_drivers[:3]:
        contribution_pct = None
        if total_positive_impact > 0 and row["impact"] is not None:
            contribution_pct = round((abs(row["impact"]) / total_positive_impact) * 100, 2)
        top_positive_drivers.append({**row, "contribution_pct": contribution_pct})

    drilldowns: list[dict[str, Any]] = []
    if metric_name == "ctr" and top_negative_drivers:
        top_parent = top_negative_drivers[0]
        child_dimensions = [dimension for dimension in selected_dimensions if dimension["label"] != top_parent["dimension"]]
        for child_dimension in child_dimensions[:2]:
            parent_dimension = next(
                (dimension for dimension in selected_dimensions if dimension["label"] == top_parent["dimension"]),
                None,
            )
            if parent_dimension is None:
                continue
            try:
                _, drill_rows, supporting = _execute_analysis_query(
                    connection_id=connection_id,
                    database_url=database_url,
                    schema_tables=schema_tables,
                    sql=_build_ctr_drilldown_sql(
                        fact_table,
                        date_column,
                        parent_dimension,
                        top_parent["value"],
                        child_dimension,
                        current_period_start,
                        previous_period_start,
                        resolved_grain if resolved_grain in {"month", "quarter", "year"} else "month",
                    ),
                    cache_name=f"root_cause_drilldown_{top_parent['dimension']}_{child_dimension['label']}",
                )
                supporting_queries.append(supporting)
            except ValueError as exc:
                warnings.append(f"Drill-down query for {child_dimension['label']} failed: {exc}")
                continue
            for row in drill_rows[:3]:
                drill_current = _to_float(row.get("current_value"))
                drill_previous = _to_float(row.get("previous_value"))
                drilldowns.append(
                    {
                        "parent_dimension": top_parent["dimension"],
                        "parent_value": top_parent["value"],
                        "child_dimension": str(row.get("child_dimension_value", "Unknown")),
                        "current_value": drill_current,
                        "previous_value": drill_previous,
                        "pct_change": _safe_pct_change(drill_current, drill_previous),
                        "impact": round((drill_current or 0.0) - (drill_previous or 0.0), 6),
                    }
                )

    confidence = _diagnosis_confidence(
        negative_drivers=top_negative_drivers,
        positive_drivers=top_positive_drivers,
        supporting_queries=supporting_queries,
        warnings=warnings,
    )

    key_findings: list[str] = []
    if pct_change is not None:
        key_findings.append(
            f"{metric_name.upper()} changed from {previous_value} to {current_value}, a {pct_change}% move."
        )
    for driver in top_negative_drivers[:3]:
        weighted_text = ""
        if driver.get("weighted_contribution_pct") is not None:
            weighted_text = f", weighted contribution {driver['weighted_contribution_pct']}%"
        key_findings.append(
            f"{driver['dimension']} = {driver['value']} moved from {driver['previous_value']} to {driver['current_value']}{weighted_text}."
        )
    for driver in top_positive_drivers[:2]:
        key_findings.append(
            f"Offsetting support came from {driver['dimension']} = {driver['value']} with an impact of {driver['impact']}."
        )
    for drilldown in drilldowns[:2]:
        key_findings.append(
            f"Within {drilldown['parent_dimension']} = {drilldown['parent_value']}, {drilldown['child_dimension']} moved from {drilldown['previous_value']} to {drilldown['current_value']}."
        )

    narrative = _build_root_cause_narrative(
        metric_name=metric_name,
        current_period_label=current_period_label,
        previous_period_label=previous_period_label,
        pct_change=pct_change,
        negative_drivers=top_negative_drivers,
        positive_drivers=top_positive_drivers,
        confidence=confidence,
    )

    summary = narrative
    primary_results = [
        {
            "dimension_value": driver["value"],
            "impact": driver["impact"],
            "contribution_pct": driver["contribution_pct"],
            "weighted_contribution_pct": driver["weighted_contribution_pct"],
        }
        for driver in top_negative_drivers
    ]
    chart = choose_chart_spec(primary_results, title=f"{metric_name.upper()} root-cause drivers")

    result = {
        "analysis_type": "root_cause_diagnosis",
        "metric_name": metric_name,
        "period_grain": resolved_grain,
        "requested_period_label": period_label or question,
        "current_period": current_period_label,
        "previous_period": previous_period_label,
        "summary": summary,
        "narrative": narrative,
        "key_findings": key_findings,
        "calculated_metrics": {
            "current_value": current_value,
            "previous_value": previous_value,
            "pct_change": pct_change,
        },
        "drivers": top_negative_drivers,
        "positive_drivers": top_positive_drivers,
        "drilldowns": drilldowns,
        "supporting_queries": supporting_queries,
        "primary_results": primary_results,
        "chart": chart,
        "confidence": confidence,
        "cache_hit": False,
        "warnings": warnings,
    }
    connection_store.set_cached_query_result(
        connection_id,
        cache_key,
        result,
        max_cache_size=settings.query_cache_size,
    )
    return result
