from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from time import perf_counter
from typing import Any, TypedDict
from uuid import uuid4

try:
    from langgraph.graph import END, START, StateGraph
except ImportError:  # pragma: no cover - optional dependency at runtime
    END = "__end__"
    START = "__start__"
    StateGraph = None

from backend.config import settings
from backend.services.analytics import detect_analysis_type, run_analytics_workflow, run_root_cause_workflow
from backend.services.ask import (
    PROMPT_VERSION,
    build_prompt_payload,
    build_question_prompt,
    classify_ambiguity,
    derive_relevant_context,
    normalize_model_payload,
)
from backend.services.catalog import load_semantic_catalog
from backend.services.connection_store import StoredConnection, connection_store
from backend.services.execution import execute_validated_sql
from backend.services.explanation import build_explanation_cache_key, generate_result_explanation
from backend.services.model import generate_local_model_response, parse_json_response
from backend.services.sql_validator import validate_sql_against_schema
from backend.services.visualization import choose_chart_spec

AGENT_GRAPH_VERSION = "v2.1"
MAX_REPAIR_ATTEMPTS = 1
MAX_WORKFLOW_RUNS = 20
FOLLOW_UP_PREFIXES = (
    "now",
    "only",
    "same",
    "what about",
    "compare",
    "and now",
    "also",
    "then",
)

AGENT_GRAPH_EVALUATION_FIXTURES = [
    {
        "name": "clarification_missing_metric",
        "question": "Show performance",
        "expected_intent": "sql_query",
        "expected_path_contains": ["Clarification Agent", "Report Agent"],
    },
    {
        "name": "repair_blocked_column",
        "question": "Show CTR by campaign",
        "expected_intent": "sql_query",
        "expected_path_contains": ["SQL Agent", "Validation Agent", "SQL Repair Agent", "Execution Agent"],
    },
    {
        "name": "root_cause_period_diagnosis",
        "question": "Why did CTR decline in May?",
        "expected_intent": "root_cause",
        "expected_path_contains": ["Analytics Agent", "Insight Agent", "Report Agent"],
    },
]


class AgentGraphState(TypedDict, total=False):
    run_id: str
    connection_id: str
    question: str
    resolved_question: str
    intent: str
    graph_runtime: str
    graph_version: str
    stored_connection: StoredConnection
    schema_tables: list[dict[str, Any]]
    semantic_catalog: dict[str, Any]
    matched_metrics: list[str]
    relevant_tables: list[str]
    previous_questions: list[str]
    ambiguity_classes: list[str]
    prompt: str
    sql: str
    original_sql: str
    validation_report: dict[str, Any]
    chart: dict[str, Any]
    chart_type: str
    results: list[dict[str, Any]]
    final_answer: str
    analysis_summary: str
    analysis_payload: dict[str, Any]
    insight_payload: dict[str, Any]
    report_sections: dict[str, Any]
    warnings: list[str]
    assumptions: list[str]
    trace: list[dict[str, Any]]
    retry_counts: dict[str, int]
    node_snapshots: dict[str, Any]
    path_taken: list[str]
    total_latency_ms: int
    needs_clarification: bool
    clarification_question: str
    repair_needed: bool
    repairable_execution_failure: bool
    no_rows_returned: bool
    last_failure_reason: str
    last_execution_error_type: str
    last_execution_error_message: str
    state_persisted: bool


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4) if text else 0


def _summarize(value: Any) -> Any:
    if isinstance(value, list):
        if not value:
            return []
        if len(value) > 3:
            return {"count": len(value), "sample": value[:2]}
        return value
    if isinstance(value, dict):
        summary: dict[str, Any] = {}
        for key, item in value.items():
            if isinstance(item, list):
                summary[key] = f"{len(item)} item(s)"
            elif isinstance(item, dict):
                summary[key] = f"{len(item)} field(s)"
            else:
                summary[key] = item
        return summary
    return value


def _append_trace(
    state: AgentGraphState,
    node: str,
    status: str,
    detail: str,
    *,
    latency_ms: int = 0,
    retry_count: int = 0,
    failure_reason: str = "",
    model_name: str = "",
    prompt_text: str = "",
    response_text: str = "",
    input_summary: Any = None,
    output_summary: Any = None,
) -> AgentGraphState:
    trace = list(state.get("trace", []))
    trace.append(
        {
            "node": node,
            "status": status,
            "detail": detail,
            "latency_ms": latency_ms,
            "retry_count": retry_count,
            "failure_reason": failure_reason,
            "model_name": model_name,
            "prompt_chars": len(prompt_text),
            "response_chars": len(response_text),
            "estimated_prompt_tokens": _estimate_tokens(prompt_text),
            "estimated_response_tokens": _estimate_tokens(response_text),
            "input_summary": _summarize(input_summary),
            "output_summary": _summarize(output_summary),
        }
    )
    state["trace"] = trace
    state["total_latency_ms"] = int(state.get("total_latency_ms", 0)) + latency_ms
    state["path_taken"] = [step["node"] for step in trace if step["status"] in {"completed", "clarification", "repaired"}]
    return state


def _snapshot_node(state: AgentGraphState, node: str, node_input: Any, node_output: Any) -> None:
    snapshots = dict(state.get("node_snapshots", {}))
    snapshots[node] = {
        "input": _summarize(node_input),
        "output": _summarize(node_output),
    }
    state["node_snapshots"] = snapshots


def _persist_run_state(state: AgentGraphState) -> None:
    payload = {
        "run_id": state["run_id"],
        "question": state["question"],
        "resolved_question": state.get("resolved_question", state["question"]),
        "intent": state.get("intent", ""),
        "graph_runtime": state.get("graph_runtime", ""),
        "graph_version": state.get("graph_version", AGENT_GRAPH_VERSION),
        "path_taken": state.get("path_taken", []),
        "needs_clarification": state.get("needs_clarification", False),
        "clarification_question": state.get("clarification_question", ""),
        "sql": state.get("sql", ""),
        "analysis_summary": state.get("analysis_summary", ""),
        "final_answer": state.get("final_answer", ""),
        "warnings": state.get("warnings", []),
        "report_sections": state.get("report_sections", {}),
        "trace": state.get("trace", []),
        "node_snapshots": state.get("node_snapshots", {}),
    }
    persisted = connection_store.set_workflow_run(
        state["connection_id"],
        state["run_id"],
        payload,
        max_runs=MAX_WORKFLOW_RUNS,
    )
    state["state_persisted"] = persisted
    connection_store.append_workflow_history(
        state["connection_id"],
        run_id=state["run_id"],
        question=state["question"],
        intent=state.get("intent", ""),
        final_answer=state.get("final_answer", ""),
    )


def _intent_from_question(question: str) -> str:
    lowered = question.lower()
    if any(token in lowered for token in ["why did", "why has", "root cause", "decline in", "drop in"]):
        return "root_cause"
    detected_analysis = detect_analysis_type(question)
    if detected_analysis in {"mom_change_diagnosis", "contribution_breakdown", "average_comparison", "ranking"}:
        return "analysis"
    return "sql_query"


def _question_has_explicit_period(question: str) -> bool:
    lowered = question.lower()
    period_tokens = [
        "today",
        "yesterday",
        "week",
        "month",
        "quarter",
        "year",
        "day",
        "last 30",
        "last 90",
        "q1",
        "q2",
        "q3",
        "q4",
        "jan",
        "feb",
        "mar",
        "apr",
        "may",
        "jun",
        "jul",
        "aug",
        "sep",
        "oct",
        "nov",
        "dec",
        "202",
    ]
    return any(token in lowered for token in period_tokens)


def _looks_like_follow_up(question: str) -> bool:
    lowered = question.strip().lower()
    return lowered.startswith(FOLLOW_UP_PREFIXES) or len(lowered.split()) <= 5


def _resolve_follow_up_question(question: str, previous_questions: list[str]) -> tuple[str, bool]:
    if not previous_questions or not _looks_like_follow_up(question):
        return question, False
    return f"{previous_questions[-1]}. Follow-up request: {question}", True


def _build_clarification_question(intent: str, ambiguity_classes: list[str], question: str) -> str:
    if "missing_metric" in ambiguity_classes:
        return "Which metric should I analyze for this request, such as CTR, clicks, impressions, or conversions?"
    if intent in {"analysis", "root_cause"} and not _question_has_explicit_period(question):
        return "Which time period should I compare for this investigation, such as last month, May 2026, or Q2 2026?"
    if "missing_date_grain" in ambiguity_classes:
        return "Which time period or date grain would you like to use, such as day, week, month, or the last 90 days?"
    if "possible_missing_grouping" in ambiguity_classes:
        return "How should I group the result, such as by campaign, channel, category, or date?"
    return ""


def _build_repair_prompt(
    *,
    question: str,
    broken_sql: str,
    failure_reason: str,
    schema_tables: list[dict[str, Any]],
    semantic_catalog: dict[str, Any],
) -> str:
    payload = {
        "role": "You repair PostgreSQL analytics SQL using validator feedback.",
        "rules": [
            "Return valid JSON only.",
            "Return exactly one read-only SELECT query.",
            "Use only the provided schema objects.",
            "Fix the SQL according to the blocked reason or execution error without changing the business intent.",
            "If the request cannot be repaired safely, return needs_clarification=true and explain what is missing.",
        ],
        "output_json": {
            "needs_clarification": False,
            "clarification_question": "",
            "sql": "",
            "assumptions": [],
        },
        "question": question,
        "broken_sql": broken_sql,
        "failure_reason": failure_reason,
        "schema": [
            {
                "table_name": table["table_name"],
                "columns": [column["name"] for column in table.get("columns", [])],
            }
            for table in schema_tables
        ],
        "metrics": semantic_catalog.get("metrics", {}),
        "synonyms": semantic_catalog.get("synonyms", {}),
    }
    return json.dumps(payload, indent=2)


def _prepare_no_rows_insight(state: AgentGraphState) -> dict[str, Any]:
    return {
        "business_summary": "The workflow ran successfully, but the query returned no rows for the current filters.",
        "key_findings": [
            "This usually means the selected period, joins, or filters were too restrictive for the available data."
        ],
        "possible_reasons": [
            "No records matched the requested time window.",
            "The selected grouping or filter may not exist in the connected database.",
        ],
        "next_recommended_question": "Would you like me to widen the date range or remove one filter and try again?",
        "analysis_type": "no_rows_interpretation",
        "confidence": "high",
    }


def _compute_sql_insight_payload(state: AgentGraphState) -> tuple[dict[str, Any], list[str]]:
    if state.get("no_rows_returned"):
        return _prepare_no_rows_insight(state), []

    explanation_cache_key = build_explanation_cache_key(
        question=state.get("resolved_question", state["question"]),
        sql=state["sql"],
        results=state.get("results", []),
        chart_type=state.get("chart_type", "table"),
    )
    cached_explanation = connection_store.get_cached_query_result(
        state["stored_connection"].connection_id,
        explanation_cache_key,
    )
    if cached_explanation is not None:
        payload = dict(cached_explanation)
        payload["cache_hit"] = True
        return payload, []

    explanation_payload, explanation_warnings = generate_result_explanation(
        base_url=settings.ollama_base_url,
        model=settings.ollama_model,
        question=state.get("resolved_question", state["question"]),
        sql=state["sql"],
        results=state.get("results", []),
        semantic_catalog=state["semantic_catalog"],
        matched_metrics=state.get("matched_metrics", []),
        chart_type=state.get("chart_type", "table"),
    )
    connection_store.set_cached_query_result(
        state["stored_connection"].connection_id,
        explanation_cache_key,
        explanation_payload,
        max_cache_size=settings.query_cache_size,
    )
    return explanation_payload, explanation_warnings


def _compute_analysis_insight_payload(state: AgentGraphState) -> dict[str, Any]:
    analysis_payload = state.get("analysis_payload", {})
    key_findings = list(analysis_payload.get("key_findings", []))
    next_question = ""
    if state["intent"] == "root_cause":
        next_question = "Would you like a drill-down into the largest negative driver?"
    elif state["intent"] == "analysis":
        next_question = "Would you like to compare this result by another dimension such as campaign or channel?"
    return {
        "business_summary": analysis_payload.get("narrative", "") or analysis_payload.get("summary", ""),
        "key_findings": key_findings,
        "possible_reasons": list(analysis_payload.get("warnings", [])),
        "next_recommended_question": next_question,
        "analysis_type": analysis_payload.get("analysis_type", state["intent"]),
        "confidence": analysis_payload.get("confidence", "medium"),
    }


def _intent_node(state: AgentGraphState) -> AgentGraphState:
    started_at = perf_counter()
    intent = _intent_from_question(state["question"])
    state["intent"] = intent
    latency_ms = int((perf_counter() - started_at) * 1000)
    _snapshot_node(state, "Intent Agent", {"question": state["question"]}, {"intent": intent})
    return _append_trace(
        state,
        "Intent Agent",
        "completed",
        f"Classified request as {intent}.",
        latency_ms=latency_ms,
        input_summary={"question": state["question"]},
        output_summary={"intent": intent},
    )


def _load_context(state: AgentGraphState) -> AgentGraphState:
    started_at = perf_counter()
    stored_connection = connection_store.get(state["connection_id"])
    if stored_connection is None:
        raise ValueError("Connection not found or expired.")
    if stored_connection.schema_cache is None:
        raise ValueError("Schema has not been scanned yet for this connection.")

    semantic_catalog = load_semantic_catalog()
    history = connection_store.get_workflow_history(state["connection_id"], limit=3)
    previous_questions = [entry["question"] for entry in history if entry.get("question")]
    resolved_question, used_history = _resolve_follow_up_question(state["question"], previous_questions)
    context = derive_relevant_context(
        question=resolved_question,
        schema_tables=stored_connection.schema_cache,
        semantic_catalog=semantic_catalog,
    )
    ambiguity_classes = classify_ambiguity(resolved_question, context)

    state["stored_connection"] = stored_connection
    state["schema_tables"] = stored_connection.schema_cache
    state["semantic_catalog"] = semantic_catalog
    state["matched_metrics"] = context["matched_metrics"]
    state["relevant_tables"] = context["relevant_tables"]
    state["ambiguity_classes"] = ambiguity_classes
    state["previous_questions"] = previous_questions
    state["resolved_question"] = resolved_question
    state.setdefault("warnings", [])
    state.setdefault("assumptions", [])
    if used_history:
        state["warnings"].append("Used the previous workflow question as follow-up context.")

    latency_ms = int((perf_counter() - started_at) * 1000)
    _snapshot_node(
        state,
        "Schema Agent",
        {"question": state["question"], "history_count": len(previous_questions)},
        {
            "resolved_question": resolved_question,
            "matched_metrics": context["matched_metrics"],
            "relevant_tables": context["relevant_tables"],
            "ambiguity_classes": ambiguity_classes,
        },
    )
    detail = f"Loaded scanned schema with {len(stored_connection.schema_cache)} table(s) and semantic context."
    if used_history:
        detail += " Reused previous workflow context for this follow-up question."
    return _append_trace(
        state,
        "Schema Agent",
        "completed",
        detail,
        latency_ms=latency_ms,
        input_summary={"question": state["question"], "history_count": len(previous_questions)},
        output_summary={
            "resolved_question": resolved_question,
            "matched_metrics": context["matched_metrics"],
            "relevant_tables": context["relevant_tables"],
            "ambiguity_classes": ambiguity_classes,
        },
    )


def _clarification_node(state: AgentGraphState) -> AgentGraphState:
    started_at = perf_counter()
    clarification_question = _build_clarification_question(
        state["intent"],
        state.get("ambiguity_classes", []),
        state.get("resolved_question", state["question"]),
    )
    if clarification_question:
        state["needs_clarification"] = True
        state["clarification_question"] = clarification_question
        status = "clarification"
        detail = "The workflow needs one clarification before running the next step safely."
    else:
        state["needs_clarification"] = False
        state["clarification_question"] = ""
        status = "completed"
        detail = "The question is specific enough to continue without clarification."
    latency_ms = int((perf_counter() - started_at) * 1000)
    _snapshot_node(
        state,
        "Clarification Agent",
        {"intent": state["intent"], "ambiguity_classes": state.get("ambiguity_classes", [])},
        {
            "needs_clarification": state["needs_clarification"],
            "clarification_question": state.get("clarification_question", ""),
        },
    )
    return _append_trace(
        state,
        "Clarification Agent",
        status,
        detail,
        latency_ms=latency_ms,
        input_summary={"intent": state["intent"], "ambiguity_classes": state.get("ambiguity_classes", [])},
        output_summary={
            "needs_clarification": state["needs_clarification"],
            "clarification_question": state.get("clarification_question", ""),
        },
    )


def _sql_node(state: AgentGraphState) -> AgentGraphState:
    started_at = perf_counter()
    prompt = build_question_prompt(
        question=state.get("resolved_question", state["question"]),
        schema_tables=state["schema_tables"],
        semantic_catalog=state["semantic_catalog"],
    )
    ok, model_response = generate_local_model_response(
        base_url=settings.ollama_base_url,
        model=settings.ollama_model,
        prompt=prompt,
    )
    if not ok:
        raise ValueError(model_response)

    parsed_ok, parsed_payload = parse_json_response(model_response)
    normalized = normalize_model_payload(parsed_payload if parsed_ok else {}, model_response)
    if not parsed_ok:
        state["warnings"].append(parsed_payload["error"])
    if normalized["needs_clarification"]:
        state["needs_clarification"] = True
        state["clarification_question"] = normalized["clarification_question"] or "The question needs clarification."

    state["prompt"] = prompt
    state["sql"] = normalized["sql"]
    state["original_sql"] = normalized["sql"]
    state["assumptions"] = normalized["assumptions"]
    status = "clarification" if state.get("needs_clarification") else "completed"
    detail = "Generated SQL from the question and schema context."
    latency_ms = int((perf_counter() - started_at) * 1000)
    _snapshot_node(
        state,
        "SQL Agent",
        {"question": state.get("resolved_question", state["question"])},
        {"sql": normalized["sql"], "assumptions": normalized["assumptions"]},
    )
    return _append_trace(
        state,
        "SQL Agent",
        status,
        detail,
        latency_ms=latency_ms,
        model_name=settings.ollama_model,
        prompt_text=prompt,
        response_text=model_response,
        input_summary={"question": state.get("resolved_question", state["question"])},
        output_summary={"sql": normalized["sql"], "assumptions": normalized["assumptions"]},
    )


def _validation_node(state: AgentGraphState) -> AgentGraphState:
    started_at = perf_counter()
    validation = validate_sql_against_schema(
        sql=state["sql"],
        schema_tables=state["schema_tables"],
        max_rows=settings.max_result_rows,
    )
    state["validation_report"] = validation.model_dump()
    if validation.safe:
        state["sql"] = validation.normalized_sql
        state["warnings"].extend(validation.warnings)
        state["repair_needed"] = False
        status = "completed"
        detail = "Validated generated SQL for safety and schema alignment."
    else:
        state["repair_needed"] = True
        state["last_failure_reason"] = validation.blocked_reason
        status = "blocked"
        detail = validation.blocked_reason
    latency_ms = int((perf_counter() - started_at) * 1000)
    _snapshot_node(
        state,
        "Validation Agent",
        {"sql": state["sql"]},
        {"safe": validation.safe, "blocked_reason": validation.blocked_reason},
    )
    return _append_trace(
        state,
        "Validation Agent",
        status,
        detail,
        latency_ms=latency_ms,
        failure_reason="" if validation.safe else validation.blocked_reason,
        input_summary={"sql": state["sql"]},
        output_summary={"safe": validation.safe, "blocked_reason": validation.blocked_reason},
    )


def _sql_repair_node(state: AgentGraphState) -> AgentGraphState:
    started_at = perf_counter()
    retry_counts = dict(state.get("retry_counts", {}))
    attempts = retry_counts.get("SQL Repair Agent", 0) + 1
    retry_counts["SQL Repair Agent"] = attempts
    state["retry_counts"] = retry_counts

    if attempts > MAX_REPAIR_ATTEMPTS:
        state["repair_needed"] = False
        detail = "SQL repair was skipped because the maximum retry count was reached."
        latency_ms = int((perf_counter() - started_at) * 1000)
        _snapshot_node(
            state,
            "SQL Repair Agent",
            {"failure_reason": state.get("last_failure_reason", ""), "attempt": attempts},
            {"repair_applied": False},
        )
        return _append_trace(
            state,
            "SQL Repair Agent",
            "failed",
            detail,
            latency_ms=latency_ms,
            retry_count=attempts,
            failure_reason=state.get("last_failure_reason", ""),
            input_summary={"failure_reason": state.get("last_failure_reason", ""), "attempt": attempts},
            output_summary={"repair_applied": False},
        )

    repair_prompt = _build_repair_prompt(
        question=state.get("resolved_question", state["question"]),
        broken_sql=state.get("sql", ""),
        failure_reason=state.get("last_failure_reason", ""),
        schema_tables=state["schema_tables"],
        semantic_catalog=state["semantic_catalog"],
    )
    ok, model_response = generate_local_model_response(
        base_url=settings.ollama_base_url,
        model=settings.ollama_model,
        prompt=repair_prompt,
    )
    if not ok:
        raise ValueError(model_response)

    parsed_ok, parsed_payload = parse_json_response(model_response)
    normalized = normalize_model_payload(parsed_payload if parsed_ok else {}, model_response)
    if not parsed_ok:
        state["warnings"].append(parsed_payload["error"])
    if normalized["needs_clarification"]:
        state["needs_clarification"] = True
        state["clarification_question"] = normalized["clarification_question"] or "The request needs clarification before repair."
        status = "clarification"
        detail = "The repair step needs clarification before it can produce safe SQL."
    elif normalized["sql"]:
        state["sql"] = normalized["sql"]
        state["assumptions"] = normalized["assumptions"]
        state["repair_needed"] = False
        status = "repaired"
        detail = "Repaired the SQL using validator feedback."
    else:
        status = "failed"
        detail = "The repair step did not return usable SQL."
    latency_ms = int((perf_counter() - started_at) * 1000)
    _snapshot_node(
        state,
        "SQL Repair Agent",
        {"failure_reason": state.get("last_failure_reason", ""), "attempt": attempts},
        {"sql": normalized.get("sql", ""), "needs_clarification": state.get("needs_clarification", False)},
    )
    return _append_trace(
        state,
        "SQL Repair Agent",
        status,
        detail,
        latency_ms=latency_ms,
        retry_count=attempts,
        failure_reason="" if status == "repaired" else state.get("last_failure_reason", ""),
        model_name=settings.ollama_model,
        prompt_text=repair_prompt,
        response_text=model_response,
        input_summary={"failure_reason": state.get("last_failure_reason", ""), "attempt": attempts},
        output_summary={"sql": normalized.get("sql", ""), "needs_clarification": state.get("needs_clarification", False)},
    )


def _execution_node(state: AgentGraphState) -> AgentGraphState:
    started_at = perf_counter()
    stored_connection = state["stored_connection"]
    cache_key = f"agent-sql|{state['sql']}|1|{settings.default_page_size}"
    cached_execution = connection_store.get_cached_query_result(stored_connection.connection_id, cache_key)
    execution = execute_validated_sql(
        stored_connection.database_url,
        state["sql"],
        page=1,
        page_size=settings.default_page_size,
        max_rows=settings.max_result_rows,
        max_columns=settings.max_result_columns,
        timeout_ms=settings.query_timeout_ms,
        cached_result=cached_execution,
    )
    if execution.ok and not execution.cache_hit:
        connection_store.set_cached_query_result(
            stored_connection.connection_id,
            cache_key,
            execution,
            max_cache_size=settings.query_cache_size,
        )

    state["repairable_execution_failure"] = False
    if not execution.ok:
        state["last_execution_error_type"] = execution.error_type
        state["last_execution_error_message"] = execution.error_message
        state["last_failure_reason"] = f"SQL execution {execution.error_type} error: {execution.error_message}"
        state["repairable_execution_failure"] = execution.error_type in {"syntax", "runtime"}
        status = "failed"
        detail = state["last_failure_reason"]
    else:
        state["results"] = execution.results
        state["warnings"].extend(execution.warnings)
        state["no_rows_returned"] = execution.returned_rows == 0
        status = "completed"
        detail = f"Executed SQL and returned {execution.returned_rows} row(s)."
        if state["no_rows_returned"]:
            detail = "Executed SQL successfully, but the query returned no rows."
    latency_ms = int((perf_counter() - started_at) * 1000)
    _snapshot_node(
        state,
        "Execution Agent",
        {"sql": state["sql"]},
        {
            "ok": execution.ok,
            "returned_rows": execution.returned_rows,
            "error_type": execution.error_type,
        },
    )
    return _append_trace(
        state,
        "Execution Agent",
        status,
        detail,
        latency_ms=latency_ms,
        failure_reason="" if execution.ok else state["last_failure_reason"],
        input_summary={"sql": state["sql"]},
        output_summary={"ok": execution.ok, "returned_rows": execution.returned_rows, "error_type": execution.error_type},
    )


def _analytics_node(state: AgentGraphState) -> AgentGraphState:
    started_at = perf_counter()
    stored_connection = state["stored_connection"]
    if state["intent"] == "root_cause":
        payload = run_root_cause_workflow(
            connection_id=stored_connection.connection_id,
            database_url=stored_connection.database_url,
            schema_tables=state["schema_tables"],
            semantic_catalog=state["semantic_catalog"],
            question=state.get("resolved_question", state["question"]),
        )
        detail = "Ran root-cause diagnosis workflow."
    else:
        payload = run_analytics_workflow(
            connection_id=stored_connection.connection_id,
            database_url=stored_connection.database_url,
            schema_tables=state["schema_tables"],
            semantic_catalog=state["semantic_catalog"],
            question=state.get("resolved_question", state["question"]),
        )
        detail = "Ran analytics workflow with deterministic calculations."

    state["analysis_payload"] = payload
    state["results"] = payload["primary_results"]
    state["analysis_summary"] = payload["summary"]
    state["warnings"].extend(payload.get("warnings", []))
    latency_ms = int((perf_counter() - started_at) * 1000)
    _snapshot_node(
        state,
        "Analytics Agent",
        {"intent": state["intent"], "question": state.get("resolved_question", state["question"])},
        {"analysis_type": payload.get("analysis_type", ""), "result_rows": len(payload.get("primary_results", []))},
    )
    return _append_trace(
        state,
        "Analytics Agent",
        "completed",
        detail,
        latency_ms=latency_ms,
        input_summary={"intent": state["intent"], "question": state.get("resolved_question", state["question"])},
        output_summary={"analysis_type": payload.get("analysis_type", ""), "result_rows": len(payload.get("primary_results", []))},
    )


def _visualization_node(state: AgentGraphState) -> AgentGraphState:
    started_at = perf_counter()
    title = "Workflow Result" if state["intent"] == "sql_query" else "Workflow Analysis"
    if state.get("results"):
        chart = choose_chart_spec(state.get("results", []), title=title)
    else:
        chart = {
            "type": "table",
            "x_axis": "",
            "y_axis": "",
            "series": [],
            "series_column": "",
            "value_columns": [],
            "title": title,
            "subtitle": "",
            "reason": "No rows were available to visualize.",
            "orientation": "vertical",
            "point_limit_applied": False,
            "sort_applied": "",
            "format_hint": "",
            "warnings": [],
            "render_config": {},
        }
    state["chart"] = chart
    state["chart_type"] = chart["type"]
    latency_ms = int((perf_counter() - started_at) * 1000)
    _snapshot_node(
        state,
        "Visualization Agent",
        {"result_rows": len(state.get("results", []))},
        {"chart_type": chart["type"], "title": chart.get("title", "")},
    )
    return _append_trace(
        state,
        "Visualization Agent",
        "completed",
        f"Prepared a {chart['type']} visualization.",
        latency_ms=latency_ms,
        input_summary={"result_rows": len(state.get("results", []))},
        output_summary={"chart_type": chart["type"], "title": chart.get("title", "")},
    )


def _insight_node(state: AgentGraphState) -> AgentGraphState:
    started_at = perf_counter()
    if state["intent"] in {"analysis", "root_cause"}:
        insight_payload = _compute_analysis_insight_payload(state)
        detail = "Turned workflow findings into an insight summary."
    else:
        insight_payload, explanation_warnings = _compute_sql_insight_payload(state)
        state["warnings"].extend(explanation_warnings)
        detail = "Generated a business explanation for the workflow result."

    state["insight_payload"] = insight_payload
    latency_ms = int((perf_counter() - started_at) * 1000)
    _snapshot_node(
        state,
        "Insight Agent",
        {"intent": state["intent"], "result_rows": len(state.get("results", []))},
        {"summary": insight_payload.get("business_summary", ""), "analysis_type": insight_payload.get("analysis_type", "")},
    )
    return _append_trace(
        state,
        "Insight Agent",
        "completed",
        detail,
        latency_ms=latency_ms,
        input_summary={"intent": state["intent"], "result_rows": len(state.get("results", []))},
        output_summary={"summary": insight_payload.get("business_summary", ""), "analysis_type": insight_payload.get("analysis_type", "")},
    )


def _report_node(state: AgentGraphState) -> AgentGraphState:
    started_at = perf_counter()
    if state.get("needs_clarification"):
        summary = "The workflow needs one clarification before it can continue safely."
        key_findings = [state.get("clarification_question", "Please clarify the request.")]
        next_step = state.get("clarification_question", "Please clarify the request.")
        final_answer = f"{summary} {next_step}".strip()
    else:
        insight_payload = state.get("insight_payload", {})
        summary = insight_payload.get("business_summary", "") or state.get("analysis_summary", "") or "Workflow completed."
        key_findings = list(insight_payload.get("key_findings", []))
        next_step = insight_payload.get("next_recommended_question", "")
        final_answer = summary
        if key_findings:
            final_answer = f"{summary} " + " ".join(key_findings[:2])
    state["report_sections"] = {
        "summary": summary,
        "key_findings": key_findings,
        "recommended_next_step": next_step,
    }
    state["final_answer"] = final_answer.strip()
    latency_ms = int((perf_counter() - started_at) * 1000)
    _persist_run_state(state)
    _snapshot_node(
        state,
        "Report Agent",
        {"needs_clarification": state.get("needs_clarification", False)},
        {"final_answer": state["final_answer"], "state_persisted": state.get("state_persisted", False)},
    )
    return _append_trace(
        state,
        "Report Agent",
        "completed",
        "Compiled the final workflow response and persisted run state.",
        latency_ms=latency_ms,
        input_summary={"needs_clarification": state.get("needs_clarification", False)},
        output_summary={"final_answer": state["final_answer"], "state_persisted": state.get("state_persisted", False)},
    )


def _graph_next_after_intent(state: AgentGraphState) -> str:
    return "Schema Agent"


def _graph_next_after_schema(state: AgentGraphState) -> str:
    return "Clarification Agent"


def _graph_next_after_clarification(state: AgentGraphState) -> str:
    if state.get("needs_clarification"):
        return "Report Agent"
    if state["intent"] == "sql_query":
        return "SQL Agent"
    return "Analytics Agent"


def _graph_next_after_sql(state: AgentGraphState) -> str:
    if state.get("needs_clarification"):
        return "Report Agent"
    return "Validation Agent"


def _graph_next_after_validation(state: AgentGraphState) -> str:
    if state.get("repair_needed"):
        return "SQL Repair Agent"
    return "Execution Agent"


def _graph_next_after_repair(state: AgentGraphState) -> str:
    if state.get("needs_clarification"):
        return "Report Agent"
    if state.get("repair_needed"):
        return "Report Agent"
    return "Validation Agent"


def _graph_next_after_execution(state: AgentGraphState) -> str:
    if state.get("repairable_execution_failure") and state.get("retry_counts", {}).get("SQL Repair Agent", 0) < MAX_REPAIR_ATTEMPTS:
        return "SQL Repair Agent"
    if state.get("last_execution_error_type"):
        return "Report Agent"
    return "Visualization Agent"


def _graph_next_after_visualization(state: AgentGraphState) -> str:
    return "Insight Agent"


def _build_langgraph_app():
    if StateGraph is None:
        return None

    graph = StateGraph(AgentGraphState)
    graph.add_node("Intent Agent", _intent_node)
    graph.add_node("Schema Agent", _load_context)
    graph.add_node("Clarification Agent", _clarification_node)
    graph.add_node("SQL Agent", _sql_node)
    graph.add_node("Validation Agent", _validation_node)
    graph.add_node("SQL Repair Agent", _sql_repair_node)
    graph.add_node("Execution Agent", _execution_node)
    graph.add_node("Analytics Agent", _analytics_node)
    graph.add_node("Visualization Agent", _visualization_node)
    graph.add_node("Insight Agent", _insight_node)
    graph.add_node("Report Agent", _report_node)

    graph.add_edge(START, "Intent Agent")
    graph.add_conditional_edges("Intent Agent", _graph_next_after_intent, {"Schema Agent": "Schema Agent"})
    graph.add_conditional_edges("Schema Agent", _graph_next_after_schema, {"Clarification Agent": "Clarification Agent"})
    graph.add_conditional_edges(
        "Clarification Agent",
        _graph_next_after_clarification,
        {
            "Report Agent": "Report Agent",
            "SQL Agent": "SQL Agent",
            "Analytics Agent": "Analytics Agent",
        },
    )
    graph.add_conditional_edges(
        "SQL Agent",
        _graph_next_after_sql,
        {
            "Report Agent": "Report Agent",
            "Validation Agent": "Validation Agent",
        },
    )
    graph.add_conditional_edges(
        "Validation Agent",
        _graph_next_after_validation,
        {
            "SQL Repair Agent": "SQL Repair Agent",
            "Execution Agent": "Execution Agent",
        },
    )
    graph.add_conditional_edges(
        "SQL Repair Agent",
        _graph_next_after_repair,
        {
            "Report Agent": "Report Agent",
            "Validation Agent": "Validation Agent",
        },
    )
    graph.add_conditional_edges(
        "Execution Agent",
        _graph_next_after_execution,
        {
            "SQL Repair Agent": "SQL Repair Agent",
            "Report Agent": "Report Agent",
            "Visualization Agent": "Visualization Agent",
        },
    )
    graph.add_edge("Analytics Agent", "Visualization Agent")
    graph.add_conditional_edges("Visualization Agent", _graph_next_after_visualization, {"Insight Agent": "Insight Agent"})
    graph.add_edge("Insight Agent", "Report Agent")
    graph.add_edge("Report Agent", END)
    return graph.compile()


_LANGGRAPH_APP = _build_langgraph_app()


def _merge_parallel_state(base_state: AgentGraphState, chart_state: AgentGraphState, insight_state: AgentGraphState) -> AgentGraphState:
    base_state["chart"] = chart_state.get("chart", {})
    base_state["chart_type"] = chart_state.get("chart_type", "table")
    base_state["insight_payload"] = insight_state.get("insight_payload", {})
    base_state["warnings"] = list(base_state.get("warnings", [])) + [
        warning for warning in insight_state.get("warnings", []) if warning not in base_state.get("warnings", [])
    ]
    base_state["trace"] = list(base_state.get("trace", [])) + chart_state.get("trace", []) + insight_state.get("trace", [])
    base_state["total_latency_ms"] = int(base_state.get("total_latency_ms", 0)) + int(chart_state.get("total_latency_ms", 0)) + int(
        insight_state.get("total_latency_ms", 0)
    )
    base_state["path_taken"] = [step["node"] for step in base_state["trace"] if step["status"] in {"completed", "clarification", "repaired"}]
    node_snapshots = dict(base_state.get("node_snapshots", {}))
    node_snapshots.update(chart_state.get("node_snapshots", {}))
    node_snapshots.update(insight_state.get("node_snapshots", {}))
    base_state["node_snapshots"] = node_snapshots
    return base_state


def _run_parallel_visualization_and_insight(state: AgentGraphState) -> AgentGraphState:
    chart_input = dict(state)
    chart_input["trace"] = []
    chart_input["node_snapshots"] = {}
    chart_input["total_latency_ms"] = 0
    insight_input = dict(state)
    insight_input["trace"] = []
    insight_input["node_snapshots"] = {}
    insight_input["total_latency_ms"] = 0
    with ThreadPoolExecutor(max_workers=2) as executor:
        chart_future = executor.submit(_visualization_node, chart_input)
        insight_future = executor.submit(_insight_node, insight_input)
        chart_state = chart_future.result()
        insight_state = insight_future.result()
    return _merge_parallel_state(state, chart_state, insight_state)


def _run_fallback_workflow(initial_state: AgentGraphState) -> AgentGraphState:
    state = dict(initial_state)
    state = _intent_node(state)
    state = _load_context(state)
    state = _clarification_node(state)
    if state.get("needs_clarification"):
        return _report_node(state)

    if state["intent"] == "sql_query":
        state = _sql_node(state)
        if state.get("needs_clarification"):
            return _report_node(state)
        state = _validation_node(state)
        while state.get("repair_needed"):
            state = _sql_repair_node(state)
            if state.get("needs_clarification") or state.get("repair_needed"):
                break
            state = _validation_node(state)
        if state.get("needs_clarification"):
            return _report_node(state)
        if state.get("repair_needed"):
            state["final_answer"] = state.get("last_failure_reason", "The workflow could not repair the SQL safely.")
            return _report_node(state)
        state = _execution_node(state)
        if state.get("repairable_execution_failure") and state.get("retry_counts", {}).get("SQL Repair Agent", 0) < MAX_REPAIR_ATTEMPTS:
            state = _sql_repair_node(state)
            if not state.get("needs_clarification") and not state.get("repair_needed"):
                state = _validation_node(state)
                if not state.get("repair_needed"):
                    state = _execution_node(state)
        if state.get("last_execution_error_type"):
            state["final_answer"] = state.get("last_failure_reason", "The workflow could not execute the SQL safely.")
            return _report_node(state)
        state = _run_parallel_visualization_and_insight(state)
        return _report_node(state)

    state = _analytics_node(state)
    state = _run_parallel_visualization_and_insight(state)
    return _report_node(state)


def run_multi_agent_workflow(connection_id: str, question: str) -> dict[str, Any]:
    initial_state: AgentGraphState = {
        "run_id": str(uuid4()),
        "connection_id": connection_id,
        "question": question,
        "graph_runtime": "langgraph" if _LANGGRAPH_APP is not None else "fallback",
        "graph_version": AGENT_GRAPH_VERSION,
        "warnings": [],
        "assumptions": [],
        "trace": [],
        "retry_counts": {},
        "node_snapshots": {},
        "path_taken": [],
        "total_latency_ms": 0,
        "needs_clarification": False,
        "clarification_question": "",
        "repair_needed": False,
        "repairable_execution_failure": False,
        "no_rows_returned": False,
        "last_failure_reason": "",
        "last_execution_error_type": "",
        "last_execution_error_message": "",
        "state_persisted": False,
    }

    if _LANGGRAPH_APP is not None:
        state = _LANGGRAPH_APP.invoke(initial_state)
    else:
        state = _run_fallback_workflow(initial_state)

    return {
        "run_id": state["run_id"],
        "graph_runtime": state.get("graph_runtime", "fallback"),
        "graph_version": state.get("graph_version", AGENT_GRAPH_VERSION),
        "intent": state.get("intent", ""),
        "final_answer": state.get("final_answer", ""),
        "chart": state.get("chart", {"type": "table", "render_config": {}}),
        "sql": state.get("sql", ""),
        "results": state.get("results", []),
        "analysis_summary": state.get("analysis_summary", ""),
        "trace": state.get("trace", []),
        "warnings": state.get("warnings", []),
        "needs_clarification": state.get("needs_clarification", False),
        "clarification_question": state.get("clarification_question", ""),
        "report_sections": state.get("report_sections", {}),
        "path_taken": state.get("path_taken", []),
        "retry_counts": state.get("retry_counts", {}),
        "total_latency_ms": state.get("total_latency_ms", 0),
        "state_persisted": state.get("state_persisted", False),
    }
