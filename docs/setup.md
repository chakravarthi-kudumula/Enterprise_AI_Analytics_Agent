# Local Setup

## Prerequisites

- Python 3.11+
- PostgreSQL
- Ollama

## Environment

Create the project virtual environment with the required name:

```bash
python3 -m venv EAI
source EAI/bin/activate
```

## Install Dependencies

```bash
pip install -r backend/requirements.txt
pip install -r frontend/requirements.txt
```

## Start Services

Backend:

```bash
uvicorn backend.main:app --reload
```

Frontend:

```bash
streamlit run frontend/app.py
```

Docker:

```bash
docker compose up --build
```

API docs:

- `http://127.0.0.1:8000/docs`
- `http://127.0.0.1:8000/redoc`

## Database Connection

Use the website form to connect a PostgreSQL database by entering:

- Host
- Port
- Database name
- Username
- Password
- Database type

Current support:

- PostgreSQL

The backend tests the connection and stores the successful connection only in temporary process memory.

## Schema Scan

After a successful connection, use the schema scan action in the website to inspect:

- Table names
- Column names
- Data types
- Primary keys
- Foreign keys
- Nullable columns
- Indexes
- Row counts
- Sample rows

The scan result is cached temporarily in backend memory for that active connection. Running the scan again refreshes the cached result.

## Semantic Catalog

The project includes a semantic catalog at `engine/semantic_catalog.json`.

It currently defines:

- Table purpose
- Column meaning
- KPI formulas
- Join relationships
- Synonyms

Version 1 uses a manually written catalog for the sample CTR-style warehouse so the system understands concepts like `ctr = SUM(clicks) / NULLIF(SUM(impressions), 0)`.

The app can also:

- Show business meanings next to scanned columns
- Warn when scanned tables or columns are not yet covered by the catalog
- Look up a metric definition by metric name or synonym such as `ctr` or `click rate`

## Natural Language Questions

The question workflow sends a `connection_id` and a user question to `POST /ask`.

For the current version:

- The backend builds prompt context from the scanned schema and semantic catalog
- The prompt includes rules, allowed tables, allowed columns, business definitions, and few-shot SQL examples
- The prompt builder uses versioning and selects the most relevant few-shot examples for each question
- Ollama generates structured SQL output first, then a separate result-analysis step produces the business explanation
- A dedicated SQL validator allows only read-only `SELECT` or `WITH ... SELECT` queries
- Unsafe operations such as `DROP`, `DELETE`, `UPDATE`, `INSERT`, `ALTER`, and `TRUNCATE` are blocked
- Multiple statements are blocked
- Referenced tables, qualified columns, and practical unqualified column references are checked against the scanned schema
- `SELECT *` is allowed but flagged with a warning
- Expensive patterns such as broad scans, multi-join queries, and unbounded sorts are flagged with warnings when detected
- The backend executes the query through a dedicated execution engine and returns structured execution metadata
- A row limit of `1000` is applied automatically when the generated SQL does not include one
- Result columns are capped to keep responses manageable
- Query execution uses a 30-second timeout
- Execution limits are configurable through backend environment settings
- Manual SQL execution supports pagination and returns CSV-ready result data
- Repeated identical executions can be served from the in-memory query cache for the active connection
- The result-analysis step uses the question, SQL, result sample, column names, and basic numeric statistics
- Result-analysis is chart-aware and computes ranking, trend, and top-vs-average context before asking the local model for narrative help
- Result explanations carry an analysis type and confidence level, and repeated explanation requests can be served from the in-memory cache
- The visualization layer automatically chooses a line chart for date-plus-metric results, a multi-line chart for date-plus-series breakdowns, a bar chart for category comparisons, a grouped bar chart for category-plus-multiple-metric comparisons, a KPI card for single-value results, and a scatter plot for two-metric relationships
- `/ask` now returns structured chart metadata including chart type, axes, value columns, title, format hints, and selection reason
- Manual SQL results can also be sent to `POST /visualize-results` to reuse the same chart engine outside the natural-language flow
- The analytics workflow now supports deterministic month-over-month comparison, ranking, contribution breakdown, and average comparison using multiple supporting queries and in-code calculations
- The website includes an analytics section for questions like `Why did CTR drop last month?`
- The root-cause workflow now supports period-aware diagnosis for questions like `Why did CTR decline in May?`, including explicit current-vs-previous period comparison, weighted contributor scoring, positive offsets, and campaign-level drill-downs
- The root-cause UI includes standalone period controls so the user can explicitly choose month, quarter, or year while still allowing natural-language period parsing
- The multi-agent workflow now orchestrates explicit Intent, Schema, SQL, Validation, Execution, Analytics, Visualization, Insight, and Report steps, and returns a node trace for debugging
- The workflow can pause for clarification, retry SQL through a repair step after validator or execution feedback, reuse recent workflow question context for follow-up requests, and persist an in-memory state snapshot for each run
- If `langgraph` is installed, the project can run the compiled graph runtime; otherwise it falls back to an equivalent built-in sequential runner with the same node responsibilities
- The UI shows warnings, assumptions, matched metrics, relevant tables, charts, business summary, key findings, possible reasons, next-question guidance, confidence, and recent question history

If the question is too ambiguous, the model can request clarification instead of guessing.

For prompt inspection and iteration:

- `POST /prompt-debug` returns the exact generated prompt, selected examples, matched metrics, and prompt version
- Prompt evaluation fixtures are maintained in the backend test suite to make prompt changes safer

For SQL safety inspection:

- `POST /validate-sql` returns a structured validator report without executing the query
- `POST /execute-sql` validates and runs manual SQL with paging support
- `POST /analyze` runs a multi-query analytics workflow and returns calculated metrics, drivers, supporting queries, and a chart
- `POST /root-cause` runs a period-aware diagnosis workflow and returns likely negative contributors, positive offsets, drill-downs, confidence, and supporting queries
- `POST /multi-agent` runs the multi-agent orchestration workflow and returns the chosen intent, final answer, chart, and node trace
- The multi-agent response now also includes a workflow run id, path taken through the graph, retry counts, total latency, clarification details when needed, and report sections for UI rendering
- The result sections for question answering, analytics, root-cause investigation, and workflow orchestration now expose `Correct`, `Incorrect`, `Helpful`, and `Not Helpful` feedback actions
- `POST /feedback` stores the workflow type, run id, question, generated SQL, final answer, user note, corrected SQL, and evaluation label in the local feedback dataset at `backend/data/feedback.jsonl`
- The feedback controls also support richer issue labels such as `wrong_sql`, `right_sql_bad_explanation`, `wrong_chart`, `missing_clarification`, and `incomplete_root_cause`
- `POST /feedback-summary` returns aggregate rates and counts by workflow and label, using the latest feedback event per run for summary calculations
- `GET /feedback-records` returns reviewable feedback entries with filtering by workflow type or label
- `GET /feedback-export` returns the feedback dataset as CSV or JSON for offline review
- `GET /feedback-evaluation-fixtures` converts corrected-SQL feedback into benchmark-ready fixtures for future regression testing
- The built-in benchmark case library lives at `engine/evaluation_questions.json` and currently covers normal question-answering, analytics, root-cause, clarification, and unsafe-query cases
- `GET /evaluation-cases` returns the benchmark case catalog for inspection in the UI or API
- `POST /run-evaluation` executes the benchmark suite against the active connection and reports SQL validity rate, execution success rate, answer accuracy, chart correctness, average latency, latency percentiles, unsafe-query block rate, clarification correctness rate, and overall pass rate
- The evaluation runner supports workflow filters, tag filters, weighted scoring, expected-result checks such as result fields and chart axes, and regression modes for prior failed cases or corrected-SQL feedback fixtures
- The evaluation runner can optionally merge corrected-SQL feedback fixtures into the benchmark set so the suite improves over time
- `GET /evaluation-reports` lists saved benchmark reports written to `backend/data/evaluation_reports`
- `GET /evaluation-compare` compares two saved benchmark runs and returns metric deltas, regressions, and improvements
- `POST /visualize-results` turns any returned result set into structured chart metadata
- `POST /explain-sql` validates SQL and returns an `EXPLAIN` plan for debugging slow queries
- `POST /explain-results` generates a business-facing explanation from question context and query results, and supports explanation refresh when you want to regenerate the narrative
- `/ask` responses also include the validator report used before execution

Deployment guidance:

- Use a read-only PostgreSQL user for this application whenever possible
- Keep database-level permissions restrictive even though the app validates SQL before execution

Observability and experiment tracking:

- Structured request and application logs are enabled through `LOG_LEVEL` and `LOG_JSON`
- Optional MLflow tracking is controlled through `MLFLOW_ENABLED`, `MLFLOW_TRACKING_URI`, and `MLFLOW_EXPERIMENT_NAME`
- Question, workflow, and benchmark runs can track model name, prompt version, SQL, latency, status, and summary metrics when MLflow is enabled
```

## Ollama

Install and run a local model, then verify Ollama is serving on:

```text
http://127.0.0.1:11434
```

Example:

```bash
ollama pull llama3.1:8b
ollama serve
```
