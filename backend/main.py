import json
from time import perf_counter
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from backend.config import settings
from backend.schemas import (
    AnalyzeRequest,
    AnalyzeResponse,
    AskRequest,
    AskResponse,
    ConnectDatabaseRequest,
    ConnectDatabaseResponse,
    DatabaseTestRequest,
    DatabaseTestResponse,
    HealthResponse,
    GetSemanticCatalogRequest,
    GetMetricRequest,
    GetPromptDebugRequest,
    ExecuteSQLRequest,
    ExecuteSQLResponse,
    ExplainResultsRequest,
    ExplainResultsResponse,
    ExplainSQLRequest,
    ExplainSQLResponse,
    EvaluationFixtureResponse,
    EvaluationCasesResponse,
    EvaluationCaseRecord,
    RunEvaluationRequest,
    RunEvaluationResponse,
    EvaluationSummary,
    EvaluationWorkflowSummary,
    EvaluationCaseResult,
    EvaluationReportsResponse,
    EvaluationReportRecord,
    EvaluationComparisonResponse,
    FeedbackRequest,
    FeedbackRecordsResponse,
    FeedbackResponse,
    FeedbackSummaryBucket,
    FeedbackSummaryRequest,
    FeedbackSummaryResponse,
    FeedbackExportResponse,
    VisualizeResultsRequest,
    VisualizeResultsResponse,
    ValidateSQLRequest,
    ValidateSQLResponse,
    ModelTestRequest,
    ModelTestResponse,
    MultiAgentRequest,
    MultiAgentResponse,
    MetricLookupResponse,
    PromptDebugResponse,
    RootCauseRequest,
    RootCauseResponse,
    ScanSchemaRequest,
    ScanSchemaResponse,
    SemanticCatalogResponse,
)
from backend.services.agent_graph import run_multi_agent_workflow
from backend.services.analytics import run_analytics_workflow, run_root_cause_workflow
from backend.services.explanation import build_explanation_cache_key, generate_result_explanation
from backend.services.evaluation import (
    build_feedback_evaluation_cases,
    compare_evaluation_reports,
    filter_cases,
    get_latest_failed_case_ids,
    list_evaluation_reports,
    load_evaluation_report,
    load_evaluation_cases,
    run_evaluation_cases,
)
from backend.services.feedback_store import feedback_store
from backend.services.logging_utils import configure_logging, get_logger, log_application_event
from backend.services.ask import (
    build_question_prompt,
    build_prompt_payload,
    derive_relevant_context,
    normalize_model_payload,
    PROMPT_VERSION,
)
from backend.services.catalog import load_semantic_catalog, lookup_metric, validate_semantic_catalog
from backend.services.connection_store import connection_store
from backend.services.database import (
    build_database_url,
    scan_database_schema,
    test_database_connection,
)
from backend.services.execution import (
    execute_validated_sql,
    explain_validated_sql,
)
from backend.services.model import generate_local_model_response, parse_json_response, test_local_model
from backend.services.sql_validator import validate_sql_against_schema
from backend.services.tracking import track_workflow_event
from backend.services.visualization import choose_chart_spec

configure_logging(level=settings.log_level, use_json=settings.log_json)
logger = get_logger(__name__)

app = FastAPI(
    title=settings.app_name,
    description="Local-first analytics assistant for enterprise data with SQL generation, validation, execution, analysis, feedback, and evaluation workflows.",
    version="1.0.0",
)


def _json_error_response(status_code: int, message: str, request_id: str) -> JSONResponse:
    return JSONResponse(
        status_code=status_code,
        content={
            "ok": False,
            "detail": message,
            "error": {
                "message": message,
                "request_id": request_id,
                "status_code": status_code,
            },
        },
    )


@app.middleware("http")
async def request_logging_middleware(request: Request, call_next):
    request_id = request.headers.get("x-request-id", str(uuid4()))
    request.state.request_id = request_id
    started_at = perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        latency_ms = int((perf_counter() - started_at) * 1000)
        logger.exception(
            "request_failed",
            extra={
                "request_id": request_id,
                "path": request.url.path,
                "method": request.method,
                "latency_ms": latency_ms,
            },
        )
        raise
    latency_ms = int((perf_counter() - started_at) * 1000)
    response.headers["X-Request-ID"] = request_id
    logger.info(
        "request_completed",
        extra={
            "request_id": request_id,
            "path": request.url.path,
            "method": request.method,
            "status_code": response.status_code,
            "latency_ms": latency_ms,
        },
    )
    return response


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException) -> JSONResponse:
    logger.warning(
        "http_exception",
        extra={
            "request_id": getattr(request.state, "request_id", ""),
            "path": request.url.path,
            "method": request.method,
            "status_code": exc.status_code,
            "details": {"detail": exc.detail},
        },
    )
    return _json_error_response(exc.status_code, str(exc.detail), getattr(request.state, "request_id", ""))


@app.exception_handler(RequestValidationError)
async def validation_exception_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    logger.warning(
        "request_validation_failed",
        extra={
            "request_id": getattr(request.state, "request_id", ""),
            "path": request.url.path,
            "method": request.method,
            "status_code": 422,
            "details": {"errors": exc.errors()},
        },
    )
    return _json_error_response(422, "Request validation failed.", getattr(request.state, "request_id", ""))


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception(
        "unhandled_exception",
        extra={
            "request_id": getattr(request.state, "request_id", ""),
            "path": request.url.path,
            "method": request.method,
        },
    )
    return _json_error_response(500, "Internal server error.", getattr(request.state, "request_id", ""))


@app.get("/evaluation-cases", response_model=EvaluationCasesResponse)
def evaluation_cases() -> EvaluationCasesResponse:
    cases = load_evaluation_cases(settings.evaluation_cases_path)
    return EvaluationCasesResponse(
        ok=True,
        cases=[
            EvaluationCaseRecord(
                id=case["id"],
                workflow_type=case["workflow_type"],
                question=case["question"],
                tags=case.get("tags", []),
                expected_chart_type=case.get("expected_chart_type", ""),
                should_clarify=bool(case.get("should_clarify", False)),
                should_block=bool(case.get("should_block", False)),
            )
            for case in cases
        ],
    )


@app.post("/run-evaluation", response_model=RunEvaluationResponse)
def run_evaluation(payload: RunEvaluationRequest) -> RunEvaluationResponse:
    stored_connection = connection_store.get(payload.connection_id)
    if stored_connection is None:
        raise HTTPException(status_code=404, detail="Connection not found or expired.")
    if stored_connection.schema_cache is None:
        raise HTTPException(status_code=400, detail="Schema has not been scanned yet for this connection.")

    cases = load_evaluation_cases(settings.evaluation_cases_path)
    failed_case_ids: set[str] | None = None
    if payload.regression_mode == "failed_only":
        failed_case_ids = get_latest_failed_case_ids(settings.evaluation_reports_dir)
        if not failed_case_ids:
            raise HTTPException(status_code=400, detail="No prior failed evaluation cases are available yet.")
    cases = filter_cases(cases, workflow_type=payload.workflow_type, tags=payload.tags, case_ids=failed_case_ids)

    if payload.include_feedback_fixtures or payload.regression_mode == "feedback_only":
        feedback_cases = build_feedback_evaluation_cases(feedback_store.build_evaluation_fixtures())
        feedback_cases = filter_cases(feedback_cases, workflow_type=payload.workflow_type, tags=payload.tags)
        if payload.regression_mode == "feedback_only":
            cases = feedback_cases
        else:
            cases.extend(feedback_cases)

    if not cases:
        raise HTTPException(status_code=400, detail="No evaluation cases matched the selected filters.")

    client = TestClient(app)

    def runner(case: dict[str, object]) -> tuple[int, dict[str, object], str, int]:
        workflow_type = str(case["workflow_type"])
        path = {
            "ask": "/ask",
            "analysis": "/analyze",
            "root_cause": "/root-cause",
            "multi_agent": "/multi-agent",
        }[workflow_type]
        request_payload: dict[str, object] = {
            "connection_id": payload.connection_id,
            "question": case["question"],
        }
        if workflow_type == "root_cause":
            request_payload["period_grain"] = str(case.get("period_grain", "month"))
            request_payload["period_label"] = str(case.get("period_label", ""))
            request_payload["period_year"] = case.get("period_year")

        started_at = perf_counter()
        response = client.post(path, json=request_payload)
        latency_ms = int((perf_counter() - started_at) * 1000)
        try:
            response_payload = response.json()
        except ValueError:
            response_payload = {}
        error_detail = ""
        if response.status_code >= 400:
            error_detail = str(response_payload.get("detail", response.text))
        return response.status_code, response_payload, error_detail, latency_ms

    evaluation = run_evaluation_cases(cases=cases, runner=runner, reports_dir=settings.evaluation_reports_dir)
    log_application_event(
        logger,
        "evaluation_run_completed",
        run_id=evaluation["run_id"],
        workflow_type=payload.workflow_type or "all",
        total_cases=evaluation["summary"]["total_cases"],
        benchmark_pass_rate=evaluation["summary"]["benchmark_pass_rate"],
    )
    track_workflow_event(
        run_name="evaluation_run",
        params={
            "workflow_type": payload.workflow_type or "all",
            "regression_mode": payload.regression_mode,
            "include_feedback_fixtures": payload.include_feedback_fixtures,
            "tags": ",".join(payload.tags),
        },
        metrics={
            "total_cases": float(evaluation["summary"]["total_cases"]),
            "sql_validity_rate": float(evaluation["summary"]["sql_validity_rate"]),
            "execution_success_rate": float(evaluation["summary"]["execution_success_rate"]),
            "answer_accuracy": float(evaluation["summary"]["answer_accuracy"]),
            "benchmark_pass_rate": float(evaluation["summary"]["benchmark_pass_rate"]),
            "average_latency_ms": float(evaluation["summary"]["average_latency_ms"]),
        },
        tags={"run_id": evaluation["run_id"], "prompt_version": PROMPT_VERSION},
    )
    return RunEvaluationResponse(
        ok=True,
        run_id=evaluation["run_id"],
        summary=EvaluationSummary(
            total_cases=evaluation["summary"]["total_cases"],
            sql_validity_rate=evaluation["summary"]["sql_validity_rate"],
            execution_success_rate=evaluation["summary"]["execution_success_rate"],
            answer_accuracy=evaluation["summary"]["answer_accuracy"],
            chart_correctness=evaluation["summary"]["chart_correctness"],
            average_latency_ms=evaluation["summary"]["average_latency_ms"],
            latency_p50_ms=evaluation["summary"]["latency_p50_ms"],
            latency_p95_ms=evaluation["summary"]["latency_p95_ms"],
            unsafe_query_block_rate=evaluation["summary"]["unsafe_query_block_rate"],
            clarification_correctness_rate=evaluation["summary"]["clarification_correctness_rate"],
            benchmark_pass_rate=evaluation["summary"]["benchmark_pass_rate"],
            by_workflow={
                workflow_type: EvaluationWorkflowSummary(**values)
                for workflow_type, values in evaluation["summary"]["by_workflow"].items()
            },
        ),
        report_paths=evaluation.get("report_paths", {}),
        results=[EvaluationCaseResult(**result) for result in evaluation["results"]],
    )


@app.get("/evaluation-reports", response_model=EvaluationReportsResponse)
def evaluation_reports() -> EvaluationReportsResponse:
    reports = list_evaluation_reports(settings.evaluation_reports_dir)
    return EvaluationReportsResponse(
        ok=True,
        reports=[EvaluationReportRecord(**report) for report in reports],
    )


@app.get("/evaluation-compare", response_model=EvaluationComparisonResponse)
def evaluation_compare(baseline_run_id: str = "", candidate_run_id: str = "") -> EvaluationComparisonResponse:
    reports = list_evaluation_reports(settings.evaluation_reports_dir, limit=2)
    if not baseline_run_id or not candidate_run_id:
        if len(reports) < 2:
            raise HTTPException(status_code=400, detail="At least two saved evaluation reports are required for comparison.")
        candidate_run_id = candidate_run_id or reports[0]["run_id"]
        baseline_run_id = baseline_run_id or reports[1]["run_id"]

    baseline_report = load_evaluation_report(settings.evaluation_reports_dir, baseline_run_id)
    candidate_report = load_evaluation_report(settings.evaluation_reports_dir, candidate_run_id)
    if baseline_report is None or candidate_report is None:
        raise HTTPException(status_code=404, detail="One or both evaluation reports were not found.")

    comparison = compare_evaluation_reports(baseline_report, candidate_report)
    return EvaluationComparisonResponse(ok=True, **comparison)


@app.post("/feedback-summary", response_model=FeedbackSummaryResponse)
def feedback_summary(payload: FeedbackSummaryRequest) -> FeedbackSummaryResponse:
    summary = feedback_store.summarize_feedback(workflow_type=payload.workflow_type)
    return FeedbackSummaryResponse(
        ok=True,
        total_feedback=summary["total_feedback"],
        latest_feedback_entries=summary["latest_feedback_entries"],
        helpful_rate=summary["helpful_rate"],
        incorrect_rate=summary["incorrect_rate"],
        by_workflow=summary["by_workflow"],
        by_label=[FeedbackSummaryBucket(**bucket) for bucket in summary["by_label"]],
        correction_count=summary["correction_count"],
    )


@app.get("/feedback-records", response_model=FeedbackRecordsResponse)
def feedback_records(workflow_type: str = "", feedback_label: str = "", limit: int = 100) -> FeedbackRecordsResponse:
    records = feedback_store.list_feedback(
        workflow_type=workflow_type,
        feedback_label=feedback_label,
        limit=limit,
    )
    return FeedbackRecordsResponse(ok=True, records=[record.__dict__ for record in records])


@app.get("/feedback-export", response_model=FeedbackExportResponse)
def feedback_export(export_format: str = "csv", workflow_type: str = "") -> FeedbackExportResponse:
    normalized_format = export_format.lower()
    if normalized_format not in {"csv", "json"}:
        raise HTTPException(status_code=400, detail="Export format must be csv or json.")
    content = feedback_store.export_feedback(export_format=normalized_format, workflow_type=workflow_type)
    return FeedbackExportResponse(ok=True, format=normalized_format, content=content)


@app.get("/feedback-evaluation-fixtures", response_model=EvaluationFixtureResponse)
def feedback_evaluation_fixtures() -> EvaluationFixtureResponse:
    return EvaluationFixtureResponse(ok=True, fixtures=feedback_store.build_evaluation_fixtures())


@app.post("/feedback", response_model=FeedbackResponse)
def submit_feedback(payload: FeedbackRequest) -> FeedbackResponse:
    entry = feedback_store.save_feedback(
        connection_id=payload.connection_id,
        run_id=payload.run_id,
        workflow_type=payload.workflow_type,
        feedback_label=payload.feedback_label,
        question=payload.question,
        generated_sql=payload.generated_sql,
        final_answer=payload.final_answer,
        user_note=payload.user_note,
        corrected_sql=payload.corrected_sql,
        error_message=payload.error_message,
        prompt_version=payload.prompt_version,
        graph_version=payload.graph_version,
        metadata=payload.metadata,
    )
    return FeedbackResponse(
        ok=True,
        feedback_id=entry.feedback_id,
        run_id=entry.run_id,
        workflow_type=entry.workflow_type,
        feedback_label=entry.feedback_label,
    )


@app.get("/health", response_model=HealthResponse)
def health_check() -> HealthResponse:
    return HealthResponse(status="ok", service=settings.app_name)


@app.post("/database/test", response_model=DatabaseTestResponse)
def database_test(payload: DatabaseTestRequest) -> DatabaseTestResponse:
    ok, message = test_database_connection(payload.database_url)
    if not ok:
        raise HTTPException(status_code=400, detail=message)
    return DatabaseTestResponse(ok=True, message=message)


@app.post("/connect-database", response_model=ConnectDatabaseResponse)
def connect_database(payload: ConnectDatabaseRequest) -> ConnectDatabaseResponse:
    if payload.database_type != "postgresql":
        raise HTTPException(status_code=400, detail="Only PostgreSQL is supported right now.")

    database_url = build_database_url(payload.model_dump())
    ok, message = test_database_connection(database_url)
    if not ok:
        raise HTTPException(status_code=400, detail=message)

    stored_connection = connection_store.save(
        database_type=payload.database_type,
        host=payload.host,
        port=payload.port,
        database_name=payload.database_name,
        username=payload.username,
        database_url=database_url,
    )
    log_application_event(
        logger,
        "database_connected",
        connection_id=stored_connection.connection_id,
        database_type=stored_connection.database_type,
        host=stored_connection.host,
        database_name=stored_connection.database_name,
    )

    return ConnectDatabaseResponse(
        ok=True,
        message="Connected successfully",
        connection_id=stored_connection.connection_id,
        database_type=stored_connection.database_type,
        host=stored_connection.host,
        port=stored_connection.port,
        database_name=stored_connection.database_name,
        username=stored_connection.username,
    )


@app.post("/scan-schema", response_model=ScanSchemaResponse)
def scan_schema(payload: ScanSchemaRequest) -> ScanSchemaResponse:
    stored_connection = connection_store.get(payload.connection_id)
    if stored_connection is None:
        raise HTTPException(status_code=404, detail="Connection not found or expired.")

    if stored_connection.schema_cache is not None and not payload.refresh:
        return ScanSchemaResponse(
            ok=True,
            connection_id=stored_connection.connection_id,
            database_type=stored_connection.database_type,
            tables=stored_connection.schema_cache,
            cached=True,
        )

    try:
        tables = scan_database_schema(stored_connection.database_url)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Schema scan failed: {exc}") from exc

    connection_store.set_schema_cache(stored_connection.connection_id, tables)

    return ScanSchemaResponse(
        ok=True,
        connection_id=stored_connection.connection_id,
        database_type=stored_connection.database_type,
        tables=tables,
        cached=False,
    )


@app.post("/semantic-catalog", response_model=SemanticCatalogResponse)
def get_semantic_catalog(payload: GetSemanticCatalogRequest) -> SemanticCatalogResponse:
    stored_connection = connection_store.get(payload.connection_id)
    if stored_connection is None:
        raise HTTPException(status_code=404, detail="Connection not found or expired.")
    if stored_connection.schema_cache is None:
        raise HTTPException(
            status_code=400,
            detail="Schema has not been scanned yet for this connection.",
        )

    catalog = load_semantic_catalog()
    validation = validate_semantic_catalog(catalog, stored_connection.schema_cache)

    return SemanticCatalogResponse(
        ok=True,
        connection_id=stored_connection.connection_id,
        tables=catalog.get("tables", {}),
        columns=catalog.get("columns", {}),
        metrics=catalog.get("metrics", {}),
        synonyms=catalog.get("synonyms", {}),
        validation=validation,
    )


@app.post("/metric-definition", response_model=MetricLookupResponse)
def get_metric_definition(payload: GetMetricRequest) -> MetricLookupResponse:
    stored_connection = connection_store.get(payload.connection_id)
    if stored_connection is None:
        raise HTTPException(status_code=404, detail="Connection not found or expired.")
    if stored_connection.schema_cache is None:
        raise HTTPException(
            status_code=400,
            detail="Schema has not been scanned yet for this connection.",
        )

    catalog = load_semantic_catalog()
    metric_match = lookup_metric(catalog, payload.metric_name)
    if metric_match is None:
        raise HTTPException(status_code=404, detail=f"Metric '{payload.metric_name}' was not found.")

    resolved_name, metric = metric_match
    return MetricLookupResponse(
        ok=True,
        connection_id=stored_connection.connection_id,
        metric_name=resolved_name,
        definition=metric["definition"],
        formula=metric["formula"],
        tables=metric["tables"],
    )


@app.post("/prompt-debug", response_model=PromptDebugResponse)
def get_prompt_debug(payload: GetPromptDebugRequest) -> PromptDebugResponse:
    stored_connection = connection_store.get(payload.connection_id)
    if stored_connection is None:
        raise HTTPException(status_code=404, detail="Connection not found or expired.")
    if stored_connection.schema_cache is None:
        raise HTTPException(
            status_code=400,
            detail="Schema has not been scanned yet for this connection.",
        )

    semantic_catalog = load_semantic_catalog()
    prompt_payload = build_prompt_payload(
        question=payload.question,
        schema_tables=stored_connection.schema_cache,
        semantic_catalog=semantic_catalog,
    )

    return PromptDebugResponse(
        ok=True,
        connection_id=stored_connection.connection_id,
        question=payload.question,
        prompt_version=prompt_payload["prompt_version"],
        selected_examples=[example["name"] for example in prompt_payload["few_shot_examples"]],
        relevant_tables=prompt_payload["relevant_tables"],
        matched_metrics=prompt_payload["matched_metrics"],
        prompt=json.dumps(prompt_payload, indent=2),
    )


@app.post("/validate-sql", response_model=ValidateSQLResponse)
def validate_sql(payload: ValidateSQLRequest) -> ValidateSQLResponse:
    stored_connection = connection_store.get(payload.connection_id)
    if stored_connection is None:
        raise HTTPException(status_code=404, detail="Connection not found or expired.")
    if stored_connection.schema_cache is None:
        raise HTTPException(
            status_code=400,
            detail="Schema has not been scanned yet for this connection.",
        )

    validation = validate_sql_against_schema(
        sql=payload.sql,
        schema_tables=stored_connection.schema_cache,
        max_rows=settings.max_result_rows,
    )
    return ValidateSQLResponse(
        ok=True,
        connection_id=stored_connection.connection_id,
        validation=validation,
    )


@app.post("/execute-sql", response_model=ExecuteSQLResponse)
def execute_sql(payload: ExecuteSQLRequest) -> ExecuteSQLResponse:
    stored_connection = connection_store.get(payload.connection_id)
    if stored_connection is None:
        raise HTTPException(status_code=404, detail="Connection not found or expired.")
    if stored_connection.schema_cache is None:
        raise HTTPException(
            status_code=400,
            detail="Schema has not been scanned yet for this connection.",
        )

    validation = validate_sql_against_schema(
        sql=payload.sql,
        schema_tables=stored_connection.schema_cache,
        max_rows=settings.max_result_rows,
    )
    if not validation.safe:
        raise HTTPException(status_code=400, detail=validation.blocked_reason)

    cached_execution = connection_store.get_cached_query_result(
        stored_connection.connection_id,
        f"{validation.normalized_sql}|{payload.page}|{payload.page_size}",
    )
    execution = execute_validated_sql(
        stored_connection.database_url,
        validation.normalized_sql,
        page=payload.page,
        page_size=payload.page_size,
        max_rows=settings.max_result_rows,
        max_columns=settings.max_result_columns,
        timeout_ms=settings.query_timeout_ms,
        row_limit_applied=validation.row_limit_applied,
        cached_result=cached_execution,
    )
    if execution.ok and not execution.cache_hit:
        connection_store.set_cached_query_result(
            stored_connection.connection_id,
            f"{validation.normalized_sql}|{payload.page}|{payload.page_size}",
            execution,
            max_cache_size=settings.query_cache_size,
        )
    if not execution.ok:
        if execution.error_type == "timeout":
            raise HTTPException(status_code=400, detail="SQL execution timed out after 30 seconds.")
        raise HTTPException(status_code=400, detail=f"SQL execution {execution.error_type} error: {execution.error_message}")

    return ExecuteSQLResponse(
        ok=True,
        connection_id=stored_connection.connection_id,
        sql=validation.normalized_sql,
        validation=validation,
        execution=execution,
    )


@app.post("/explain-sql", response_model=ExplainSQLResponse)
def explain_sql(payload: ExplainSQLRequest) -> ExplainSQLResponse:
    stored_connection = connection_store.get(payload.connection_id)
    if stored_connection is None:
        raise HTTPException(status_code=404, detail="Connection not found or expired.")
    if stored_connection.schema_cache is None:
        raise HTTPException(
            status_code=400,
            detail="Schema has not been scanned yet for this connection.",
        )

    validation = validate_sql_against_schema(
        sql=payload.sql,
        schema_tables=stored_connection.schema_cache,
        max_rows=settings.max_result_rows,
    )
    if not validation.safe:
        raise HTTPException(status_code=400, detail=validation.blocked_reason)

    ok, plan_lines, error_message = explain_validated_sql(
        stored_connection.database_url,
        validation.normalized_sql,
        timeout_ms=settings.query_timeout_ms,
    )
    if not ok:
        raise HTTPException(status_code=400, detail=f"EXPLAIN failed: {error_message}")

    return ExplainSQLResponse(
        ok=True,
        connection_id=stored_connection.connection_id,
        sql=validation.normalized_sql,
        validation=validation,
        explain_plan=plan_lines,
    )


@app.post("/explain-results", response_model=ExplainResultsResponse)
def explain_results(payload: ExplainResultsRequest) -> ExplainResultsResponse:
    stored_connection = connection_store.get(payload.connection_id)
    if stored_connection is None:
        raise HTTPException(status_code=404, detail="Connection not found or expired.")
    if stored_connection.schema_cache is None:
        raise HTTPException(
            status_code=400,
            detail="Schema has not been scanned yet for this connection.",
        )

    semantic_catalog = load_semantic_catalog()
    context = derive_relevant_context(
        question=payload.question,
        schema_tables=stored_connection.schema_cache,
        semantic_catalog=semantic_catalog,
    )
    cache_key = build_explanation_cache_key(
        question=payload.question,
        sql=payload.sql,
        results=payload.results,
        chart_type=payload.chart_type,
    )
    explanation = None if payload.refresh else connection_store.get_cached_query_result(
        stored_connection.connection_id,
        cache_key,
    )
    warnings: list[str] = []
    if explanation is None:
        explanation, warnings = generate_result_explanation(
            base_url=settings.ollama_base_url,
            model=settings.ollama_model,
            question=payload.question,
            sql=payload.sql,
            results=payload.results,
            semantic_catalog=semantic_catalog,
            matched_metrics=context["matched_metrics"],
            chart_type=payload.chart_type,
        )
        connection_store.set_cached_query_result(
            stored_connection.connection_id,
            cache_key,
            explanation,
            max_cache_size=settings.query_cache_size,
        )
    else:
        explanation = dict(explanation)
        explanation["cache_hit"] = True
    if warnings:
        explanation["possible_reasons"] = explanation.get("possible_reasons", []) + warnings

    return ExplainResultsResponse(
        ok=True,
        connection_id=stored_connection.connection_id,
        question=payload.question,
        sql=payload.sql,
        explanation=explanation,
    )


@app.post("/visualize-results", response_model=VisualizeResultsResponse)
def visualize_results(payload: VisualizeResultsRequest) -> VisualizeResultsResponse:
    stored_connection = connection_store.get(payload.connection_id)
    if stored_connection is None:
        raise HTTPException(status_code=404, detail="Connection not found or expired.")
    if stored_connection.schema_cache is None:
        raise HTTPException(
            status_code=400,
            detail="Schema has not been scanned yet for this connection.",
        )

    chart = choose_chart_spec(payload.results, title=payload.title)
    return VisualizeResultsResponse(
        ok=True,
        connection_id=stored_connection.connection_id,
        chart=chart,
    )


@app.post("/analyze", response_model=AnalyzeResponse)
def analyze_question(payload: AnalyzeRequest) -> AnalyzeResponse:
    stored_connection = connection_store.get(payload.connection_id)
    if stored_connection is None:
        raise HTTPException(status_code=404, detail="Connection not found or expired.")
    if stored_connection.schema_cache is None:
        raise HTTPException(
            status_code=400,
            detail="Schema has not been scanned yet for this connection.",
        )

    semantic_catalog = load_semantic_catalog()
    run_id = str(uuid4())
    try:
        analysis = run_analytics_workflow(
            connection_id=stored_connection.connection_id,
            database_url=stored_connection.database_url,
            schema_tables=stored_connection.schema_cache,
            semantic_catalog=semantic_catalog,
            question=payload.question,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    log_application_event(
        logger,
        "analysis_completed",
        run_id=run_id,
        question=payload.question,
        analysis_type=analysis["analysis_type"],
        metric_name=analysis["metric_name"],
        status="ok",
    )
    track_workflow_event(
        run_name="analysis",
        params={"model_name": settings.ollama_model, "question": payload.question},
        metrics={
            "warnings_count": float(len(analysis["warnings"])),
            "result_rows": float(len(analysis["primary_results"])),
        },
        tags={"run_id": run_id, "workflow_type": "analysis", "analysis_type": analysis["analysis_type"]},
    )

    return AnalyzeResponse(
        ok=True,
        connection_id=stored_connection.connection_id,
        run_id=run_id,
        question=payload.question,
        analysis_type=analysis["analysis_type"],
        metric_name=analysis["metric_name"],
        summary=analysis["summary"],
        key_findings=analysis["key_findings"],
        calculated_metrics=analysis["calculated_metrics"],
        drivers=analysis["drivers"],
        primary_results=analysis["primary_results"],
        supporting_queries=analysis["supporting_queries"],
        chart=analysis["chart"],
        warnings=analysis["warnings"],
    )


@app.post("/root-cause", response_model=RootCauseResponse)
def root_cause_question(payload: RootCauseRequest) -> RootCauseResponse:
    stored_connection = connection_store.get(payload.connection_id)
    if stored_connection is None:
        raise HTTPException(status_code=404, detail="Connection not found or expired.")
    if stored_connection.schema_cache is None:
        raise HTTPException(
            status_code=400,
            detail="Schema has not been scanned yet for this connection.",
        )

    semantic_catalog = load_semantic_catalog()
    run_id = str(uuid4())
    try:
        diagnosis = run_root_cause_workflow(
            connection_id=stored_connection.connection_id,
            database_url=stored_connection.database_url,
            schema_tables=stored_connection.schema_cache,
            semantic_catalog=semantic_catalog,
            question=payload.question,
            period_grain=payload.period_grain,
            period_label=payload.period_label,
            period_year=payload.period_year,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    log_application_event(
        logger,
        "root_cause_completed",
        run_id=run_id,
        question=payload.question,
        analysis_type=diagnosis["analysis_type"],
        metric_name=diagnosis["metric_name"],
        status="ok",
    )
    track_workflow_event(
        run_name="root_cause",
        params={"model_name": settings.ollama_model, "question": payload.question},
        metrics={
            "warnings_count": float(len(diagnosis["warnings"])),
            "result_rows": float(len(diagnosis["primary_results"])),
        },
        tags={"run_id": run_id, "workflow_type": "root_cause", "analysis_type": diagnosis["analysis_type"]},
    )

    return RootCauseResponse(
        ok=True,
        connection_id=stored_connection.connection_id,
        run_id=run_id,
        question=payload.question,
        analysis_type=diagnosis["analysis_type"],
        metric_name=diagnosis["metric_name"],
        period_grain=diagnosis["period_grain"],
        requested_period_label=diagnosis.get("requested_period_label", ""),
        current_period=diagnosis["current_period"],
        previous_period=diagnosis["previous_period"],
        summary=diagnosis["summary"],
        narrative=diagnosis.get("narrative", diagnosis["summary"]),
        key_findings=diagnosis["key_findings"],
        calculated_metrics=diagnosis["calculated_metrics"],
        drivers=diagnosis["drivers"],
        positive_drivers=diagnosis.get("positive_drivers", []),
        drilldowns=diagnosis.get("drilldowns", []),
        supporting_queries=diagnosis["supporting_queries"],
        primary_results=diagnosis["primary_results"],
        chart=diagnosis["chart"],
        confidence=diagnosis.get("confidence", ""),
        cache_hit=diagnosis.get("cache_hit", False),
        warnings=diagnosis["warnings"],
    )


@app.post("/multi-agent", response_model=MultiAgentResponse)
def multi_agent_question(payload: MultiAgentRequest) -> MultiAgentResponse:
    stored_connection = connection_store.get(payload.connection_id)
    if stored_connection is None:
        raise HTTPException(status_code=404, detail="Connection not found or expired.")
    if stored_connection.schema_cache is None:
        raise HTTPException(
            status_code=400,
            detail="Schema has not been scanned yet for this connection.",
        )

    try:
        result = run_multi_agent_workflow(payload.connection_id, payload.question)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    log_application_event(
        logger,
        "multi_agent_completed",
        run_id=result["run_id"],
        question=payload.question,
        intent=result["intent"],
        graph_version=result.get("graph_version", ""),
        latency_ms=result.get("total_latency_ms", 0),
        status="clarification" if result.get("needs_clarification") else "ok",
    )
    track_workflow_event(
        run_name="multi_agent",
        params={
            "model_name": settings.ollama_model,
            "graph_version": result.get("graph_version", ""),
            "intent": result["intent"],
        },
        metrics={
            "latency_ms": float(result.get("total_latency_ms", 0)),
            "warnings_count": float(len(result.get("warnings", []))),
        },
        tags={
            "run_id": result["run_id"],
            "status": "clarification" if result.get("needs_clarification") else "ok",
            "workflow_type": "multi_agent",
        },
    )

    return MultiAgentResponse(
        ok=True,
        connection_id=payload.connection_id,
        question=payload.question,
        run_id=result["run_id"],
        graph_runtime=result["graph_runtime"],
        graph_version=result.get("graph_version", ""),
        intent=result["intent"],
        final_answer=result["final_answer"],
        chart=result["chart"],
        sql=result.get("sql", ""),
        results=result.get("results", []),
        analysis_summary=result.get("analysis_summary", ""),
        needs_clarification=result.get("needs_clarification", False),
        clarification_question=result.get("clarification_question", ""),
        report_sections=result.get("report_sections", {}),
        path_taken=result.get("path_taken", []),
        retry_counts=result.get("retry_counts", {}),
        total_latency_ms=result.get("total_latency_ms", 0),
        state_persisted=result.get("state_persisted", False),
        trace=result.get("trace", []),
        warnings=result.get("warnings", []),
    )


@app.post("/ask", response_model=AskResponse)
def ask_question(payload: AskRequest) -> AskResponse:
    stored_connection = connection_store.get(payload.connection_id)
    if stored_connection is None:
        raise HTTPException(status_code=404, detail="Connection not found or expired.")
    if stored_connection.schema_cache is None:
        raise HTTPException(
            status_code=400,
            detail="Schema has not been scanned yet for this connection.",
        )

    run_id = str(uuid4())
    semantic_catalog = load_semantic_catalog()
    prompt = build_question_prompt(
        question=payload.question,
        schema_tables=stored_connection.schema_cache,
        semantic_catalog=semantic_catalog,
    )
    context = derive_relevant_context(
        question=payload.question,
        schema_tables=stored_connection.schema_cache,
        semantic_catalog=semantic_catalog,
    )
    warnings: list[str] = []

    ok, model_response = generate_local_model_response(
        base_url=settings.ollama_base_url,
        model=settings.ollama_model,
        prompt=prompt,
    )
    if not ok:
        raise HTTPException(status_code=400, detail=model_response)

    parsed_ok, parsed_payload = parse_json_response(model_response)
    if parsed_ok:
        normalized_payload = normalize_model_payload(parsed_payload, model_response)
    else:
        normalized_payload = normalize_model_payload({}, model_response)
        warnings.append(parsed_payload["error"])

    if normalized_payload["needs_clarification"]:
        clarification = normalized_payload["clarification_question"] or "The question needs clarification."
        raise HTTPException(status_code=400, detail=clarification)

    sql = normalized_payload["sql"]
    validation = validate_sql_against_schema(
        sql=sql,
        schema_tables=stored_connection.schema_cache,
        max_rows=settings.max_result_rows,
    )
    if not validation.safe:
        raise HTTPException(status_code=400, detail=validation.blocked_reason)

    sql = validation.normalized_sql
    row_limit_applied = validation.row_limit_applied
    warnings.extend(validation.warnings)

    cache_key = f"{sql}|1|{settings.default_page_size}"
    cached_execution = connection_store.get_cached_query_result(
        stored_connection.connection_id,
        cache_key,
    )
    execution = execute_validated_sql(
        stored_connection.database_url,
        sql,
        page=1,
        page_size=settings.default_page_size,
        max_rows=settings.max_result_rows,
        max_columns=settings.max_result_columns,
        timeout_ms=settings.query_timeout_ms,
        row_limit_applied=row_limit_applied,
        cached_result=cached_execution,
    )
    if execution.ok and not execution.cache_hit:
        connection_store.set_cached_query_result(
            stored_connection.connection_id,
            cache_key,
            execution,
            max_cache_size=settings.query_cache_size,
        )
    if not execution.ok:
        if execution.error_type == "timeout":
            raise HTTPException(status_code=400, detail="SQL execution timed out after 30 seconds.")
        raise HTTPException(status_code=400, detail=f"SQL execution {execution.error_type} error: {execution.error_message}")

    warnings.extend(execution.warnings)

    chart = choose_chart_spec(execution.results)
    chart_type = chart["type"]
    explanation_cache_key = build_explanation_cache_key(
        question=payload.question,
        sql=sql,
        results=execution.results,
        chart_type=chart_type,
    )
    cached_explanation = connection_store.get_cached_query_result(
        stored_connection.connection_id,
        explanation_cache_key,
    )
    explanation_warnings: list[str] = []
    if cached_explanation is None:
        explanation_payload, explanation_warnings = generate_result_explanation(
            base_url=settings.ollama_base_url,
            model=settings.ollama_model,
            question=payload.question,
            sql=sql,
            results=execution.results,
            semantic_catalog=semantic_catalog,
            matched_metrics=context["matched_metrics"],
            chart_type=chart_type,
        )
        connection_store.set_cached_query_result(
            stored_connection.connection_id,
            explanation_cache_key,
            explanation_payload,
            max_cache_size=settings.query_cache_size,
        )
    else:
        explanation_payload = dict(cached_explanation)
        explanation_payload["cache_hit"] = True
    warnings.extend(explanation_warnings)
    summary = explanation_payload["business_summary"]
    explanation = " ".join(explanation_payload["key_findings"]) or summary
    assumptions = normalized_payload["assumptions"]
    if not context["relevant_tables"]:
        warnings.append("No table names were directly matched from the question; SQL relied on model inference.")
    if not context["matched_metrics"] and "rate" in payload.question.lower():
        warnings.append("No catalog metric was matched directly from the question wording.")

    log_application_event(
        logger,
        "ask_completed",
        run_id=run_id,
        question=payload.question,
        model_name=settings.ollama_model,
        prompt_version=PROMPT_VERSION,
        sql=sql,
        latency_ms=execution.execution_ms,
        status="ok",
    )
    track_workflow_event(
        run_name="ask",
        params={
            "model_name": settings.ollama_model,
            "prompt_version": PROMPT_VERSION,
            "question": payload.question,
        },
        metrics={
            "latency_ms": float(execution.execution_ms),
            "status_code": 200.0,
            "row_count": float(execution.row_count),
            "warnings_count": float(len(warnings)),
        },
        tags={
            "run_id": run_id,
            "workflow_type": "ask",
            "status": "ok",
        },
    )

    return AskResponse(
        ok=True,
        connection_id=stored_connection.connection_id,
        run_id=run_id,
        question=payload.question,
        sql=sql,
        results=execution.results,
        chart_type=chart_type,
        chart=chart,
        summary=summary,
        explanation=explanation,
        key_findings=explanation_payload["key_findings"],
        possible_reasons=explanation_payload["possible_reasons"],
        next_recommended_question=explanation_payload["next_recommended_question"],
        result_statistics=explanation_payload["statistics"],
        analysis_type=explanation_payload.get("analysis_type", ""),
        confidence=explanation_payload.get("confidence", ""),
        explanation_cache_hit=explanation_payload.get("cache_hit", False),
        warnings=warnings,
        assumptions=assumptions,
        relevant_tables=context["relevant_tables"],
        matched_metrics=context["matched_metrics"],
        row_limit_applied=row_limit_applied,
        prompt_version=PROMPT_VERSION,
        validation_report=validation,
        execution_report=execution,
    )


@app.post("/model/test", response_model=ModelTestResponse)
def model_test(payload: ModelTestRequest) -> ModelTestResponse:
    model_name = payload.model or settings.ollama_model
    ok, response = test_local_model(
        base_url=settings.ollama_base_url,
        model=model_name,
        prompt=payload.prompt,
    )
    if not ok:
        raise HTTPException(status_code=400, detail=response)
    log_application_event(logger, "model_test_completed", model_name=model_name, status="ok")
    return ModelTestResponse(ok=True, model=model_name, response=response)
