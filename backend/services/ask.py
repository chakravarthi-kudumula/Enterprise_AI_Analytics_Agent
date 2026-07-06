import json
import re
from typing import Any


MAX_RESULT_ROWS = 200
PROMPT_VERSION = "v2.0"
PROMPT_CHAR_BUDGET = 24000
MAX_FEW_SHOT_EXAMPLES = 2

FEW_SHOT_EXAMPLES = [
    {
        "name": "top_ctr_last_90_days",
        "tags": ["ctr", "top", "date", "campaign"],
        "question": "Show top 10 campaigns by CTR in the last 90 days",
        "answer": {
            "needs_clarification": False,
            "clarification_question": "",
            "sql": (
                "SELECT c.campaign_name, "
                "SUM(dp.clicks) * 1.0 / NULLIF(SUM(dp.impressions), 0) AS ctr "
                "FROM daily_performance dp "
                "JOIN campaigns c ON dp.campaign_id = c.campaign_id "
                "WHERE dp.performance_date >= CURRENT_DATE - INTERVAL '90 days' "
                "GROUP BY c.campaign_name "
                "ORDER BY ctr DESC "
                "LIMIT 10"
            ),
            "summary": "Top 10 campaigns ranked by click-through rate over the last 90 days.",
            "explanation": "CTR is calculated as total clicks divided by total impressions.",
            "assumptions": ["Used performance_date as the relevant date column."],
        },
    },
    {
        "name": "ctr_trend_by_day",
        "tags": ["ctr", "trend", "date", "time_series"],
        "question": "What is the CTR trend by day?",
        "answer": {
            "needs_clarification": False,
            "clarification_question": "",
            "sql": (
                "SELECT dp.performance_date, "
                "SUM(dp.clicks) * 1.0 / NULLIF(SUM(dp.impressions), 0) AS ctr "
                "FROM daily_performance dp "
                "GROUP BY dp.performance_date "
                "ORDER BY dp.performance_date"
            ),
            "summary": "Daily CTR trend over the available performance period.",
            "explanation": "CTR is aggregated by day using clicks divided by impressions.",
            "assumptions": [],
        },
    },
    {
        "name": "conversion_rate_by_channel",
        "tags": ["conversion_rate", "channel", "group_by"],
        "question": "Show conversion rate by channel",
        "answer": {
            "needs_clarification": False,
            "clarification_question": "",
            "sql": (
                "SELECT c.channel, "
                "SUM(dp.conversions) * 1.0 / NULLIF(SUM(dp.clicks), 0) AS conversion_rate "
                "FROM daily_performance dp "
                "JOIN campaigns c ON dp.campaign_id = c.campaign_id "
                "GROUP BY c.channel "
                "ORDER BY conversion_rate DESC"
            ),
            "summary": "Conversion rate by channel.",
            "explanation": "Conversion rate is conversions divided by clicks, grouped by channel.",
            "assumptions": [],
        },
    },
]

PROMPT_EVALUATION_FIXTURES = [
    {
        "name": "ctr_top_campaigns",
        "question": "Show top 10 campaigns by CTR in the last 90 days",
        "expected_sql_patterns": [
            "select",
            "campaign_name",
            "nullif",
            "impressions",
            "clicks",
        ],
    },
    {
        "name": "ctr_trend",
        "question": "What is the CTR trend by day?",
        "expected_sql_patterns": [
            "select",
            "performance_date",
            "group by",
            "order by",
        ],
    },
]


def derive_relevant_context(
    question: str,
    schema_tables: list[dict[str, Any]],
    semantic_catalog: dict[str, Any],
) -> dict[str, list[str]]:
    normalized_question = question.lower()
    matched_metrics: list[str] = []
    relevant_tables: set[str] = set()

    for metric_name in semantic_catalog.get("metrics", {}):
        if metric_name.lower() in normalized_question:
            matched_metrics.append(metric_name)
            relevant_tables.update(semantic_catalog["metrics"][metric_name].get("tables", []))

    for phrase, target in semantic_catalog.get("synonyms", {}).items():
        if phrase.lower() in normalized_question:
            if target in semantic_catalog.get("metrics", {}):
                matched_metrics.append(target)
                relevant_tables.update(semantic_catalog["metrics"][target].get("tables", []))
            elif "." in target:
                relevant_tables.add(target.split(".", 1)[0])
            else:
                relevant_tables.add(target)

    if not relevant_tables:
        for table in schema_tables:
            table_name = table["table_name"]
            if table_name.lower() in normalized_question:
                relevant_tables.add(table_name)

    return {
        "matched_metrics": sorted(set(matched_metrics)),
        "relevant_tables": sorted(relevant_tables),
    }


def classify_ambiguity(question: str, context: dict[str, list[str]]) -> list[str]:
    normalized = question.lower()
    classes: list[str] = []
    if "last" in normalized or "trend" in normalized or "daily" in normalized:
        if "date" not in normalized and "day" not in normalized and "month" not in normalized:
            classes.append("missing_date_grain")
    if any(term in normalized for term in ["performance", "best", "worst"]) and not context["matched_metrics"]:
        classes.append("missing_metric")
    if any(term in normalized for term in ["by", "group", "trend"]) is False and "top" not in normalized:
        classes.append("possible_missing_grouping")
    return classes


def score_example(question: str, example: dict[str, Any], context: dict[str, list[str]]) -> int:
    normalized_question = question.lower()
    score = 0
    for tag in example.get("tags", []):
        if tag in normalized_question:
            score += 3
        if tag in context["matched_metrics"] or tag in context["relevant_tables"]:
            score += 4
    for token in example["question"].lower().split():
        if token in normalized_question:
            score += 1
    return score


def select_few_shot_examples(question: str, context: dict[str, list[str]]) -> list[dict[str, Any]]:
    ranked = sorted(
        FEW_SHOT_EXAMPLES,
        key=lambda example: score_example(question, example, context),
        reverse=True,
    )
    selected = [example for example in ranked if score_example(question, example, context) > 0]
    if not selected:
        selected = ranked[:1]
    return selected[:MAX_FEW_SHOT_EXAMPLES]


def build_prompt_payload(
    question: str,
    schema_tables: list[dict[str, Any]],
    semantic_catalog: dict[str, Any],
) -> dict[str, Any]:
    context = derive_relevant_context(question, schema_tables, semantic_catalog)
    ambiguity_classes = classify_ambiguity(question, context)
    selected_examples = select_few_shot_examples(question, context)

    schema_lines = []
    allowed_columns: list[str] = []
    join_hints: list[dict[str, str]] = []

    for table in schema_tables:
        column_names = [column["name"] for column in table.get("columns", [])]
        allowed_columns.extend([f"{table['table_name']}.{column_name}" for column_name in column_names])
        schema_lines.append(
            {
                "table_name": table["table_name"],
                "columns": column_names,
                "primary_keys": table.get("primary_keys", []),
                "foreign_keys": table.get("foreign_keys", []),
            }
        )

    for table_name, table_profile in semantic_catalog.get("tables", {}).items():
        for join in table_profile.get("joins", []):
            join_hints.append(
                {
                    "from_table": table_name,
                    "to_table": join["to_table"],
                    "on": join["on"],
                }
            )

    business_definitions = {
        "metrics": semantic_catalog.get("metrics", {}),
        "synonyms": semantic_catalog.get("synonyms", {}),
        "table_purpose": semantic_catalog.get("tables", {}),
        "column_meaning": semantic_catalog.get("columns", {}),
    }

    payload = {
        "prompt_version": PROMPT_VERSION,
        "role": "You are an enterprise analytics SQL agent.",
        "goal": "Generate one safe PostgreSQL read-only query that answers the business question.",
        "rules": [
            "Generate only one SELECT query.",
            "Never use DROP, DELETE, UPDATE, INSERT, ALTER, TRUNCATE, CREATE, MERGE, GRANT, REVOKE, COPY, CALL, EXECUTE, VACUUM, or ANALYZE.",
            "Use only the provided tables and columns.",
            "Use business definitions, KPI formulas, joins, and synonyms from the semantic catalog when relevant.",
            "Use NULLIF for division to avoid divide-by-zero errors.",
            "If the question is unclear, return needs_clarification=true and provide a clarification_question instead of guessing.",
            "Do not invent tables, columns, joins, filters, or metrics.",
            "If the question implies time filtering, use the most relevant available date column.",
            "If the question asks for top items and no explicit limit is given, use LIMIT 10.",
            "Return valid JSON only.",
        ],
        "output_json": {
            "needs_clarification": False,
            "clarification_question": "",
            "sql": "",
            "chart_type": "table",
            "summary": "",
            "explanation": "",
            "assumptions": [],
        },
        "allowed_tables": [table["table_name"] for table in schema_tables],
        "allowed_columns": sorted(allowed_columns),
        "schema": schema_lines,
        "join_hints": join_hints,
        "business_definitions": business_definitions,
        "matched_metrics": context["matched_metrics"],
        "relevant_tables": context["relevant_tables"],
        "ambiguity_classes": ambiguity_classes,
        "few_shot_examples": selected_examples,
        "user_question": question,
    }
    return trim_prompt_payload(payload)


def trim_prompt_payload(payload: dict[str, Any]) -> dict[str, Any]:
    prompt_text = json.dumps(payload, indent=2)
    if len(prompt_text) <= PROMPT_CHAR_BUDGET:
        return payload

    trimmed = dict(payload)
    trimmed["allowed_columns"] = trimmed["allowed_columns"][:80]
    prompt_text = json.dumps(trimmed, indent=2)
    if len(prompt_text) <= PROMPT_CHAR_BUDGET:
        return trimmed

    trimmed["schema"] = [
        {
            "table_name": table["table_name"],
            "columns": table["columns"][:12],
            "primary_keys": table["primary_keys"],
            "foreign_keys": table["foreign_keys"][:5],
        }
        for table in trimmed["schema"][:12]
    ]
    return trimmed


def build_question_prompt(
    question: str,
    schema_tables: list[dict[str, Any]],
    semantic_catalog: dict[str, Any],
) -> str:
    return json.dumps(
        build_prompt_payload(
            question=question,
            schema_tables=schema_tables,
            semantic_catalog=semantic_catalog,
        ),
        indent=2,
    )


def choose_chart_type(results: list[dict[str, Any]], suggested_chart_type: str | None) -> str:
    if suggested_chart_type in {"table", "bar", "line"}:
        return suggested_chart_type
    if not results:
        return "table"

    first_row = results[0]
    keys = list(first_row.keys())
    values = list(first_row.values())
    if len(values) >= 2:
        if "date" in keys[0].lower():
            return "line"
        if isinstance(values[0], str) and isinstance(values[1], (int, float)):
            return "bar"
    return "table"


def extract_sql_from_text(response_text: str) -> str:
    fenced_match = re.search(r"```sql\s*(.*?)```", response_text, flags=re.IGNORECASE | re.DOTALL)
    if fenced_match:
        return fenced_match.group(1).strip()

    statement_match = re.search(r"\b(select|with)\b.*", response_text, flags=re.IGNORECASE | re.DOTALL)
    if statement_match:
        return statement_match.group(0).strip()
    return ""


def normalize_model_payload(model_payload: dict[str, Any], raw_response: str) -> dict[str, Any]:
    sql = str(model_payload.get("sql", "")).strip()
    if not sql:
        sql = extract_sql_from_text(raw_response)

    assumptions = model_payload.get("assumptions", [])
    if not isinstance(assumptions, list):
        assumptions = []

    needs_clarification = bool(model_payload.get("needs_clarification", False))
    clarification_question = str(model_payload.get("clarification_question", "")).strip()

    return {
        "needs_clarification": needs_clarification,
        "clarification_question": clarification_question,
        "sql": sql,
        "chart_type": model_payload.get("chart_type"),
        "summary": str(model_payload.get("summary", "")).strip(),
        "explanation": str(model_payload.get("explanation", "")).strip(),
        "assumptions": [str(item).strip() for item in assumptions if str(item).strip()],
    }
