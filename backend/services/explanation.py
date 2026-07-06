import hashlib
import json
from statistics import mean
from typing import Any

from backend.services.model import generate_local_model_response, parse_json_response


MAX_EXPLANATION_ROWS = 5


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def detect_analysis_type(results: list[dict[str, Any]], chart_type: str) -> str:
    if not results:
        return "empty"
    if chart_type == "line":
        return "trend"
    if chart_type == "bar":
        return "ranking"
    if len(results) == 1:
        return "single_value"
    if len(results) >= 2 and len(results[0]) >= 2:
        first_row = results[0]
        values = list(first_row.values())
        if isinstance(values[0], str) and _is_number(values[1]):
            return "comparison"
    return "table_summary"


def summarize_numeric_column(column_name: str, numeric_values: list[float]) -> dict[str, Any]:
    stats: dict[str, Any] = {
        "min": min(numeric_values),
        "max": max(numeric_values),
        "average": round(mean(numeric_values), 6),
    }

    average_value = stats["average"]
    max_value = stats["max"]
    min_value = stats["min"]

    if average_value not in (0, 0.0):
        stats["max_vs_average_pct"] = round(((max_value - average_value) / average_value) * 100, 2)
        stats["min_vs_average_pct"] = round(((min_value - average_value) / average_value) * 100, 2)

    stats["spread"] = round(max_value - min_value, 6)
    stats["column_name"] = column_name
    return stats


def build_result_statistics(results: list[dict[str, Any]], chart_type: str) -> dict[str, Any]:
    if not results:
        return {"row_count": 0, "columns": [], "numeric_columns": {}, "analysis_type": "empty"}

    columns = list(results[0].keys())
    numeric_columns: dict[str, dict[str, Any]] = {}

    for column in columns:
        numeric_values = [float(row[column]) for row in results if column in row and _is_number(row[column])]
        if not numeric_values:
            continue
        numeric_columns[column] = summarize_numeric_column(column, numeric_values)

    statistics: dict[str, Any] = {
        "row_count": len(results),
        "columns": columns,
        "numeric_columns": numeric_columns,
        "analysis_type": detect_analysis_type(results, chart_type),
    }

    if len(columns) >= 2 and numeric_columns:
        dimension_key = columns[0]
        first_numeric_column = next(iter(numeric_columns))
        comparable_rows = [row for row in results if _is_number(row.get(first_numeric_column))]
        if comparable_rows:
            top_row = max(comparable_rows, key=lambda row: float(row[first_numeric_column]))
            bottom_row = min(comparable_rows, key=lambda row: float(row[first_numeric_column]))
            statistics["top_row"] = {
                "dimension": top_row.get(dimension_key),
                "metric": first_numeric_column,
                "value": top_row.get(first_numeric_column),
            }
            statistics["bottom_row"] = {
                "dimension": bottom_row.get(dimension_key),
                "metric": first_numeric_column,
                "value": bottom_row.get(first_numeric_column),
            }

            average_value = numeric_columns[first_numeric_column]["average"]
            if average_value not in (0, 0.0):
                statistics["top_vs_average_pct"] = round(
                    ((float(top_row[first_numeric_column]) - average_value) / average_value) * 100,
                    2,
                )

            if statistics["analysis_type"] == "trend" and len(comparable_rows) >= 2:
                start_value = float(comparable_rows[0][first_numeric_column])
                end_value = float(comparable_rows[-1][first_numeric_column])
                trend_direction = "flat"
                if end_value > start_value:
                    trend_direction = "up"
                elif end_value < start_value:
                    trend_direction = "down"
                statistics["trend"] = {
                    "metric": first_numeric_column,
                    "start_value": start_value,
                    "end_value": end_value,
                    "direction": trend_direction,
                }

    return statistics


def determine_confidence(results: list[dict[str, Any]], statistics: dict[str, Any]) -> tuple[str, list[str]]:
    reasons: list[str] = []
    row_count = statistics.get("row_count", 0)
    if row_count == 0:
        reasons.append("The query returned no rows, so the explanation has limited evidence.")
    elif row_count < 3:
        reasons.append("The result sample is very small, so findings should be treated cautiously.")

    if not statistics.get("numeric_columns"):
        reasons.append("The result does not contain enough numeric columns for stronger analytical comparisons.")

    confidence = "high"
    if len(reasons) >= 2:
        confidence = "low"
    elif reasons:
        confidence = "medium"
    return confidence, reasons


def build_template_insights(
    *,
    question: str,
    results: list[dict[str, Any]],
    statistics: dict[str, Any],
    matched_metrics: list[str],
) -> dict[str, Any]:
    analysis_type = statistics.get("analysis_type", "table_summary")
    row_count = statistics.get("row_count", 0)
    top_row = statistics.get("top_row")
    trend = statistics.get("trend")
    metric_name = matched_metrics[0] if matched_metrics else ""

    summary = "The query executed successfully."
    key_findings: list[str] = []
    next_question = ""

    if analysis_type in {"ranking", "comparison"} and top_row:
        summary = (
            f"{top_row['dimension']} leads {top_row['metric']} at {top_row['value']} "
            f"across {row_count} returned rows."
        )
        if "top_vs_average_pct" in statistics:
            key_findings.append(
                f"The top result is {statistics['top_vs_average_pct']}% above the returned average for {top_row['metric']}."
            )
        bottom_row = statistics.get("bottom_row")
        if bottom_row:
            key_findings.append(
                f"The spread from top to bottom runs from {top_row['value']} down to {bottom_row['value']}."
            )
        next_question = f"What changed for {top_row['dimension']} compared with the lower-performing results?"
    elif analysis_type == "trend" and trend:
        summary = (
            f"{trend['metric']} trends {trend['direction']} over the returned period, "
            f"moving from {trend['start_value']} to {trend['end_value']}."
        )
        key_findings.append(
            f"The returned trend spans {row_count} rows and ends at {trend['end_value']}."
        )
        next_question = f"What factors may explain the {trend['direction']}ward movement in {trend['metric']}?"
    elif analysis_type == "single_value" and results:
        summary = f"The query returned a single-row answer for the question: {question}"
        next_question = f"How does this result compare across time or segments for {metric_name or 'the same metric'}?"
    elif row_count == 0:
        summary = "The query returned no rows for the requested question."
        next_question = "Should we widen the date range or remove a filter to find matching data?"
    else:
        summary = f"The query returned {row_count} rows across {len(statistics.get('columns', []))} columns."
        next_question = f"What should we break down next to better answer: {question}?"

    return {
        "business_summary": summary,
        "key_findings": key_findings,
        "next_recommended_question": next_question,
    }


def build_explanation_prompt(
    *,
    question: str,
    sql: str,
    results: list[dict[str, Any]],
    statistics: dict[str, Any],
    semantic_catalog: dict[str, Any],
    matched_metrics: list[str],
    chart_type: str,
    template_insights: dict[str, Any],
    confidence: str,
    confidence_reasons: list[str],
) -> str:
    sample_rows = results[:MAX_EXPLANATION_ROWS]
    metric_context = {
        metric_name: semantic_catalog.get("metrics", {}).get(metric_name, {})
        for metric_name in matched_metrics
    }

    payload = {
        "role": "You are an enterprise analytics result analyst.",
        "goal": "Explain the query result like a business analyst using only the supplied evidence.",
        "rules": [
            "Base every statement on the provided results, SQL, statistics, metric definitions, and template insights.",
            "Do not claim certainty for causes. Use cautious language such as may, could, or suggests.",
            "If confidence is medium or low, say so directly without overstating the evidence.",
            "Use the chart type and analysis type to shape the narrative naturally.",
            "Possible reasons must remain hypotheses unless the evidence directly proves them.",
            "Keep the business summary concise and specific.",
            "Return valid JSON only.",
        ],
        "output_json": {
            "business_summary": "",
            "key_findings": [],
            "possible_reasons": [],
            "next_recommended_question": "",
        },
        "question": question,
        "sql": sql,
        "chart_type": chart_type,
        "analysis_type": statistics.get("analysis_type", "table_summary"),
        "confidence": confidence,
        "confidence_reasons": confidence_reasons,
        "columns": statistics.get("columns", []),
        "row_count": statistics.get("row_count", 0),
        "numeric_statistics": statistics.get("numeric_columns", {}),
        "template_insights": template_insights,
        "result_sample": sample_rows,
        "matched_metric_definitions": metric_context,
    }
    return json.dumps(payload, indent=2)


def normalize_explanation_payload(
    model_payload: dict[str, Any],
    *,
    fallback_summary: str,
    fallback_key_findings: list[str],
    fallback_next_question: str,
) -> dict[str, Any]:
    key_findings = model_payload.get("key_findings", [])
    if not isinstance(key_findings, list):
        key_findings = []

    possible_reasons = model_payload.get("possible_reasons", [])
    if not isinstance(possible_reasons, list):
        possible_reasons = []

    business_summary = str(model_payload.get("business_summary", "")).strip() or fallback_summary
    next_recommended_question = (
        str(model_payload.get("next_recommended_question", "")).strip() or fallback_next_question
    )

    normalized_key_findings = [str(item).strip() for item in key_findings if str(item).strip()]
    if not normalized_key_findings:
        normalized_key_findings = fallback_key_findings

    return {
        "business_summary": business_summary,
        "key_findings": normalized_key_findings,
        "possible_reasons": [str(item).strip() for item in possible_reasons if str(item).strip()],
        "next_recommended_question": next_recommended_question,
    }


def build_explanation_cache_key(
    *,
    question: str,
    sql: str,
    results: list[dict[str, Any]],
    chart_type: str,
) -> str:
    payload = json.dumps(
        {
            "question": question,
            "sql": sql,
            "results": results[:MAX_EXPLANATION_ROWS],
            "chart_type": chart_type,
        },
        sort_keys=True,
        default=str,
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()
    return f"explanation|{digest[:24]}"


def generate_result_explanation(
    *,
    base_url: str,
    model: str,
    question: str,
    sql: str,
    results: list[dict[str, Any]],
    semantic_catalog: dict[str, Any],
    matched_metrics: list[str],
    chart_type: str,
) -> tuple[dict[str, Any], list[str]]:
    statistics = build_result_statistics(results, chart_type)
    confidence, confidence_reasons = determine_confidence(results, statistics)
    template_insights = build_template_insights(
        question=question,
        results=results,
        statistics=statistics,
        matched_metrics=matched_metrics,
    )
    warnings: list[str] = []

    prompt = build_explanation_prompt(
        question=question,
        sql=sql,
        results=results,
        statistics=statistics,
        semantic_catalog=semantic_catalog,
        matched_metrics=matched_metrics,
        chart_type=chart_type,
        template_insights=template_insights,
        confidence=confidence,
        confidence_reasons=confidence_reasons,
    )

    ok, model_response = generate_local_model_response(
        base_url=base_url,
        model=model,
        prompt=prompt,
    )
    if not ok:
        warnings.append(model_response)
        return (
            {
                "business_summary": template_insights["business_summary"],
                "key_findings": template_insights["key_findings"],
                "possible_reasons": confidence_reasons,
                "next_recommended_question": template_insights["next_recommended_question"],
                "sample_size": min(len(results), MAX_EXPLANATION_ROWS),
                "statistics": statistics,
                "analysis_type": statistics.get("analysis_type", "table_summary"),
                "confidence": confidence,
                "cache_hit": False,
            },
            warnings,
        )

    parsed_ok, parsed_payload = parse_json_response(model_response)
    if not parsed_ok:
        warnings.append(parsed_payload["error"])
        normalized = normalize_explanation_payload(
            {},
            fallback_summary=template_insights["business_summary"],
            fallback_key_findings=template_insights["key_findings"],
            fallback_next_question=template_insights["next_recommended_question"],
        )
    else:
        normalized = normalize_explanation_payload(
            parsed_payload,
            fallback_summary=template_insights["business_summary"],
            fallback_key_findings=template_insights["key_findings"],
            fallback_next_question=template_insights["next_recommended_question"],
        )

    if confidence_reasons:
        normalized["possible_reasons"] = normalized["possible_reasons"] + confidence_reasons

    normalized["sample_size"] = min(len(results), MAX_EXPLANATION_ROWS)
    normalized["statistics"] = statistics
    normalized["analysis_type"] = statistics.get("analysis_type", "table_summary")
    normalized["confidence"] = confidence
    normalized["cache_hit"] = False
    return normalized, warnings
