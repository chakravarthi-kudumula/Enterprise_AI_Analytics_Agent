from typing import Any, Literal
from uuid import uuid4

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str
    service: str


class DatabaseTestRequest(BaseModel):
    database_url: str = Field(..., description="Full SQLAlchemy PostgreSQL connection URL")


class DatabaseTestResponse(BaseModel):
    ok: bool
    message: str


class ConnectDatabaseRequest(BaseModel):
    database_type: Literal["postgresql"] = Field(
        default="postgresql",
        description="Database type supported by the connection workflow.",
    )
    host: str = Field(..., min_length=1)
    port: int = Field(default=5432, ge=1, le=65535)
    database_name: str = Field(..., min_length=1)
    username: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)


class ConnectDatabaseResponse(BaseModel):
    ok: bool
    message: str
    connection_id: str
    database_type: str
    host: str
    port: int
    database_name: str
    username: str


class ScanSchemaRequest(BaseModel):
    connection_id: str = Field(..., min_length=1)
    refresh: bool = False


class ColumnProfile(BaseModel):
    name: str
    type: str
    nullable: bool


class ForeignKeyProfile(BaseModel):
    constrained_columns: list[str]
    referred_table: str | None
    referred_columns: list[str]


class TableProfile(BaseModel):
    table_name: str
    columns: list[ColumnProfile]
    primary_keys: list[str]
    foreign_keys: list[ForeignKeyProfile]
    indexes: list[str]
    row_count: int | None
    sample_rows: list[dict[str, Any]]
    scan_warnings: list[str] = Field(default_factory=list)


class ScanSchemaResponse(BaseModel):
    ok: bool
    connection_id: str
    database_type: str
    tables: list[TableProfile]
    cached: bool = False


class GetSemanticCatalogRequest(BaseModel):
    connection_id: str = Field(..., min_length=1)


class GetMetricRequest(BaseModel):
    connection_id: str = Field(..., min_length=1)
    metric_name: str = Field(..., min_length=1)


class GetPromptDebugRequest(BaseModel):
    connection_id: str = Field(..., min_length=1)
    question: str = Field(..., min_length=1)


class CatalogJoinProfile(BaseModel):
    to_table: str
    on: str


class CatalogTableProfile(BaseModel):
    purpose: str
    primary_grain: str
    joins: list[CatalogJoinProfile]


class CatalogColumnProfile(BaseModel):
    meaning: str


class CatalogMetricProfile(BaseModel):
    definition: str
    formula: str
    tables: list[str]


class SemanticCatalogValidation(BaseModel):
    valid: bool
    warnings: list[str]
    uncataloged_tables: list[str] = Field(default_factory=list)
    uncataloged_columns: list[str] = Field(default_factory=list)


class SemanticCatalogResponse(BaseModel):
    ok: bool
    connection_id: str
    tables: dict[str, CatalogTableProfile]
    columns: dict[str, CatalogColumnProfile]
    metrics: dict[str, CatalogMetricProfile]
    synonyms: dict[str, str]
    validation: SemanticCatalogValidation


class MetricLookupResponse(BaseModel):
    ok: bool
    connection_id: str
    metric_name: str
    definition: str
    formula: str
    tables: list[str]


class AskRequest(BaseModel):
    connection_id: str = Field(..., min_length=1)
    question: str = Field(..., min_length=1)


class ValidateSQLRequest(BaseModel):
    connection_id: str = Field(..., min_length=1)
    sql: str = Field(..., min_length=1)


class ExecuteSQLRequest(BaseModel):
    connection_id: str = Field(..., min_length=1)
    sql: str = Field(..., min_length=1)
    page: int = Field(default=1, ge=1)
    page_size: int = Field(default=100, ge=1)


class ExplainSQLRequest(BaseModel):
    connection_id: str = Field(..., min_length=1)
    sql: str = Field(..., min_length=1)


class ExplainResultsRequest(BaseModel):
    connection_id: str = Field(..., min_length=1)
    question: str = Field(..., min_length=1)
    sql: str = Field(..., min_length=1)
    results: list[dict[str, Any]] = Field(default_factory=list)
    chart_type: str = "table"
    refresh: bool = False


class VisualizeResultsRequest(BaseModel):
    connection_id: str = Field(..., min_length=1)
    results: list[dict[str, Any]] = Field(default_factory=list)
    title: str = ""


class AnalyzeRequest(BaseModel):
    connection_id: str = Field(..., min_length=1)
    question: str = Field(..., min_length=1)


class RootCauseRequest(BaseModel):
    connection_id: str = Field(..., min_length=1)
    question: str = Field(..., min_length=1)
    period_grain: str = "month"
    period_label: str = ""
    period_year: int | None = None


class MultiAgentRequest(BaseModel):
    connection_id: str = Field(..., min_length=1)
    question: str = Field(..., min_length=1)


class FeedbackRequest(BaseModel):
    connection_id: str = Field(..., min_length=1)
    run_id: str = Field(..., min_length=1)
    workflow_type: Literal["ask", "analysis", "root_cause", "multi_agent"] = Field(...)
    feedback_label: Literal[
        "correct",
        "incorrect",
        "helpful",
        "not_helpful",
        "wrong_sql",
        "right_sql_bad_explanation",
        "wrong_chart",
        "missing_clarification",
        "incomplete_root_cause",
    ] = Field(...)
    question: str = Field(..., min_length=1)
    generated_sql: str = ""
    final_answer: str = ""
    user_note: str = ""
    corrected_sql: str = ""
    error_message: str = ""
    prompt_version: str = ""
    graph_version: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class FeedbackResponse(BaseModel):
    ok: bool
    feedback_id: str
    run_id: str
    workflow_type: str
    feedback_label: str


class FeedbackSummaryRequest(BaseModel):
    workflow_type: str = ""


class FeedbackSummaryBucket(BaseModel):
    label: str
    count: int


class FeedbackSummaryResponse(BaseModel):
    ok: bool
    total_feedback: int
    latest_feedback_entries: int
    helpful_rate: float = 0.0
    incorrect_rate: float = 0.0
    by_workflow: dict[str, int] = Field(default_factory=dict)
    by_label: list[FeedbackSummaryBucket] = Field(default_factory=list)
    correction_count: int = 0


class FeedbackRecord(BaseModel):
    feedback_id: str
    created_at: str
    connection_id: str
    run_id: str
    workflow_type: str
    feedback_label: str
    question: str
    generated_sql: str = ""
    final_answer: str = ""
    user_note: str = ""
    corrected_sql: str = ""
    error_message: str = ""
    prompt_version: str = ""
    graph_version: str = ""
    metadata: dict[str, Any] = Field(default_factory=dict)


class FeedbackRecordsResponse(BaseModel):
    ok: bool
    records: list[FeedbackRecord] = Field(default_factory=list)


class FeedbackExportResponse(BaseModel):
    ok: bool
    format: str
    content: str


class EvaluationFixtureResponse(BaseModel):
    ok: bool
    fixtures: list[dict[str, Any]] = Field(default_factory=list)


class EvaluationCaseRecord(BaseModel):
    id: str
    workflow_type: str
    question: str
    tags: list[str] = Field(default_factory=list)
    expected_chart_type: str = ""
    should_clarify: bool = False
    should_block: bool = False


class EvaluationCasesResponse(BaseModel):
    ok: bool
    cases: list[EvaluationCaseRecord] = Field(default_factory=list)


class RunEvaluationRequest(BaseModel):
    connection_id: str = Field(..., min_length=1)
    include_feedback_fixtures: bool = False
    workflow_type: str = ""
    tags: list[str] = Field(default_factory=list)
    regression_mode: Literal["all", "failed_only", "feedback_only"] = "all"


class EvaluationWorkflowSummary(BaseModel):
    count: int
    pass_rate: float


class EvaluationSummary(BaseModel):
    total_cases: int
    sql_validity_rate: float
    execution_success_rate: float
    answer_accuracy: float
    chart_correctness: float
    average_latency_ms: float
    latency_p50_ms: float
    latency_p95_ms: float
    unsafe_query_block_rate: float
    clarification_correctness_rate: float
    benchmark_pass_rate: float
    by_workflow: dict[str, EvaluationWorkflowSummary] = Field(default_factory=dict)


class EvaluationCaseResult(BaseModel):
    id: str
    workflow_type: str
    question: str
    tags: list[str] = Field(default_factory=list)
    passed: bool
    status_code: int
    latency_ms: int
    sql_valid: bool
    execution_success: bool
    chart_correct: bool
    chart_axes_correct: bool
    summary_correct: bool
    sql_patterns_correct: bool
    metric_terms_correct: bool
    intent_correct: bool
    result_shape_correct: bool
    clarification_correct: bool | None = None
    unsafe_block_correct: bool | None = None
    accuracy_score: float
    chart_type: str = ""
    intent: str = ""
    sql: str = ""
    summary: str = ""
    error_detail: str = ""
    from_feedback_fixture: bool = False


class RunEvaluationResponse(BaseModel):
    ok: bool
    run_id: str
    summary: EvaluationSummary
    report_paths: dict[str, str] = Field(default_factory=dict)
    results: list[EvaluationCaseResult] = Field(default_factory=list)


class EvaluationReportRecord(BaseModel):
    run_id: str
    generated_at: str
    total_cases: int
    benchmark_pass_rate: float
    json_path: str
    markdown_path: str


class EvaluationReportsResponse(BaseModel):
    ok: bool
    reports: list[EvaluationReportRecord] = Field(default_factory=list)


class EvaluationComparisonResponse(BaseModel):
    ok: bool
    baseline_run_id: str
    candidate_run_id: str
    metric_deltas: dict[str, float] = Field(default_factory=dict)
    regressions: list[str] = Field(default_factory=list)
    improvements: list[str] = Field(default_factory=list)


class SupportingQuery(BaseModel):
    name: str
    sql: str
    row_count: int
    returned_rows: int


class AnalysisDriver(BaseModel):
    dimension: str
    value: str
    current_value: float | None = None
    previous_value: float | None = None
    pct_change: float | None = None
    contribution_pct: float | None = None
    impact: float | None = None
    weighted_contribution_pct: float | None = None


class DrilldownFinding(BaseModel):
    parent_dimension: str
    parent_value: str
    child_dimension: str
    current_value: float | None = None
    previous_value: float | None = None
    pct_change: float | None = None
    impact: float | None = None


class SQLValidationResult(BaseModel):
    safe: bool
    blocked_reason: str = ""
    normalized_sql: str = ""
    warnings: list[str] = Field(default_factory=list)
    row_limit_applied: bool = False
    referenced_tables: list[str] = Field(default_factory=list)
    referenced_columns: list[str] = Field(default_factory=list)


class SQLExecutionResult(BaseModel):
    ok: bool
    results: list[dict[str, Any]]
    row_count: int
    returned_rows: int
    returned_columns: int
    execution_ms: int
    timed_out: bool = False
    row_limit_applied: bool = False
    column_limit_applied: bool = False
    warnings: list[str] = Field(default_factory=list)
    error_type: str = ""
    error_message: str = ""
    page: int = 1
    page_size: int = 100
    total_available_rows: int = 0
    cache_hit: bool = False
    query_fingerprint: str = ""
    csv_data: str = ""


class ValidateSQLResponse(BaseModel):
    ok: bool
    connection_id: str
    validation: SQLValidationResult


class ExecuteSQLResponse(BaseModel):
    ok: bool
    connection_id: str
    sql: str
    validation: SQLValidationResult
    execution: SQLExecutionResult


class ExplainSQLResponse(BaseModel):
    ok: bool
    connection_id: str
    sql: str
    validation: SQLValidationResult
    explain_plan: list[str]


class ResultExplanation(BaseModel):
    business_summary: str
    key_findings: list[str] = Field(default_factory=list)
    possible_reasons: list[str] = Field(default_factory=list)
    next_recommended_question: str = ""
    sample_size: int = 0
    statistics: dict[str, Any] = Field(default_factory=dict)
    analysis_type: str = ""
    confidence: str = ""
    cache_hit: bool = False


class ExplainResultsResponse(BaseModel):
    ok: bool
    connection_id: str
    run_id: str = Field(default_factory=lambda: str(uuid4()))
    question: str
    sql: str
    explanation: ResultExplanation


class ChartSpec(BaseModel):
    type: str = "table"
    x_axis: str = ""
    y_axis: str = ""
    series: list[str] = Field(default_factory=list)
    series_column: str = ""
    value_columns: list[str] = Field(default_factory=list)
    title: str = ""
    subtitle: str = ""
    reason: str = ""
    orientation: str = "vertical"
    point_limit_applied: bool = False
    sort_applied: str = ""
    format_hint: str = ""
    warnings: list[str] = Field(default_factory=list)
    render_config: dict[str, Any] = Field(default_factory=dict)


class VisualizeResultsResponse(BaseModel):
    ok: bool
    connection_id: str
    chart: ChartSpec


class AnalyzeResponse(BaseModel):
    ok: bool
    connection_id: str
    run_id: str
    question: str
    analysis_type: str
    metric_name: str
    summary: str
    key_findings: list[str] = Field(default_factory=list)
    calculated_metrics: dict[str, Any] = Field(default_factory=dict)
    drivers: list[AnalysisDriver] = Field(default_factory=list)
    primary_results: list[dict[str, Any]] = Field(default_factory=list)
    supporting_queries: list[SupportingQuery] = Field(default_factory=list)
    chart: ChartSpec
    warnings: list[str] = Field(default_factory=list)


class RootCauseResponse(BaseModel):
    ok: bool
    connection_id: str
    run_id: str
    question: str
    analysis_type: str
    metric_name: str
    period_grain: str
    requested_period_label: str = ""
    current_period: str
    previous_period: str
    summary: str
    narrative: str = ""
    key_findings: list[str] = Field(default_factory=list)
    calculated_metrics: dict[str, Any] = Field(default_factory=dict)
    drivers: list[AnalysisDriver] = Field(default_factory=list)
    positive_drivers: list[AnalysisDriver] = Field(default_factory=list)
    drilldowns: list[DrilldownFinding] = Field(default_factory=list)
    supporting_queries: list[SupportingQuery] = Field(default_factory=list)
    primary_results: list[dict[str, Any]] = Field(default_factory=list)
    chart: ChartSpec
    confidence: str = ""
    cache_hit: bool = False
    warnings: list[str] = Field(default_factory=list)


class AgentTraceStep(BaseModel):
    node: str
    status: str
    detail: str = ""
    latency_ms: int = 0
    retry_count: int = 0
    failure_reason: str = ""
    model_name: str = ""
    prompt_chars: int = 0
    response_chars: int = 0
    estimated_prompt_tokens: int = 0
    estimated_response_tokens: int = 0
    input_summary: dict[str, Any] | list[Any] | str | None = None
    output_summary: dict[str, Any] | list[Any] | str | None = None


class MultiAgentResponse(BaseModel):
    ok: bool
    connection_id: str
    question: str
    run_id: str
    graph_runtime: str
    graph_version: str = ""
    intent: str
    final_answer: str
    chart: ChartSpec
    sql: str = ""
    results: list[dict[str, Any]] = Field(default_factory=list)
    analysis_summary: str = ""
    needs_clarification: bool = False
    clarification_question: str = ""
    report_sections: dict[str, Any] = Field(default_factory=dict)
    path_taken: list[str] = Field(default_factory=list)
    retry_counts: dict[str, int] = Field(default_factory=dict)
    total_latency_ms: int = 0
    state_persisted: bool = False
    trace: list[AgentTraceStep] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class AskResponse(BaseModel):
    ok: bool
    connection_id: str
    run_id: str
    question: str
    sql: str
    results: list[dict[str, Any]]
    chart_type: str
    chart: ChartSpec
    summary: str
    explanation: str
    key_findings: list[str] = Field(default_factory=list)
    possible_reasons: list[str] = Field(default_factory=list)
    next_recommended_question: str = ""
    result_statistics: dict[str, Any] = Field(default_factory=dict)
    analysis_type: str = ""
    confidence: str = ""
    explanation_cache_hit: bool = False
    warnings: list[str] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    relevant_tables: list[str] = Field(default_factory=list)
    matched_metrics: list[str] = Field(default_factory=list)
    row_limit_applied: bool = False
    prompt_version: str = ""
    validation_report: SQLValidationResult
    execution_report: SQLExecutionResult


class PromptDebugResponse(BaseModel):
    ok: bool
    connection_id: str
    question: str
    prompt_version: str
    selected_examples: list[str]
    relevant_tables: list[str]
    matched_metrics: list[str]
    prompt: str


class ModelTestRequest(BaseModel):
    prompt: str = Field(default="Say hello in one short sentence.")
    model: str | None = Field(default=None)


class ModelTestResponse(BaseModel):
    ok: bool
    model: str
    response: str
