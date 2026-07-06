from datetime import date, datetime
from decimal import Decimal
from typing import Any


MAX_CHART_POINTS = 20
DATE_COLUMN_TOKENS = ("date", "time", "day", "week", "month", "year", "created_at", "updated_at")
PERCENT_COLUMN_TOKENS = ("ctr", "rate", "ratio", "percent", "share")
CURRENCY_COLUMN_TOKENS = ("spend", "revenue", "cost", "budget", "sales")


def _is_numeric(value: Any) -> bool:
    return isinstance(value, (int, float, Decimal)) and not isinstance(value, bool)


def _is_date_like(value: Any) -> bool:
    return isinstance(value, (date, datetime)) or (
        isinstance(value, str) and any(token in value for token in ["-", "/", "T", ":"])
    )


def _looks_like_date_column(column_name: str) -> bool:
    lowered = column_name.lower()
    return any(token in lowered for token in DATE_COLUMN_TOKENS)


def _is_identifier_column(column_name: str) -> bool:
    lowered = column_name.lower()
    return lowered == "id" or lowered.endswith("_id") or lowered.endswith("key")


def _format_hint(column_name: str) -> str:
    lowered = column_name.lower()
    if any(token in lowered for token in PERCENT_COLUMN_TOKENS):
        return "percent"
    if any(token in lowered for token in CURRENCY_COLUMN_TOKENS):
        return "currency"
    return "number"


def _build_title(chart_type: str, x_axis: str, y_axis: str, series: list[str] | None = None) -> str:
    if chart_type == "kpi":
        return y_axis.replace("_", " ").title() or "KPI"
    if chart_type in {"multi_line", "grouped_bar"} and series:
        return f"{y_axis.replace('_', ' ').title()} by {x_axis.replace('_', ' ').title()} and {series[0].replace('_', ' ').title()}"
    if x_axis and y_axis:
        return f"{y_axis.replace('_', ' ').title()} by {x_axis.replace('_', ' ').title()}"
    return "Query Result Visualization"


def _sort_rows(rows: list[dict[str, Any]], column: str, descending: bool) -> list[dict[str, Any]]:
    return sorted(rows, key=lambda row: row.get(column), reverse=descending)


def _truncate_rows(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
    if len(rows) <= MAX_CHART_POINTS:
        return rows, False
    return rows[:MAX_CHART_POINTS], True


def _get_numeric_columns(rows: list[dict[str, Any]], columns: list[str]) -> list[str]:
    return [column for column in columns if all(_is_numeric(row.get(column)) for row in rows if row.get(column) is not None)]


def _get_date_columns(rows: list[dict[str, Any]], columns: list[str]) -> list[str]:
    detected: list[str] = []
    for column in columns:
        if _looks_like_date_column(column):
            detected.append(column)
            continue
        if all(_is_date_like(row.get(column)) for row in rows if row.get(column) is not None):
            detected.append(column)
    return detected


def choose_chart_spec(results: list[dict[str, Any]], title: str = "") -> dict[str, Any]:
    base_table = {
        "type": "table",
        "x_axis": "",
        "y_axis": "",
        "series": [],
        "series_column": "",
        "value_columns": [],
        "title": title or "Query Result",
        "subtitle": "",
        "reason": "The result shape does not map cleanly to a simple chart rule, so table view is the safest fallback.",
        "orientation": "vertical",
        "point_limit_applied": False,
        "sort_applied": "",
        "format_hint": "",
        "warnings": [],
        "render_config": {},
    }

    if not results:
        base_table["reason"] = "No rows were returned, so a table view is the safest fallback."
        return base_table

    first_row = results[0]
    columns = list(first_row.keys())
    if not columns:
        base_table["reason"] = "The result shape is empty, so a table view is the safest fallback."
        return base_table

    numeric_columns = _get_numeric_columns(results, columns)
    date_columns = _get_date_columns(results, columns)
    category_columns = [column for column in columns if column not in numeric_columns and column not in date_columns]
    identifier_columns = [column for column in numeric_columns if _is_identifier_column(column)]

    if len(results) == 1 and numeric_columns:
        primary_metric = numeric_columns[0]
        secondary_metric = numeric_columns[1] if len(numeric_columns) > 1 else ""
        subtitle = ""
        if secondary_metric:
            subtitle = f"Also returned {secondary_metric.replace('_', ' ')} for quick comparison."
        return {
            "type": "kpi",
            "x_axis": "",
            "y_axis": primary_metric,
            "series": [primary_metric],
            "series_column": "",
            "value_columns": numeric_columns,
            "title": title or _build_title("kpi", "", primary_metric),
            "subtitle": subtitle,
            "reason": "The result has a single row with one main numeric metric, so a KPI card is the best fit.",
            "orientation": "vertical",
            "point_limit_applied": False,
            "sort_applied": "",
            "format_hint": _format_hint(primary_metric),
            "warnings": [],
            "render_config": {"card_style": "single_metric"},
        }

    if date_columns and category_columns and numeric_columns:
        x_axis = date_columns[0]
        series_column = category_columns[0]
        y_axis = numeric_columns[0]
        sorted_rows = _sort_rows(results, x_axis, descending=False)
        truncated_rows, point_limit_applied = _truncate_rows(sorted_rows)
        warnings = []
        if point_limit_applied:
            warnings.append(f"Chart points were limited to the first {MAX_CHART_POINTS} rows after chronological sorting.")
        return {
            "type": "multi_line",
            "x_axis": x_axis,
            "y_axis": y_axis,
            "series": [series_column],
            "series_column": series_column,
            "value_columns": [y_axis],
            "title": title or _build_title("multi_line", x_axis, y_axis, [series_column]),
            "subtitle": "",
            "reason": "The result contains a date column, a category series, and a numeric metric, so a multi-line chart best shows segmented trends.",
            "orientation": "vertical",
            "point_limit_applied": point_limit_applied,
            "sort_applied": f"{x_axis}:ascending",
            "format_hint": _format_hint(y_axis),
            "warnings": warnings,
            "render_config": {"rows": truncated_rows},
        }

    if date_columns and numeric_columns:
        x_axis = date_columns[0]
        y_axis = numeric_columns[0]
        sorted_rows = _sort_rows(results, x_axis, descending=False)
        truncated_rows, point_limit_applied = _truncate_rows(sorted_rows)
        warnings = []
        if point_limit_applied:
            warnings.append(f"Chart points were limited to the first {MAX_CHART_POINTS} rows after chronological sorting.")
        return {
            "type": "line",
            "x_axis": x_axis,
            "y_axis": y_axis,
            "series": [y_axis],
            "series_column": "",
            "value_columns": [y_axis],
            "title": title or _build_title("line", x_axis, y_axis),
            "subtitle": "",
            "reason": "The result contains a date column and a numeric metric, so a line chart best shows the trend.",
            "orientation": "vertical",
            "point_limit_applied": point_limit_applied,
            "sort_applied": f"{x_axis}:ascending",
            "format_hint": _format_hint(y_axis),
            "warnings": warnings,
            "render_config": {"rows": truncated_rows},
        }

    if category_columns and len(numeric_columns) >= 2:
        x_axis = category_columns[0]
        value_columns = numeric_columns[:2]
        sorted_rows = _sort_rows(results, value_columns[0], descending=True)
        truncated_rows, point_limit_applied = _truncate_rows(sorted_rows)
        longest_label = max(len(str(row.get(x_axis, ""))) for row in truncated_rows)
        warnings = []
        if point_limit_applied:
            warnings.append(f"Chart categories were limited to the top {MAX_CHART_POINTS} rows by {value_columns[0]}.")
        return {
            "type": "grouped_bar",
            "x_axis": x_axis,
            "y_axis": value_columns[0],
            "series": value_columns,
            "series_column": "",
            "value_columns": value_columns,
            "title": title or _build_title("grouped_bar", x_axis, value_columns[0], value_columns),
            "subtitle": "",
            "reason": "The result contains a category column and multiple numeric metrics, so grouped bars best compare those measures side by side.",
            "orientation": "horizontal" if longest_label > 18 else "vertical",
            "point_limit_applied": point_limit_applied,
            "sort_applied": f"{value_columns[0]}:descending",
            "format_hint": _format_hint(value_columns[0]),
            "warnings": warnings,
            "render_config": {"rows": truncated_rows},
        }

    if category_columns and numeric_columns:
        x_axis = category_columns[0]
        y_axis = next((column for column in numeric_columns if column != x_axis), numeric_columns[0])
        sorted_rows = _sort_rows(results, y_axis, descending=True)
        truncated_rows, point_limit_applied = _truncate_rows(sorted_rows)
        longest_label = max(len(str(row.get(x_axis, ""))) for row in truncated_rows)
        warnings = []
        if point_limit_applied:
            warnings.append(f"Chart categories were limited to the top {MAX_CHART_POINTS} rows by {y_axis}.")
        return {
            "type": "bar",
            "x_axis": x_axis,
            "y_axis": y_axis,
            "series": [y_axis],
            "series_column": "",
            "value_columns": [y_axis],
            "title": title or _build_title("bar", x_axis, y_axis),
            "subtitle": "",
            "reason": "The result contains a category column and a numeric metric, so a bar chart is the clearest comparison.",
            "orientation": "horizontal" if longest_label > 18 else "vertical",
            "point_limit_applied": point_limit_applied,
            "sort_applied": f"{y_axis}:descending",
            "format_hint": _format_hint(y_axis),
            "warnings": warnings,
            "render_config": {"rows": truncated_rows},
        }

    if identifier_columns and len(numeric_columns) >= 2:
        x_axis = identifier_columns[0]
        y_axis = next((column for column in numeric_columns if column != x_axis), numeric_columns[0])
        sorted_rows = _sort_rows(results, y_axis, descending=True)
        truncated_rows, point_limit_applied = _truncate_rows(sorted_rows)
        warnings = []
        if point_limit_applied:
            warnings.append(f"Chart categories were limited to the top {MAX_CHART_POINTS} identifier rows by {y_axis}.")
        return {
            "type": "bar",
            "x_axis": x_axis,
            "y_axis": y_axis,
            "series": [y_axis],
            "series_column": "",
            "value_columns": [y_axis],
            "title": title or _build_title("bar", x_axis, y_axis),
            "subtitle": "",
            "reason": "The result pairs an identifier column with a numeric metric, so a bar chart is a better comparison than a scatter plot.",
            "orientation": "vertical",
            "point_limit_applied": point_limit_applied,
            "sort_applied": f"{y_axis}:descending",
            "format_hint": _format_hint(y_axis),
            "warnings": warnings,
            "render_config": {"rows": truncated_rows},
        }

    if len(numeric_columns) >= 2:
        x_axis = numeric_columns[0]
        y_axis = numeric_columns[1]
        truncated_rows, point_limit_applied = _truncate_rows(results)
        warnings = ["Scatter plot is a best-effort view of two numeric measures."]
        if point_limit_applied:
            warnings.append(f"Scatter points were limited to the first {MAX_CHART_POINTS} rows.")
        return {
            "type": "scatter",
            "x_axis": x_axis,
            "y_axis": y_axis,
            "series": [x_axis, y_axis],
            "series_column": "",
            "value_columns": [x_axis, y_axis],
            "title": title or _build_title("scatter", x_axis, y_axis),
            "subtitle": "",
            "reason": "The result contains two numeric columns, so a scatter plot best shows their relationship.",
            "orientation": "vertical",
            "point_limit_applied": point_limit_applied,
            "sort_applied": "",
            "format_hint": _format_hint(y_axis),
            "warnings": warnings,
            "render_config": {"rows": truncated_rows},
        }

    return base_table
