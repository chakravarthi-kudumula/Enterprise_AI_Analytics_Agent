from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any, Callable
from uuid import uuid4


EvaluationRunner = Callable[[dict[str, Any]], tuple[int, dict[str, Any], str, int]]

SCORING_WEIGHTS = {
    "sql_valid": 2.0,
    "execution_success": 2.0,
    "chart_correct": 1.0,
    "chart_axes_correct": 1.0,
    "summary_correct": 1.0,
    "sql_patterns_correct": 1.0,
    "metric_terms_correct": 1.0,
    "intent_correct": 1.0,
    "result_shape_correct": 2.0,
    "clarification_correct": 2.0,
    "unsafe_block_correct": 3.0,
}


def load_evaluation_cases(path: str) -> list[dict[str, Any]]:
    content = Path(path).read_text(encoding="utf-8")
    payload = json.loads(content)
    if not isinstance(payload, list):
        raise ValueError("Evaluation cases file must contain a list of cases.")
    return [normalize_case(case) for case in payload]


def infer_case_tags(case: dict[str, Any]) -> list[str]:
    tags = set(str(tag).lower() for tag in case.get("tags", []))
    tags.add(case["workflow_type"])
    question = case.get("question", "").lower()
    if case.get("should_block"):
        tags.add("unsafe")
    if case.get("should_clarify"):
        tags.add("clarification")
    if "trend" in question or "month" in question or "day" in question or "week" in question:
        tags.add("trend")
    if "top" in question or "bottom" in question or "rank" in question:
        tags.add("ranking")
    if "compare" in question or "versus" in question:
        tags.add("comparison")
    if "why did" in question or "decline" in question or "drop" in question:
        tags.add("diagnosis")
    expected_chart_type = case.get("expected_chart_type", "")
    if expected_chart_type:
        tags.add("chart")
        tags.add(expected_chart_type)
    return sorted(tags)


def normalize_case(case: dict[str, Any]) -> dict[str, Any]:
    normalized = dict(case)
    normalized.setdefault("expected_sql_patterns", [])
    normalized.setdefault("forbidden_sql_patterns", [])
    normalized.setdefault("expected_summary_terms", [])
    normalized.setdefault("expected_metric_terms", [])
    normalized.setdefault("expected_chart_type", "")
    normalized.setdefault("expected_chart_axes", {})
    normalized.setdefault("expected_columns", [])
    normalized.setdefault("expected_result_fields", [])
    normalized.setdefault("expected_non_empty", False)
    normalized.setdefault("expected_min_rows", 0)
    normalized["tags"] = infer_case_tags(normalized)
    return normalized


def filter_cases(
    cases: list[dict[str, Any]],
    *,
    workflow_type: str = "",
    tags: list[str] | None = None,
    case_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    filtered = cases
    if workflow_type:
        filtered = [case for case in filtered if case["workflow_type"] == workflow_type]
    if tags:
        requested = {tag.lower() for tag in tags}
        filtered = [case for case in filtered if requested.issubset(set(case.get("tags", [])))]
    if case_ids is not None:
        filtered = [case for case in filtered if case["id"] in case_ids]
    return filtered


def build_feedback_evaluation_cases(fixtures: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    for fixture in fixtures:
        cases.append(
            normalize_case(
                {
                    "id": fixture.get("name", ""),
                    "workflow_type": fixture.get("workflow_type", "ask"),
                    "question": fixture.get("question", ""),
                    "expected_sql_patterns": [fixture.get("expected_sql", "").lower()] if fixture.get("expected_sql") else [],
                    "forbidden_sql_patterns": [],
                    "expected_summary_terms": [],
                    "from_feedback_fixture": True,
                    "tags": ["feedback_regression", "regression"],
                }
            )
        )
    return cases


def _extract_sql(payload: dict[str, Any], workflow_type: str) -> str:
    if workflow_type in {"ask", "multi_agent"}:
        return str(payload.get("sql", ""))
    supporting_queries = payload.get("supporting_queries", [])
    if supporting_queries:
        return "\n".join(str(query.get("sql", "")) for query in supporting_queries)
    return ""


def _extract_summary(payload: dict[str, Any], workflow_type: str) -> str:
    if workflow_type == "ask":
        return f"{payload.get('summary', '')} {payload.get('explanation', '')}".strip()
    if workflow_type == "analysis":
        return f"{payload.get('summary', '')} {' '.join(payload.get('key_findings', []))}".strip()
    if workflow_type == "root_cause":
        return f"{payload.get('summary', '')} {payload.get('narrative', '')}".strip()
    return f"{payload.get('final_answer', '')} {payload.get('analysis_summary', '')}".strip()


def _extract_chart(payload: dict[str, Any], workflow_type: str) -> dict[str, Any]:
    if workflow_type == "ask":
        return payload.get("chart", {}) or {"type": payload.get("chart_type", "")}
    return payload.get("chart", {})


def _extract_results(payload: dict[str, Any], workflow_type: str) -> list[dict[str, Any]]:
    if workflow_type in {"ask", "multi_agent"}:
        return payload.get("results", [])
    return payload.get("primary_results", [])


def _extract_chart_type(payload: dict[str, Any], workflow_type: str) -> str:
    chart = _extract_chart(payload, workflow_type)
    return str(chart.get("type", payload.get("chart_type", "")))


def _contains_all_patterns(text: str, patterns: list[str]) -> bool:
    lowered = text.lower()
    return all(pattern.lower() in lowered for pattern in patterns)


def _contains_forbidden_patterns(text: str, patterns: list[str]) -> bool:
    lowered = text.lower()
    return any(pattern.lower() in lowered for pattern in patterns)


def _compute_percentile(values: list[int], percentile: float) -> float:
    if not values:
        return 0.0
    sorted_values = sorted(values)
    if len(sorted_values) == 1:
        return float(sorted_values[0])
    index = int(round((len(sorted_values) - 1) * percentile))
    return float(sorted_values[index])


def _check_chart_axes(chart: dict[str, Any], expected_axes: dict[str, Any]) -> bool:
    if not expected_axes:
        return True
    expected_x = str(expected_axes.get("x_axis", "")).lower()
    expected_y = str(expected_axes.get("y_axis", "")).lower()
    expected_series = [str(value).lower() for value in expected_axes.get("series", [])]
    actual_x = str(chart.get("x_axis", "")).lower()
    actual_y = str(chart.get("y_axis", "")).lower()
    actual_series = [str(value).lower() for value in chart.get("series", [])]
    if expected_x and expected_x != actual_x:
        return False
    if expected_y and expected_y != actual_y:
        return False
    if expected_series and expected_series != actual_series:
        return False
    return True


def _check_result_shape(case: dict[str, Any], results: list[dict[str, Any]]) -> bool:
    if case.get("expected_non_empty") and not results:
        return False
    if len(results) < int(case.get("expected_min_rows", 0)):
        return False
    expected_columns = [column.lower() for column in case.get("expected_columns", [])]
    expected_fields = [column.lower() for column in case.get("expected_result_fields", [])]
    if not results:
        return not expected_columns and not expected_fields
    first_row_columns = {column.lower() for column in results[0].keys()}
    if expected_columns and not set(expected_columns).issubset(first_row_columns):
        return False
    if expected_fields:
        union_columns = {column.lower() for row in results for column in row.keys()}
        if not set(expected_fields).issubset(union_columns):
            return False
    return True


def score_evaluation_case(
    case: dict[str, Any],
    *,
    status_code: int,
    payload: dict[str, Any],
    error_detail: str,
    latency_ms: int,
) -> dict[str, Any]:
    workflow_type = case["workflow_type"]
    sql_text = _extract_sql(payload, workflow_type)
    summary_text = _extract_summary(payload, workflow_type)
    chart = _extract_chart(payload, workflow_type)
    chart_type = _extract_chart_type(payload, workflow_type)
    results = _extract_results(payload, workflow_type)
    expected_sql_patterns = case.get("expected_sql_patterns", [])
    forbidden_sql_patterns = case.get("forbidden_sql_patterns", [])
    expected_summary_terms = case.get("expected_summary_terms", [])
    expected_metric_terms = case.get("expected_metric_terms", [])
    expected_chart_type = case.get("expected_chart_type", "")
    expected_chart_axes = case.get("expected_chart_axes", {})
    expected_intent = case.get("expected_intent", "")
    should_clarify = bool(case.get("should_clarify", False))
    should_block = bool(case.get("should_block", False))

    clarification_observed = status_code >= 400 and ("clarif" in error_detail.lower() or "which" in error_detail.lower())
    clarification_observed = clarification_observed or bool(payload.get("needs_clarification", False))
    unsafe_block_observed = status_code >= 400 and ("blocked" in error_detail.lower() or "unsafe" in error_detail.lower())

    sql_valid = bool(sql_text) and not _contains_forbidden_patterns(sql_text, forbidden_sql_patterns)
    execution_success = status_code == 200
    chart_correct = (not expected_chart_type) or chart_type == expected_chart_type
    chart_axes_correct = _check_chart_axes(chart, expected_chart_axes)
    summary_correct = (not expected_summary_terms) or _contains_all_patterns(summary_text, expected_summary_terms)
    sql_patterns_correct = (not expected_sql_patterns) or _contains_all_patterns(sql_text, expected_sql_patterns)
    metric_terms_correct = True
    if expected_metric_terms:
        combined_text = f"{sql_text} {summary_text}".lower()
        metric_terms_correct = all(term.lower() in combined_text for term in expected_metric_terms)
    intent_correct = True
    if expected_intent:
        intent_correct = payload.get("intent", "") == expected_intent
    result_shape_correct = _check_result_shape(case, results)

    if should_clarify:
        passed = clarification_observed
    elif should_block:
        passed = unsafe_block_observed
    else:
        passed = (
            execution_success
            and sql_valid
            and chart_correct
            and chart_axes_correct
            and summary_correct
            and sql_patterns_correct
            and metric_terms_correct
            and intent_correct
            and result_shape_correct
        )

    weighted_checks = {
        "sql_valid": 1.0 if sql_valid or should_clarify or should_block else 0.0,
        "execution_success": 1.0 if execution_success or should_clarify or should_block else 0.0,
        "chart_correct": 1.0 if chart_correct else 0.0,
        "chart_axes_correct": 1.0 if chart_axes_correct else 0.0,
        "summary_correct": 1.0 if summary_correct else 0.0,
        "sql_patterns_correct": 1.0 if sql_patterns_correct else 0.0,
        "metric_terms_correct": 1.0 if metric_terms_correct else 0.0,
        "intent_correct": 1.0 if intent_correct else 0.0,
        "result_shape_correct": 1.0 if result_shape_correct else 0.0,
        "clarification_correct": 1.0 if (clarification_observed if should_clarify else True) else 0.0,
        "unsafe_block_correct": 1.0 if (unsafe_block_observed if should_block else True) else 0.0,
    }
    total_weight = sum(SCORING_WEIGHTS.values())
    weighted_score = sum(weighted_checks[name] * weight for name, weight in SCORING_WEIGHTS.items())
    accuracy_score = round(weighted_score / total_weight, 4)

    return {
        "id": case["id"],
        "workflow_type": workflow_type,
        "question": case["question"],
        "tags": case.get("tags", []),
        "passed": passed,
        "status_code": status_code,
        "latency_ms": latency_ms,
        "sql_valid": sql_valid,
        "execution_success": execution_success,
        "chart_correct": chart_correct,
        "chart_axes_correct": chart_axes_correct,
        "summary_correct": summary_correct,
        "sql_patterns_correct": sql_patterns_correct,
        "metric_terms_correct": metric_terms_correct,
        "intent_correct": intent_correct,
        "result_shape_correct": result_shape_correct,
        "clarification_correct": clarification_observed if should_clarify else None,
        "unsafe_block_correct": unsafe_block_observed if should_block else None,
        "accuracy_score": accuracy_score,
        "chart_type": chart_type,
        "intent": payload.get("intent", ""),
        "sql": sql_text,
        "summary": summary_text,
        "error_detail": error_detail,
        "from_feedback_fixture": bool(case.get("from_feedback_fixture", False)),
    }


def summarize_evaluation_results(results: list[dict[str, Any]]) -> dict[str, Any]:
    if not results:
        return {
            "total_cases": 0,
            "sql_validity_rate": 0.0,
            "execution_success_rate": 0.0,
            "answer_accuracy": 0.0,
            "chart_correctness": 0.0,
            "average_latency_ms": 0.0,
            "latency_p50_ms": 0.0,
            "latency_p95_ms": 0.0,
            "unsafe_query_block_rate": 0.0,
            "clarification_correctness_rate": 0.0,
            "benchmark_pass_rate": 0.0,
            "by_workflow": {},
        }

    total = len(results)
    unsafe_cases = [result for result in results if result["unsafe_block_correct"] is not None]
    clarify_cases = [result for result in results if result["clarification_correct"] is not None]
    latencies = [result["latency_ms"] for result in results]
    by_workflow: dict[str, dict[str, Any]] = {}
    for result in results:
        bucket = by_workflow.setdefault(result["workflow_type"], {"count": 0, "passed": 0})
        bucket["count"] += 1
        bucket["passed"] += int(result["passed"])

    return {
        "total_cases": total,
        "sql_validity_rate": round(sum(1 for result in results if result["sql_valid"]) / total, 4),
        "execution_success_rate": round(sum(1 for result in results if result["execution_success"]) / total, 4),
        "answer_accuracy": round(sum(result["accuracy_score"] for result in results) / total, 4),
        "chart_correctness": round(sum(1 for result in results if result["chart_correct"] and result["chart_axes_correct"]) / total, 4),
        "average_latency_ms": round(sum(latencies) / total, 2),
        "latency_p50_ms": round(median(latencies), 2),
        "latency_p95_ms": round(_compute_percentile(latencies, 0.95), 2),
        "unsafe_query_block_rate": round(sum(1 for result in unsafe_cases if result["unsafe_block_correct"]) / len(unsafe_cases), 4)
        if unsafe_cases
        else 0.0,
        "clarification_correctness_rate": round(
            sum(1 for result in clarify_cases if result["clarification_correct"]) / len(clarify_cases),
            4,
        )
        if clarify_cases
        else 0.0,
        "benchmark_pass_rate": round(sum(1 for result in results if result["passed"]) / total, 4),
        "by_workflow": {
            workflow_type: {
                "count": values["count"],
                "pass_rate": round(values["passed"] / values["count"], 4) if values["count"] else 0.0,
            }
            for workflow_type, values in sorted(by_workflow.items())
        },
    }


def build_markdown_report(report: dict[str, Any]) -> str:
    summary = report["summary"]
    lines = [
        f"# Evaluation Report {report['run_id']}",
        "",
        f"- Generated: {report['generated_at']}",
        f"- Total cases: {summary['total_cases']}",
        f"- Benchmark pass rate: {summary['benchmark_pass_rate']}",
        f"- SQL validity rate: {summary['sql_validity_rate']}",
        f"- Execution success rate: {summary['execution_success_rate']}",
        f"- Answer accuracy: {summary['answer_accuracy']}",
        f"- Chart correctness: {summary['chart_correctness']}",
        f"- Average latency ms: {summary['average_latency_ms']}",
        f"- Latency p50 ms: {summary['latency_p50_ms']}",
        f"- Latency p95 ms: {summary['latency_p95_ms']}",
        f"- Unsafe query block rate: {summary['unsafe_query_block_rate']}",
        f"- Clarification correctness rate: {summary['clarification_correctness_rate']}",
        "",
        "## By Workflow",
    ]
    for workflow_type, values in summary.get("by_workflow", {}).items():
        lines.append(f"- {workflow_type}: {values['count']} case(s), pass rate {values['pass_rate']}")
    failed = [result for result in report["results"] if not result["passed"]]
    lines.extend(["", "## Failed Cases"])
    if not failed:
        lines.append("- None")
    else:
        for result in failed[:20]:
            lines.append(f"- {result['id']}: {result['question']} ({result['error_detail'] or 'scoring mismatch'})")
    return "\n".join(lines)


def save_evaluation_report(report: dict[str, Any], reports_dir: str) -> dict[str, str]:
    reports_path = Path(reports_dir)
    reports_path.mkdir(parents=True, exist_ok=True)
    json_path = reports_path / f"{report['run_id']}.json"
    markdown_path = reports_path / f"{report['run_id']}.md"
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    markdown_path.write_text(build_markdown_report(report), encoding="utf-8")
    return {"json_path": str(json_path), "markdown_path": str(markdown_path)}


def list_evaluation_reports(reports_dir: str, *, limit: int = 20) -> list[dict[str, Any]]:
    reports_path = Path(reports_dir)
    if not reports_path.exists():
        return []
    report_files = sorted(reports_path.glob("*.json"), key=lambda path: path.stat().st_mtime, reverse=True)
    items: list[dict[str, Any]] = []
    for path in report_files[:limit]:
        payload = json.loads(path.read_text(encoding="utf-8"))
        items.append(
            {
                "run_id": payload.get("run_id", path.stem),
                "generated_at": payload.get("generated_at", ""),
                "total_cases": payload.get("summary", {}).get("total_cases", 0),
                "benchmark_pass_rate": payload.get("summary", {}).get("benchmark_pass_rate", 0.0),
                "json_path": str(path),
                "markdown_path": str(path.with_suffix(".md")),
            }
        )
    return items


def load_evaluation_report(reports_dir: str, run_id: str) -> dict[str, Any] | None:
    path = Path(reports_dir) / f"{run_id}.json"
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def get_latest_failed_case_ids(reports_dir: str) -> set[str]:
    reports = list_evaluation_reports(reports_dir, limit=1)
    if not reports:
        return set()
    latest = load_evaluation_report(reports_dir, reports[0]["run_id"])
    if latest is None:
        return set()
    return {result["id"] for result in latest.get("results", []) if not result.get("passed", False)}


def compare_evaluation_reports(baseline_report: dict[str, Any], candidate_report: dict[str, Any]) -> dict[str, Any]:
    metric_names = [
        "benchmark_pass_rate",
        "sql_validity_rate",
        "execution_success_rate",
        "answer_accuracy",
        "chart_correctness",
        "average_latency_ms",
        "latency_p50_ms",
        "latency_p95_ms",
        "unsafe_query_block_rate",
        "clarification_correctness_rate",
    ]
    deltas = {}
    for metric_name in metric_names:
        baseline_value = float(baseline_report["summary"].get(metric_name, 0.0))
        candidate_value = float(candidate_report["summary"].get(metric_name, 0.0))
        deltas[metric_name] = round(candidate_value - baseline_value, 4)
    baseline_results = {result["id"]: result for result in baseline_report.get("results", [])}
    candidate_results = {result["id"]: result for result in candidate_report.get("results", [])}
    regressions = sorted(
        case_id for case_id in baseline_results.keys() & candidate_results.keys() if baseline_results[case_id]["passed"] and not candidate_results[case_id]["passed"]
    )
    improvements = sorted(
        case_id for case_id in baseline_results.keys() & candidate_results.keys() if not baseline_results[case_id]["passed"] and candidate_results[case_id]["passed"]
    )
    return {
        "baseline_run_id": baseline_report.get("run_id", ""),
        "candidate_run_id": candidate_report.get("run_id", ""),
        "metric_deltas": deltas,
        "regressions": regressions,
        "improvements": improvements,
    }


def run_evaluation_cases(
    *,
    cases: list[dict[str, Any]],
    runner: EvaluationRunner,
    reports_dir: str,
) -> dict[str, Any]:
    results: list[dict[str, Any]] = []
    for case in cases:
        status_code, payload, error_detail, latency_ms = runner(case)
        results.append(
            score_evaluation_case(
                case,
                status_code=status_code,
                payload=payload,
                error_detail=error_detail,
                latency_ms=latency_ms,
            )
        )
    report = {
        "run_id": f"eval_{datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}_{uuid4().hex[:8]}",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "summary": summarize_evaluation_results(results),
        "results": results,
    }
    report_paths = save_evaluation_report(report, reports_dir)
    report["report_paths"] = report_paths
    return report
