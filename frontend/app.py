import os
from datetime import date, datetime
from decimal import Decimal

import pandas as pd
import requests
import streamlit as st


BACKEND_URL = os.getenv("BACKEND_URL", "http://127.0.0.1:8000")
DEFAULT_MODEL = os.getenv("OLLAMA_MODEL", "llama3.1:8b")


st.set_page_config(page_title="Enterprise Analytics Agent", layout="wide")

st.title("Enterprise Analytics Agent")
st.caption("Connect an enterprise database and verify local services.")

if "connection_id" not in st.session_state:
    st.session_state.connection_id = None
if "schema_scan" not in st.session_state:
    st.session_state.schema_scan = None
if "semantic_catalog" not in st.session_state:
    st.session_state.semantic_catalog = None
if "metric_lookup" not in st.session_state:
    st.session_state.metric_lookup = None
if "ask_response" not in st.session_state:
    st.session_state.ask_response = None
if "multi_agent_response" not in st.session_state:
    st.session_state.multi_agent_response = None
if "analysis_response" not in st.session_state:
    st.session_state.analysis_response = None
if "root_cause_response" not in st.session_state:
    st.session_state.root_cause_response = None
if "validation_response" not in st.session_state:
    st.session_state.validation_response = None
if "manual_execution_response" not in st.session_state:
    st.session_state.manual_execution_response = None
if "manual_visualization_response" not in st.session_state:
    st.session_state.manual_visualization_response = None
if "explain_response" not in st.session_state:
    st.session_state.explain_response = None
if "result_explanation_response" not in st.session_state:
    st.session_state.result_explanation_response = None
if "query_history" not in st.session_state:
    st.session_state.query_history = []
if "feedback_status" not in st.session_state:
    st.session_state.feedback_status = ""
if "feedback_summary_response" not in st.session_state:
    st.session_state.feedback_summary_response = None
if "feedback_records_response" not in st.session_state:
    st.session_state.feedback_records_response = None
if "feedback_export_response" not in st.session_state:
    st.session_state.feedback_export_response = None
if "feedback_fixtures_response" not in st.session_state:
    st.session_state.feedback_fixtures_response = None
if "evaluation_cases_response" not in st.session_state:
    st.session_state.evaluation_cases_response = None
if "evaluation_run_response" not in st.session_state:
    st.session_state.evaluation_run_response = None
if "evaluation_reports_response" not in st.session_state:
    st.session_state.evaluation_reports_response = None
if "evaluation_compare_response" not in st.session_state:
    st.session_state.evaluation_compare_response = None
if st.session_state.feedback_status:
    st.info(st.session_state.feedback_status)


def show_response(response: requests.Response) -> None:
    try:
        st.json(response.json())
    except ValueError:
        st.write(response.text)


def is_numeric(value: object) -> bool:
    return isinstance(value, (int, float, Decimal)) and not isinstance(value, bool)


def is_date_like(value: object) -> bool:
    return isinstance(value, (date, datetime)) or (
        isinstance(value, str) and ("-" in value or "/" in value)
    )


def format_cell(column_name: str, value: object) -> object:
    if value is None:
        return None
    lowered = column_name.lower()
    if is_numeric(value):
        numeric_value = float(value)
        if "rate" in lowered or lowered == "ctr":
            return f"{numeric_value:.2%}"
        if "spend" in lowered or "budget" in lowered or "cost" in lowered or "revenue" in lowered:
            return f"${numeric_value:,.2f}"
        if numeric_value.is_integer():
            return f"{int(numeric_value):,}"
        return f"{numeric_value:,.2f}"
    return value


def format_results(rows: list[dict]) -> list[dict]:
    formatted_rows = []
    for row in rows:
        formatted_rows.append({key: format_cell(key, value) for key, value in row.items()})
    return formatted_rows


def render_chart(rows: list[dict], chart: dict) -> None:
    if not rows:
        st.write("No chart to render because the query returned no rows.")
        return
    chart_type = chart.get("type", "table")
    x_axis = chart.get("x_axis", "")
    y_axis = chart.get("y_axis", "")
    chart_rows = chart.get("render_config", {}).get("rows", rows[:20] if chart.get("point_limit_applied") else rows)

    if chart.get("title"):
        st.write(chart["title"])
    if chart.get("subtitle"):
        st.caption(chart["subtitle"])
    if chart.get("reason"):
        st.caption(chart["reason"])
    for warning in chart.get("warnings", []):
        st.warning(warning)

    if chart_type == "kpi":
        if not y_axis:
            st.write("KPI card metadata is missing a metric column.")
            return
        value = chart_rows[0].get(y_axis)
        delta = None
        value_columns = chart.get("value_columns", [])
        if len(value_columns) > 1:
            comparison_column = value_columns[1]
            comparison_value = chart_rows[0].get(comparison_column)
            if is_numeric(value) and is_numeric(comparison_value) and comparison_value not in (0, 0.0):
                delta = f"{((float(value) - float(comparison_value)) / float(comparison_value)):.2%}"
        st.metric(label=y_axis.replace("_", " ").title(), value=format_cell(y_axis, value), delta=delta)
        return

    if not x_axis or not y_axis:
        st.write("Table view is the best fit for this result.")
        return

    if chart_type == "multi_line":
        series_column = chart.get("series_column", "")
        if not series_column:
            st.write("The multi-line chart metadata is missing a series column.")
            return
        data_frame = pd.DataFrame(chart_rows)
        if data_frame.empty or series_column not in data_frame.columns:
            st.write("The multi-line chart data is incomplete.")
            return
        pivoted = data_frame.pivot_table(index=x_axis, columns=series_column, values=y_axis, aggfunc="first")
        st.line_chart(pivoted)
        return

    if chart_type == "grouped_bar":
        value_columns = chart.get("value_columns", [])
        data_frame = pd.DataFrame(chart_rows)
        if data_frame.empty or not value_columns:
            st.write("The grouped bar chart data is incomplete.")
            return
        grouped = data_frame.set_index(x_axis)[value_columns]
        st.bar_chart(grouped)
        return

    if chart_type == "scatter":
        scatter_rows = [
            {x_axis: float(row.get(x_axis)), y_axis: float(row.get(y_axis))}
            for row in chart_rows
            if is_numeric(row.get(x_axis)) and is_numeric(row.get(y_axis))
        ]
        if not scatter_rows:
            st.write("The scatter plot columns are not numeric enough to render cleanly.")
            return
        st.scatter_chart(scatter_rows, x=x_axis, y=y_axis)
        return

    chart_data = []
    for row in chart_rows:
        x_value = row.get(x_axis)
        y_value = row.get(y_axis)
        if y_value is None or not is_numeric(y_value):
            continue
        chart_data.append({x_axis: x_value, y_axis: float(y_value)})

    if not chart_data:
        st.write("The chosen chart metric column is not numeric enough to render cleanly.")
        return

    if chart_type == "bar":
        if chart.get("orientation") == "horizontal":
            st.caption("Using a bar chart for long category labels.")
        st.bar_chart(chart_data, x=x_axis, y=y_axis)
    elif chart_type == "line":
        st.line_chart(chart_data, x=x_axis, y=y_axis)
    else:
        st.write("Table view is the best fit for this result.")


def submit_feedback(
    *,
    workflow_type: str,
    run_id: str,
    question: str,
    generated_sql: str,
    final_answer: str,
    feedback_label: str,
    prompt_version: str = "",
    graph_version: str = "",
    error_message: str = "",
    user_note: str = "",
    corrected_sql: str = "",
    metadata: dict | None = None,
) -> None:
    try:
        response = requests.post(
            f"{BACKEND_URL}/feedback",
            json={
                "connection_id": st.session_state.connection_id,
                "run_id": run_id,
                "workflow_type": workflow_type,
                "feedback_label": feedback_label,
                "question": question,
                "generated_sql": generated_sql,
                "final_answer": final_answer,
                "user_note": user_note,
                "corrected_sql": corrected_sql,
                "error_message": error_message,
                "prompt_version": prompt_version,
                "graph_version": graph_version,
                "metadata": metadata or {},
            },
            timeout=30,
        )
        response.raise_for_status()
        st.session_state.feedback_status = f"Saved `{feedback_label}` feedback for run `{run_id}`."
    except requests.RequestException as exc:
        if getattr(exc, "response", None) is not None:
            try:
                st.session_state.feedback_status = exc.response.json().get("detail", str(exc))
            except ValueError:
                st.session_state.feedback_status = str(exc)
        else:
            st.session_state.feedback_status = f"Feedback save failed: {exc}"


def render_feedback_controls(
    *,
    section_key: str,
    workflow_type: str,
    run_id: str,
    question: str,
    generated_sql: str,
    final_answer: str,
    prompt_version: str = "",
    graph_version: str = "",
    error_message: str = "",
    metadata: dict | None = None,
) -> None:
    st.write("Feedback")
    note_key = f"{section_key}_feedback_note"
    corrected_sql_key = f"{section_key}_feedback_corrected_sql"
    detailed_label_key = f"{section_key}_feedback_detailed_label"
    st.text_area("Notes", key=note_key, height=80)
    st.text_area("Corrected SQL (optional)", key=corrected_sql_key, height=120)
    st.selectbox(
        "Detailed Feedback Label",
        options=[
            "",
            "wrong_sql",
            "right_sql_bad_explanation",
            "wrong_chart",
            "missing_clarification",
            "incomplete_root_cause",
        ],
        key=detailed_label_key,
    )
    first_col, second_col, third_col, fourth_col = st.columns(4)
    actions = [
        ("Correct", "correct", first_col),
        ("Incorrect", "incorrect", second_col),
        ("Helpful", "helpful", third_col),
        ("Not Helpful", "not_helpful", fourth_col),
    ]
    for label, feedback_label, column in actions:
        if column.button(label, key=f"{section_key}_{feedback_label}"):
            submit_feedback(
                workflow_type=workflow_type,
                run_id=run_id,
                question=question,
                generated_sql=generated_sql,
                final_answer=final_answer,
                feedback_label=feedback_label,
                prompt_version=prompt_version,
                graph_version=graph_version,
                error_message=error_message,
                user_note=st.session_state.get(note_key, ""),
                corrected_sql=st.session_state.get(corrected_sql_key, ""),
                metadata=metadata,
            )
    if st.button("Submit Detailed Feedback", key=f"{section_key}_submit_detailed"):
        selected_label = st.session_state.get(detailed_label_key, "")
        if not selected_label:
            st.session_state.feedback_status = "Choose a detailed feedback label before submitting."
        else:
            submit_feedback(
                workflow_type=workflow_type,
                run_id=run_id,
                question=question,
                generated_sql=generated_sql,
                final_answer=final_answer,
                feedback_label=selected_label,
                prompt_version=prompt_version,
                graph_version=graph_version,
                error_message=error_message,
                user_note=st.session_state.get(note_key, ""),
                corrected_sql=st.session_state.get(corrected_sql_key, ""),
                metadata=metadata,
            )


connection_col, service_col = st.columns([1.25, 1])

with connection_col:
    st.subheader("Database Connection")
    with st.form("database_connection_form"):
        database_type = st.selectbox("Database Type", options=["postgresql"], index=0)
        host = st.text_input("Host", value="localhost")
        port = st.number_input("Port", min_value=1, max_value=65535, value=5432, step=1)
        database_name = st.text_input("Database Name", value="ctr_sample")
        username = st.text_input("Username", value="postgres")
        password = st.text_input("Password", type="password")
        connect_submitted = st.form_submit_button("Connect Database")

    if connect_submitted:
        try:
            response = requests.post(
                f"{BACKEND_URL}/connect-database",
                json={
                    "database_type": database_type,
                    "host": host,
                    "port": int(port),
                    "database_name": database_name,
                    "username": username,
                    "password": password,
                },
                timeout=30,
            )
            response.raise_for_status()
            payload = response.json()
            st.session_state.connection_id = payload.get("connection_id")
            st.session_state.schema_scan = None
            st.session_state.semantic_catalog = None
            st.session_state.metric_lookup = None
            st.session_state.ask_response = None
            st.session_state.multi_agent_response = None
            st.session_state.analysis_response = None
            st.session_state.root_cause_response = None
            st.session_state.validation_response = None
            st.session_state.manual_execution_response = None
            st.session_state.manual_visualization_response = None
            st.session_state.explain_response = None
            st.session_state.result_explanation_response = None
            st.session_state.query_history = []
            st.success("Connected successfully")
            st.json(
                {
                    "connection_id": payload.get("connection_id"),
                    "database_type": payload.get("database_type"),
                    "host": payload.get("host"),
                    "port": payload.get("port"),
                    "database_name": payload.get("database_name"),
                    "username": payload.get("username"),
                }
            )
        except requests.RequestException as exc:
            st.session_state.connection_id = None
            if getattr(exc, "response", None) is not None:
                try:
                    st.error(exc.response.json().get("detail", str(exc)))
                except ValueError:
                    st.error(str(exc))
            else:
                st.error(f"Database connection failed: {exc}")

    if st.session_state.connection_id:
        st.info(f"Active temporary connection: {st.session_state.connection_id}")
        scan_label = "Rescan Schema" if st.session_state.schema_scan else "Scan Schema"
        if st.button(scan_label):
            try:
                response = requests.post(
                    f"{BACKEND_URL}/scan-schema",
                    json={
                        "connection_id": st.session_state.connection_id,
                        "refresh": bool(st.session_state.schema_scan),
                    },
                    timeout=120,
                )
                response.raise_for_status()
                st.session_state.schema_scan = response.json()
                st.session_state.semantic_catalog = None
                st.session_state.metric_lookup = None
                st.session_state.ask_response = None
                st.session_state.multi_agent_response = None
                st.session_state.analysis_response = None
                st.session_state.root_cause_response = None
                st.session_state.validation_response = None
                st.session_state.manual_execution_response = None
                st.session_state.manual_visualization_response = None
                st.session_state.explain_response = None
                st.session_state.result_explanation_response = None
                if st.session_state.schema_scan.get("cached"):
                    st.success("Loaded cached schema scan")
                else:
                    st.success("Schema scanned successfully")
            except requests.RequestException as exc:
                st.session_state.schema_scan = None
                if getattr(exc, "response", None) is not None:
                    try:
                        st.error(exc.response.json().get("detail", str(exc)))
                    except ValueError:
                        st.error(str(exc))
                else:
                    st.error(f"Schema scan failed: {exc}")

with service_col:
    st.subheader("Service Check")
    if st.button("Check Backend"):
        try:
            response = requests.get(f"{BACKEND_URL}/health", timeout=10)
            response.raise_for_status()
            st.success("Backend is running.")
            show_response(response)
        except requests.RequestException as exc:
            st.error(f"Backend check failed: {exc}")

    st.subheader("Local Model Check")
    model_name = st.text_input("Model Name", value=DEFAULT_MODEL)
    prompt = st.text_area("Prompt", value="Say hello in one short sentence.")
    if st.button("Test Local Model"):
        try:
            response = requests.post(
                f"{BACKEND_URL}/model/test",
                json={"prompt": prompt, "model": model_name},
                timeout=90,
            )
            response.raise_for_status()
            st.success("Local model responded.")
            show_response(response)
        except requests.RequestException as exc:
            if getattr(exc, "response", None) is not None:
                st.error(exc.response.json().get("detail", str(exc)))
            else:
                st.error(f"Local model request failed: {exc}")

st.divider()
st.write(
    "Connection details are held only in temporary backend memory for the current process and are not written to disk."
)

if st.session_state.schema_scan:
    st.subheader("Detected Schema")
    tables = st.session_state.schema_scan.get("tables", [])
    if st.session_state.schema_scan.get("cached"):
        st.caption("Showing the last schema scan cached in backend memory for this connection.")
    st.write(f"Detected {len(tables)} table(s).")
    catalog_columns = {}
    if st.session_state.semantic_catalog:
        catalog_columns = st.session_state.semantic_catalog.get("columns", {})
    for table in tables:
        with st.expander(table["table_name"], expanded=False):
            st.write(f"Row count: {table['row_count'] if table['row_count'] is not None else 'Unavailable'}")
            st.write(f"Primary keys: {', '.join(table['primary_keys']) or 'None'}")
            st.write(f"Indexes: {', '.join(table['indexes']) or 'None'}")
            if table["foreign_keys"]:
                foreign_key_lines = [
                    f"{', '.join(fk['constrained_columns'])} -> {fk['referred_table']} ({', '.join(fk['referred_columns'])})"
                    for fk in table["foreign_keys"]
                ]
                st.write("Foreign keys:")
                for line in foreign_key_lines:
                    st.write(f"- {line}")
            else:
                st.write("Foreign keys: None")

            st.write("Columns")
            enriched_columns = []
            for column in table["columns"]:
                column_key = f"{table['table_name']}.{column['name']}"
                meaning = catalog_columns.get(column_key, {}).get("meaning", "")
                enriched_columns.append(
                    {
                        "name": column["name"],
                        "type": column["type"],
                        "nullable": column["nullable"],
                        "meaning": meaning or "Not cataloged yet",
                    }
                )
            st.table(enriched_columns)

            if table.get("scan_warnings"):
                st.write("Scan warnings")
                for warning in table["scan_warnings"]:
                    st.warning(warning)

            if table["sample_rows"]:
                st.write("Sample rows")
                st.dataframe(table["sample_rows"], use_container_width=True)
            else:
                st.write("Sample rows: none")

    st.subheader("Semantic Catalog")
    if st.button("Load Semantic Catalog"):
        try:
            response = requests.post(
                f"{BACKEND_URL}/semantic-catalog",
                json={"connection_id": st.session_state.connection_id},
                timeout=30,
            )
            response.raise_for_status()
            st.session_state.semantic_catalog = response.json()
            st.success("Semantic catalog loaded")
        except requests.RequestException as exc:
            st.session_state.semantic_catalog = None
            if getattr(exc, "response", None) is not None:
                try:
                    st.error(exc.response.json().get("detail", str(exc)))
                except ValueError:
                    st.error(str(exc))
            else:
                st.error(f"Semantic catalog load failed: {exc}")

if st.session_state.semantic_catalog:
    catalog = st.session_state.semantic_catalog
    validation = catalog.get("validation", {})
    st.subheader("Business Meaning")
    if validation.get("valid"):
        st.success("Catalog references match the scanned schema.")
    else:
        st.warning("Catalog loaded with validation warnings.")
        for warning in validation.get("warnings", []):
            st.write(f"- {warning}")

    uncataloged_tables = validation.get("uncataloged_tables", [])
    uncataloged_columns = validation.get("uncataloged_columns", [])
    if uncataloged_tables:
        st.write("Tables missing catalog coverage")
        st.table([{"table": table_name} for table_name in uncataloged_tables])
    if uncataloged_columns:
        st.write("Columns missing catalog coverage")
        st.table([{"column": column_name} for column_name in uncataloged_columns])

    st.write("Metrics")
    for metric_name, metric in catalog.get("metrics", {}).items():
        with st.expander(metric_name, expanded=(metric_name == "ctr")):
            st.write(f"Definition: {metric['definition']}")
            st.code(metric["formula"], language="text")
            st.write(f"Tables: {', '.join(metric['tables'])}")

    st.write("Synonyms")
    synonym_rows = [{"phrase": phrase, "maps_to": maps_to} for phrase, maps_to in catalog.get("synonyms", {}).items()]
    st.table(synonym_rows)

    st.write("Table Purpose")
    table_rows = [
        {
            "table": table_name,
            "purpose": profile["purpose"],
            "primary_grain": profile["primary_grain"],
        }
        for table_name, profile in catalog.get("tables", {}).items()
    ]
    st.table(table_rows)

    st.write("Metric Lookup")
    metric_query = st.text_input("Metric name or synonym", value="ctr")
    if st.button("Lookup Metric"):
        try:
            response = requests.post(
                f"{BACKEND_URL}/metric-definition",
                json={"connection_id": st.session_state.connection_id, "metric_name": metric_query},
                timeout=30,
            )
            response.raise_for_status()
            st.session_state.metric_lookup = response.json()
            st.success("Metric definition loaded")
        except requests.RequestException as exc:
            st.session_state.metric_lookup = None
            if getattr(exc, "response", None) is not None:
                try:
                    st.error(exc.response.json().get("detail", str(exc)))
                except ValueError:
                    st.error(str(exc))
            else:
                st.error(f"Metric lookup failed: {exc}")

if st.session_state.metric_lookup:
    metric = st.session_state.metric_lookup
    st.subheader("Metric Definition")
    st.write(f"Metric: {metric['metric_name']}")
    st.write(f"Definition: {metric['definition']}")
    st.code(metric["formula"], language="text")
    st.write(f"Tables: {', '.join(metric['tables'])}")

if st.session_state.schema_scan:
    st.subheader("SQL Validator")
    with st.form("validate_sql_form"):
        sql_to_validate = st.text_area(
            "SQL to validate",
            value="SELECT campaign_name FROM campaigns LIMIT 10",
            height=120,
        )
        validate_submitted = st.form_submit_button("Validate SQL")

    if validate_submitted:
        try:
            response = requests.post(
                f"{BACKEND_URL}/validate-sql",
                json={
                    "connection_id": st.session_state.connection_id,
                    "sql": sql_to_validate,
                },
                timeout=30,
            )
            response.raise_for_status()
            st.session_state.validation_response = response.json()
            st.success("SQL validation completed")
        except requests.RequestException as exc:
            st.session_state.validation_response = None
            if getattr(exc, "response", None) is not None:
                try:
                    st.error(exc.response.json().get("detail", str(exc)))
                except ValueError:
                    st.error(str(exc))
            else:
                st.error(f"SQL validation failed: {exc}")

    st.subheader("Manual SQL Execution")
    with st.form("execute_sql_form"):
        sql_to_execute = st.text_area(
            "Validated SQL to execute",
            value="SELECT campaign_name FROM campaigns LIMIT 25",
            height=120,
        )
        execute_page = st.number_input("Page", min_value=1, value=1, step=1)
        execute_page_size = st.number_input("Page Size", min_value=1, max_value=500, value=100, step=1)
        execute_submitted = st.form_submit_button("Execute SQL")

    if execute_submitted:
        try:
            response = requests.post(
                f"{BACKEND_URL}/execute-sql",
                json={
                    "connection_id": st.session_state.connection_id,
                    "sql": sql_to_execute,
                    "page": int(execute_page),
                    "page_size": int(execute_page_size),
                },
                timeout=180,
            )
            response.raise_for_status()
            st.session_state.manual_execution_response = response.json()
            manual_results = st.session_state.manual_execution_response["execution"].get("results", [])
            if manual_results:
                visualization_response = requests.post(
                    f"{BACKEND_URL}/visualize-results",
                    json={
                        "connection_id": st.session_state.connection_id,
                        "results": manual_results,
                        "title": "Manual Query Visualization",
                    },
                    timeout=60,
                )
                visualization_response.raise_for_status()
                st.session_state.manual_visualization_response = visualization_response.json()
            else:
                st.session_state.manual_visualization_response = None
            st.success("SQL executed successfully")
        except requests.RequestException as exc:
            st.session_state.manual_execution_response = None
            st.session_state.manual_visualization_response = None
            if getattr(exc, "response", None) is not None:
                try:
                    st.error(exc.response.json().get("detail", str(exc)))
                except ValueError:
                    st.error(str(exc))
            else:
                st.error(f"Manual SQL execution failed: {exc}")

    st.subheader("Explain Plan")
    with st.form("explain_sql_form"):
        sql_to_explain = st.text_area(
            "SQL to explain",
            value="SELECT campaign_name FROM campaigns LIMIT 25",
            height=120,
        )
        explain_submitted = st.form_submit_button("Explain SQL")

    if explain_submitted:
        try:
            response = requests.post(
                f"{BACKEND_URL}/explain-sql",
                json={
                    "connection_id": st.session_state.connection_id,
                    "sql": sql_to_explain,
                },
                timeout=120,
            )
            response.raise_for_status()
            st.session_state.explain_response = response.json()
            st.success("Explain plan generated")
        except requests.RequestException as exc:
            st.session_state.explain_response = None
            if getattr(exc, "response", None) is not None:
                try:
                    st.error(exc.response.json().get("detail", str(exc)))
                except ValueError:
                    st.error(str(exc))
            else:
                st.error(f"Explain plan failed: {exc}")

    st.subheader("Ask a Question")
    with st.form("ask_question_form"):
        question = st.text_input("Question", value="Show top 10 campaigns by CTR in the last 90 days")
        ask_submitted = st.form_submit_button("Run")

    if ask_submitted:
        try:
            response = requests.post(
                f"{BACKEND_URL}/ask",
                json={"connection_id": st.session_state.connection_id, "question": question},
                timeout=180,
            )
            response.raise_for_status()
            st.session_state.ask_response = response.json()
            st.session_state.result_explanation_response = None
            st.session_state.query_history.insert(
                0,
                {
                    "question": question,
                    "run_id": st.session_state.ask_response["run_id"],
                    "sql": st.session_state.ask_response["sql"],
                    "summary": st.session_state.ask_response["summary"],
                    "next_question": st.session_state.ask_response.get("next_recommended_question", ""),
                    "execution_ms": st.session_state.ask_response["execution_report"]["execution_ms"],
                },
            )
            st.session_state.query_history = st.session_state.query_history[:10]
            st.success("Question processed successfully")
        except requests.RequestException as exc:
            st.session_state.ask_response = None
            if getattr(exc, "response", None) is not None:
                try:
                    st.error(exc.response.json().get("detail", str(exc)))
                except ValueError:
                    st.error(str(exc))
            else:
                st.error(f"Question processing failed: {exc}")

    st.subheader("Analytics Agent")
    with st.form("analyze_question_form"):
        analysis_question = st.text_input("Analysis Question", value="Why did CTR drop last month?")
        analyze_submitted = st.form_submit_button("Analyze")

    if analyze_submitted:
        try:
            response = requests.post(
                f"{BACKEND_URL}/analyze",
                json={"connection_id": st.session_state.connection_id, "question": analysis_question},
                timeout=240,
            )
            response.raise_for_status()
            st.session_state.analysis_response = response.json()
            st.success("Analysis completed successfully")
        except requests.RequestException as exc:
            st.session_state.analysis_response = None
            if getattr(exc, "response", None) is not None:
                try:
                    st.error(exc.response.json().get("detail", str(exc)))
                except ValueError:
                    st.error(str(exc))
            else:
                st.error(f"Analysis failed: {exc}")

    st.subheader("Root Cause Investigation")
    with st.form("root_cause_form"):
        root_cause_question = st.text_input("Investigation Question", value="Why did CTR decline in May?")
        root_cause_period_grain = st.selectbox("Period Grain", options=["month", "quarter", "year"], index=0)
        root_cause_period_label = st.text_input("Period Label", value="May 2026")
        root_cause_period_year = st.number_input("Year Override", min_value=2020, max_value=2100, value=2026, step=1)
        root_cause_submitted = st.form_submit_button("Investigate")

    if root_cause_submitted:
        try:
            response = requests.post(
                f"{BACKEND_URL}/root-cause",
                json={
                    "connection_id": st.session_state.connection_id,
                    "question": root_cause_question,
                    "period_grain": root_cause_period_grain,
                    "period_label": root_cause_period_label,
                    "period_year": int(root_cause_period_year),
                },
                timeout=240,
            )
            response.raise_for_status()
            st.session_state.root_cause_response = response.json()
            st.success("Root-cause investigation completed successfully")
        except requests.RequestException as exc:
            st.session_state.root_cause_response = None
            if getattr(exc, "response", None) is not None:
                try:
                    st.error(exc.response.json().get("detail", str(exc)))
                except ValueError:
                    st.error(str(exc))
            else:
                st.error(f"Root-cause investigation failed: {exc}")

    st.subheader("Multi-Agent Workflow")
    with st.form("multi_agent_form"):
        multi_agent_question = st.text_input("Workflow Question", value="Why did CTR decline in May?")
        multi_agent_submitted = st.form_submit_button("Run Multi-Agent")

    if multi_agent_submitted:
        try:
            response = requests.post(
                f"{BACKEND_URL}/multi-agent",
                json={"connection_id": st.session_state.connection_id, "question": multi_agent_question},
                timeout=240,
            )
            response.raise_for_status()
            st.session_state.multi_agent_response = response.json()
            st.success("Multi-agent workflow completed successfully")
        except requests.RequestException as exc:
            st.session_state.multi_agent_response = None
            if getattr(exc, "response", None) is not None:
                try:
                    st.error(exc.response.json().get("detail", str(exc)))
                except ValueError:
                    st.error(str(exc))
            else:
                st.error(f"Multi-agent workflow failed: {exc}")

    st.subheader("Feedback Review")
    feedback_filter_col, feedback_action_col = st.columns([1, 1.5])
    with feedback_filter_col:
        feedback_workflow_filter = st.selectbox(
            "Workflow Filter",
            options=["", "ask", "analysis", "root_cause", "multi_agent"],
            format_func=lambda value: "All" if not value else value,
            key="feedback_workflow_filter",
        )
        feedback_label_filter = st.selectbox(
            "Label Filter",
            options=[
                "",
                "correct",
                "incorrect",
                "helpful",
                "not_helpful",
                "wrong_sql",
                "right_sql_bad_explanation",
                "wrong_chart",
                "missing_clarification",
                "incomplete_root_cause",
            ],
            format_func=lambda value: "All" if not value else value,
            key="feedback_label_filter",
        )
    with feedback_action_col:
        if st.button("Load Feedback Summary"):
            try:
                response = requests.post(
                    f"{BACKEND_URL}/feedback-summary",
                    json={"workflow_type": feedback_workflow_filter},
                    timeout=30,
                )
                response.raise_for_status()
                st.session_state.feedback_summary_response = response.json()
            except requests.RequestException as exc:
                st.session_state.feedback_summary_response = None
                st.error(f"Feedback summary failed: {exc}")
        if st.button("Load Feedback Records"):
            try:
                response = requests.get(
                    f"{BACKEND_URL}/feedback-records",
                    params={
                        "workflow_type": feedback_workflow_filter,
                        "feedback_label": feedback_label_filter,
                        "limit": 100,
                    },
                    timeout=30,
                )
                response.raise_for_status()
                st.session_state.feedback_records_response = response.json()
            except requests.RequestException as exc:
                st.session_state.feedback_records_response = None
                st.error(f"Feedback records failed: {exc}")
        if st.button("Load Evaluation Fixtures"):
            try:
                response = requests.get(
                    f"{BACKEND_URL}/feedback-evaluation-fixtures",
                    timeout=30,
                )
                response.raise_for_status()
                st.session_state.feedback_fixtures_response = response.json()
            except requests.RequestException as exc:
                st.session_state.feedback_fixtures_response = None
                st.error(f"Evaluation fixtures failed: {exc}")
        if st.button("Prepare Feedback Export"):
            try:
                response = requests.get(
                    f"{BACKEND_URL}/feedback-export",
                    params={"export_format": "csv", "workflow_type": feedback_workflow_filter},
                    timeout=30,
                )
                response.raise_for_status()
                st.session_state.feedback_export_response = response.json()
            except requests.RequestException as exc:
                st.session_state.feedback_export_response = None
                st.error(f"Feedback export failed: {exc}")

    st.subheader("Evaluation Framework")
    evaluation_filter_col, evaluation_action_col = st.columns([1, 1.5])
    with evaluation_filter_col:
        evaluation_workflow_filter = st.selectbox(
            "Evaluation Workflow Filter",
            options=["", "ask", "analysis", "root_cause", "multi_agent"],
            format_func=lambda value: "All" if not value else value,
            key="evaluation_workflow_filter",
        )
        evaluation_tags = st.multiselect(
            "Evaluation Tags",
            options=[
                "trend",
                "ranking",
                "comparison",
                "clarification",
                "unsafe",
                "diagnosis",
                "chart",
                "feedback_regression",
            ],
            key="evaluation_tags",
        )
        regression_mode = st.selectbox(
            "Regression Mode",
            options=["all", "failed_only", "feedback_only"],
            key="evaluation_regression_mode",
        )
        include_feedback_fixtures = st.checkbox("Include Corrected-SQL Fixtures", value=True, key="include_feedback_fixtures")
    with evaluation_action_col:
        if st.button("Load Evaluation Cases"):
            try:
                response = requests.get(f"{BACKEND_URL}/evaluation-cases", timeout=30)
                response.raise_for_status()
                st.session_state.evaluation_cases_response = response.json()
            except requests.RequestException as exc:
                st.session_state.evaluation_cases_response = None
                st.error(f"Evaluation case load failed: {exc}")
        if st.button("Run Evaluation Suite"):
            try:
                response = requests.post(
                    f"{BACKEND_URL}/run-evaluation",
                    json={
                        "connection_id": st.session_state.connection_id,
                        "workflow_type": evaluation_workflow_filter,
                        "tags": evaluation_tags,
                        "regression_mode": regression_mode,
                        "include_feedback_fixtures": include_feedback_fixtures,
                    },
                    timeout=600,
                )
                response.raise_for_status()
                st.session_state.evaluation_run_response = response.json()
            except requests.RequestException as exc:
                st.session_state.evaluation_run_response = None
                st.error(f"Evaluation suite failed: {exc}")
        if st.button("Load Saved Reports"):
            try:
                response = requests.get(f"{BACKEND_URL}/evaluation-reports", timeout=30)
                response.raise_for_status()
                st.session_state.evaluation_reports_response = response.json()
            except requests.RequestException as exc:
                st.session_state.evaluation_reports_response = None
                st.error(f"Evaluation report load failed: {exc}")
        if st.button("Compare Latest Runs"):
            try:
                response = requests.get(f"{BACKEND_URL}/evaluation-compare", timeout=30)
                response.raise_for_status()
                st.session_state.evaluation_compare_response = response.json()
            except requests.RequestException as exc:
                st.session_state.evaluation_compare_response = None
                st.error(f"Evaluation comparison failed: {exc}")

if st.session_state.ask_response:
    ask_response = st.session_state.ask_response
    st.subheader("Generated SQL")
    st.code(ask_response["sql"], language="sql")

    if ask_response.get("warnings"):
        st.write("Warnings")
        for warning in ask_response["warnings"]:
            st.warning(warning)

    if ask_response.get("assumptions"):
        st.write("Assumptions")
        for assumption in ask_response["assumptions"]:
            st.write(f"- {assumption}")

    st.write("Reasoning Inputs")
    st.json(
        {
            "relevant_tables": ask_response.get("relevant_tables", []),
            "matched_metrics": ask_response.get("matched_metrics", []),
            "row_limit_applied": ask_response.get("row_limit_applied", False),
            "prompt_version": ask_response.get("prompt_version", ""),
        }
    )

    st.write("Validator Report")
    st.json(ask_response.get("validation_report", {}))

    st.write("Execution Report")
    st.json(ask_response.get("execution_report", {}))

    st.subheader("Results Table")
    if ask_response["results"]:
        st.dataframe(format_results(ask_response["results"]), use_container_width=True)
    else:
        st.write("No rows returned.")

    st.subheader("Chart Section")
    st.json(ask_response.get("chart", {}))
    render_chart(ask_response["results"], ask_response.get("chart", {}))

    st.subheader("Explanation Section")
    if st.button("Regenerate Explanation"):
        try:
            response = requests.post(
                f"{BACKEND_URL}/explain-results",
                json={
                    "connection_id": st.session_state.connection_id,
                    "question": ask_response["question"],
                    "sql": ask_response["sql"],
                    "results": ask_response["results"],
                    "chart_type": ask_response["chart_type"],
                    "refresh": True,
                },
                timeout=180,
            )
            response.raise_for_status()
            st.session_state.result_explanation_response = response.json()
            explanation_payload = st.session_state.result_explanation_response["explanation"]
            ask_response["summary"] = explanation_payload["business_summary"]
            ask_response["explanation"] = " ".join(explanation_payload.get("key_findings", [])) or explanation_payload["business_summary"]
            ask_response["key_findings"] = explanation_payload.get("key_findings", [])
            ask_response["possible_reasons"] = explanation_payload.get("possible_reasons", [])
            ask_response["next_recommended_question"] = explanation_payload.get("next_recommended_question", "")
            ask_response["result_statistics"] = explanation_payload.get("statistics", {})
            ask_response["analysis_type"] = explanation_payload.get("analysis_type", "")
            ask_response["confidence"] = explanation_payload.get("confidence", "")
            ask_response["explanation_cache_hit"] = explanation_payload.get("cache_hit", False)
            st.success("Explanation regenerated")
        except requests.RequestException as exc:
            st.session_state.result_explanation_response = None
            if getattr(exc, "response", None) is not None:
                try:
                    st.error(exc.response.json().get("detail", str(exc)))
                except ValueError:
                    st.error(str(exc))
            else:
                st.error(f"Explanation regeneration failed: {exc}")

    st.write(ask_response["summary"])
    st.write(ask_response["explanation"])
    st.json(
        {
            "analysis_type": ask_response.get("analysis_type", ""),
            "confidence": ask_response.get("confidence", ""),
            "cache_hit": ask_response.get("explanation_cache_hit", False),
        }
    )
    if ask_response.get("key_findings"):
        st.write("Key Findings")
        for finding in ask_response["key_findings"]:
            st.write(f"- {finding}")

    if ask_response.get("possible_reasons"):
        st.write("Possible Reasons")
        for reason in ask_response["possible_reasons"]:
            st.write(f"- {reason}")

    if ask_response.get("next_recommended_question"):
        st.write("Next Recommended Question")
        st.info(ask_response["next_recommended_question"])

    if ask_response.get("result_statistics"):
        st.write("Result Statistics")
        st.json(ask_response["result_statistics"])

    render_feedback_controls(
        section_key="ask",
        workflow_type="ask",
        run_id=ask_response["run_id"],
        question=ask_response["question"],
        generated_sql=ask_response["sql"],
        final_answer=ask_response.get("summary", ""),
        prompt_version=ask_response.get("prompt_version", ""),
        error_message=ask_response.get("execution_report", {}).get("error_message", ""),
        metadata={
            "analysis_type": ask_response.get("analysis_type", ""),
            "matched_metrics": ask_response.get("matched_metrics", []),
            "relevant_tables": ask_response.get("relevant_tables", []),
            "warnings": ask_response.get("warnings", []),
        },
    )

if st.session_state.validation_response:
    st.subheader("Standalone Validation Result")
    st.json(st.session_state.validation_response)

if st.session_state.manual_execution_response:
    execution_response = st.session_state.manual_execution_response
    st.subheader("Manual Execution Result")
    st.write("Validation")
    st.json(execution_response.get("validation", {}))
    st.write("Execution")
    st.json(execution_response.get("execution", {}))
    if execution_response["execution"]["results"]:
        st.dataframe(format_results(execution_response["execution"]["results"]), use_container_width=True)
    if st.session_state.manual_visualization_response:
        st.write("Visualization")
        st.json(st.session_state.manual_visualization_response.get("chart", {}))
        render_chart(
            execution_response["execution"]["results"],
            st.session_state.manual_visualization_response.get("chart", {}),
        )
    csv_data = execution_response["execution"].get("csv_data", "")
    if csv_data:
        st.download_button(
            "Download CSV",
            data=csv_data,
            file_name="query_results.csv",
            mime="text/csv",
        )

if st.session_state.explain_response:
    explain_response = st.session_state.explain_response
    st.subheader("Explain Plan Result")
    st.write("Validation")
    st.json(explain_response.get("validation", {}))
    st.write("Plan")
    for line in explain_response.get("explain_plan", []):
        st.code(line, language="text")

if st.session_state.analysis_response:
    analysis_response = st.session_state.analysis_response
    st.subheader("Analysis Result")
    st.write(analysis_response.get("summary", ""))
    st.json(
        {
            "analysis_type": analysis_response.get("analysis_type", ""),
            "metric_name": analysis_response.get("metric_name", ""),
        }
    )
    if analysis_response.get("warnings"):
        st.write("Analysis Warnings")
        for warning in analysis_response["warnings"]:
            st.warning(warning)
    if analysis_response.get("key_findings"):
        st.write("Key Findings")
        for finding in analysis_response["key_findings"]:
            st.write(f"- {finding}")
    if analysis_response.get("calculated_metrics"):
        st.write("Calculated Metrics")
        st.json(analysis_response["calculated_metrics"])
    if analysis_response.get("drivers"):
        st.write("Drivers")
        st.dataframe(analysis_response["drivers"], use_container_width=True)
    if analysis_response.get("primary_results"):
        st.write("Primary Analysis Table")
        st.dataframe(format_results(analysis_response["primary_results"]), use_container_width=True)
        st.write("Analysis Chart")
        st.json(analysis_response.get("chart", {}))
        render_chart(analysis_response["primary_results"], analysis_response.get("chart", {}))
    if analysis_response.get("supporting_queries"):
        st.write("Supporting Queries")
        st.table(analysis_response["supporting_queries"])
    render_feedback_controls(
        section_key="analysis",
        workflow_type="analysis",
        run_id=analysis_response["run_id"],
        question=analysis_response["question"],
        generated_sql="\n\n".join(query["sql"] for query in analysis_response.get("supporting_queries", [])),
        final_answer=analysis_response.get("summary", ""),
        metadata={
            "analysis_type": analysis_response.get("analysis_type", ""),
            "metric_name": analysis_response.get("metric_name", ""),
            "warnings": analysis_response.get("warnings", []),
        },
    )

if st.session_state.root_cause_response:
    root_cause_response = st.session_state.root_cause_response
    st.subheader("Root Cause Result")
    st.write(root_cause_response.get("summary", ""))
    if root_cause_response.get("narrative"):
        st.write(root_cause_response["narrative"])
    st.json(
        {
            "analysis_type": root_cause_response.get("analysis_type", ""),
            "metric_name": root_cause_response.get("metric_name", ""),
            "period_grain": root_cause_response.get("period_grain", ""),
            "requested_period_label": root_cause_response.get("requested_period_label", ""),
            "current_period": root_cause_response.get("current_period", ""),
            "previous_period": root_cause_response.get("previous_period", ""),
            "confidence": root_cause_response.get("confidence", ""),
            "cache_hit": root_cause_response.get("cache_hit", False),
        }
    )
    if root_cause_response.get("warnings"):
        st.write("Investigation Warnings")
        for warning in root_cause_response["warnings"]:
            st.warning(warning)
    if root_cause_response.get("key_findings"):
        st.write("Key Findings")
        for finding in root_cause_response["key_findings"]:
            st.write(f"- {finding}")
    if root_cause_response.get("calculated_metrics"):
        st.write("Calculated Metrics")
        st.json(root_cause_response["calculated_metrics"])
    if root_cause_response.get("drivers"):
        st.write("Negative Drivers")
        st.dataframe(root_cause_response["drivers"], use_container_width=True)
    if root_cause_response.get("positive_drivers"):
        st.write("Positive Offsets")
        st.dataframe(root_cause_response["positive_drivers"], use_container_width=True)
    if root_cause_response.get("drilldowns"):
        st.write("Drilldowns")
        st.dataframe(root_cause_response["drilldowns"], use_container_width=True)
    if root_cause_response.get("primary_results"):
        st.write("Driver Table")
        st.dataframe(format_results(root_cause_response["primary_results"]), use_container_width=True)
        st.write("Driver Chart")
        st.json(root_cause_response.get("chart", {}))
        render_chart(root_cause_response["primary_results"], root_cause_response.get("chart", {}))
    if root_cause_response.get("supporting_queries"):
        st.write("Supporting Queries")
        st.table(root_cause_response["supporting_queries"])
    render_feedback_controls(
        section_key="root_cause",
        workflow_type="root_cause",
        run_id=root_cause_response["run_id"],
        question=root_cause_response["question"],
        generated_sql="\n\n".join(query["sql"] for query in root_cause_response.get("supporting_queries", [])),
        final_answer=root_cause_response.get("narrative", "") or root_cause_response.get("summary", ""),
        metadata={
            "analysis_type": root_cause_response.get("analysis_type", ""),
            "metric_name": root_cause_response.get("metric_name", ""),
            "confidence": root_cause_response.get("confidence", ""),
            "warnings": root_cause_response.get("warnings", []),
        },
    )

if st.session_state.multi_agent_response:
    multi_agent_response = st.session_state.multi_agent_response
    st.subheader("Multi-Agent Result")
    st.write(multi_agent_response.get("final_answer", ""))
    st.json(
        {
            "run_id": multi_agent_response.get("run_id", ""),
            "graph_runtime": multi_agent_response.get("graph_runtime", ""),
            "graph_version": multi_agent_response.get("graph_version", ""),
            "intent": multi_agent_response.get("intent", ""),
            "needs_clarification": multi_agent_response.get("needs_clarification", False),
            "total_latency_ms": multi_agent_response.get("total_latency_ms", 0),
            "state_persisted": multi_agent_response.get("state_persisted", False),
        }
    )
    if multi_agent_response.get("clarification_question"):
        st.info(multi_agent_response["clarification_question"])
    if multi_agent_response.get("warnings"):
        st.write("Workflow Warnings")
        for warning in multi_agent_response["warnings"]:
            st.warning(warning)
    if multi_agent_response.get("path_taken"):
        st.write("Workflow Path")
        st.write(" -> ".join(multi_agent_response["path_taken"]))
    if multi_agent_response.get("retry_counts"):
        st.write("Retry Counts")
        st.json(multi_agent_response["retry_counts"])
    if multi_agent_response.get("report_sections"):
        st.write("Report Sections")
        st.json(multi_agent_response["report_sections"])
    if multi_agent_response.get("sql"):
        st.write("Generated SQL")
        st.code(multi_agent_response["sql"], language="sql")
    if multi_agent_response.get("results"):
        st.write("Workflow Results")
        st.dataframe(format_results(multi_agent_response["results"]), use_container_width=True)
        st.write("Workflow Chart")
        st.json(multi_agent_response.get("chart", {}))
        render_chart(multi_agent_response["results"], multi_agent_response.get("chart", {}))
    if multi_agent_response.get("analysis_summary"):
        st.write("Analysis Summary")
        st.write(multi_agent_response["analysis_summary"])
    if multi_agent_response.get("trace"):
        st.write("Agent Trace")
        st.table(multi_agent_response["trace"])
    render_feedback_controls(
        section_key="multi_agent",
        workflow_type="multi_agent",
        run_id=multi_agent_response["run_id"],
        question=multi_agent_response["question"],
        generated_sql=multi_agent_response.get("sql", ""),
        final_answer=multi_agent_response.get("final_answer", ""),
        graph_version=multi_agent_response.get("graph_version", ""),
        metadata={
            "intent": multi_agent_response.get("intent", ""),
            "path_taken": multi_agent_response.get("path_taken", []),
            "warnings": multi_agent_response.get("warnings", []),
        },
    )

if st.session_state.feedback_summary_response:
    st.subheader("Feedback Summary")
    st.json(st.session_state.feedback_summary_response)

if st.session_state.feedback_records_response:
    st.subheader("Feedback Records")
    feedback_records = st.session_state.feedback_records_response.get("records", [])
    if feedback_records:
        st.dataframe(feedback_records, use_container_width=True)
    else:
        st.write("No feedback records matched the selected filters.")

if st.session_state.feedback_export_response:
    st.subheader("Feedback Export")
    export_payload = st.session_state.feedback_export_response
    st.download_button(
        "Download Feedback Export",
        data=export_payload.get("content", ""),
        file_name=f"feedback_export.{export_payload.get('format', 'csv')}",
        mime="text/csv" if export_payload.get("format") == "csv" else "application/json",
    )

if st.session_state.feedback_fixtures_response:
    st.subheader("Evaluation Fixtures")
    fixtures = st.session_state.feedback_fixtures_response.get("fixtures", [])
    if fixtures:
        st.json(fixtures)
    else:
        st.write("No corrected SQL fixtures are available yet.")

if st.session_state.evaluation_cases_response:
    st.subheader("Evaluation Cases")
    cases = st.session_state.evaluation_cases_response.get("cases", [])
    st.write(f"{len(cases)} benchmark questions are available.")
    if cases:
        st.dataframe(cases, use_container_width=True)

if st.session_state.evaluation_run_response:
    st.subheader("Evaluation Summary")
    evaluation_run_response = st.session_state.evaluation_run_response
    st.json(
        {
            "run_id": evaluation_run_response.get("run_id", ""),
            "report_paths": evaluation_run_response.get("report_paths", {}),
        }
    )
    st.json(evaluation_run_response.get("summary", {}))
    results = evaluation_run_response.get("results", [])
    if results:
        failed_results = [result for result in results if not result.get("passed", False)]
        st.write(f"{len(failed_results)} case(s) did not pass.")
        if failed_results:
            st.dataframe(failed_results, use_container_width=True)
        with st.expander("All Evaluation Results"):
            st.dataframe(results, use_container_width=True)

if st.session_state.evaluation_reports_response:
    st.subheader("Saved Evaluation Reports")
    reports = st.session_state.evaluation_reports_response.get("reports", [])
    if reports:
        st.dataframe(reports, use_container_width=True)
    else:
        st.write("No saved evaluation reports are available yet.")

if st.session_state.evaluation_compare_response:
    st.subheader("Evaluation Comparison")
    st.json(st.session_state.evaluation_compare_response)

if st.session_state.query_history:
    st.subheader("Query History")
    st.table(st.session_state.query_history)
