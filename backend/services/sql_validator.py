import re
from typing import Any

from backend.schemas import SQLValidationResult


FORBIDDEN_KEYWORDS = [
    "insert",
    "update",
    "delete",
    "drop",
    "alter",
    "create",
    "truncate",
    "grant",
    "revoke",
    "merge",
    "copy",
    "call",
    "execute",
    "vacuum",
    "analyze",
]

SQL_KEYWORDS = {
    "select",
    "from",
    "where",
    "join",
    "left",
    "right",
    "inner",
    "outer",
    "full",
    "on",
    "and",
    "or",
    "not",
    "as",
    "case",
    "when",
    "then",
    "else",
    "end",
    "group",
    "order",
    "by",
    "limit",
    "having",
    "distinct",
    "union",
    "all",
    "with",
    "asc",
    "desc",
    "nullif",
    "sum",
    "avg",
    "count",
    "min",
    "max",
    "current_date",
    "interval",
    "true",
    "false",
    "null",
}


def normalize_sql(sql: str) -> str:
    normalized = re.sub(r"/\*.*?\*/", "", sql, flags=re.DOTALL)
    normalized = re.sub(r"--.*?$", "", normalized, flags=re.MULTILINE).strip()
    return normalized.rstrip(";")


def apply_row_limit(sql: str, max_rows: int) -> tuple[str, bool]:
    lowered = sql.lower()
    if re.search(r"\blimit\s+\d+\b", lowered):
        return sql, False
    return f"{sql}\nLIMIT {max_rows}", True


def extract_table_aliases(sql: str) -> dict[str, str]:
    matches = re.findall(
        r"\b(?:from|join)\s+([a-zA-Z_][a-zA-Z0-9_\.]*)(?:\s+(?:as\s+)?([a-zA-Z_][a-zA-Z0-9_]*))?",
        sql,
        flags=re.IGNORECASE,
    )
    alias_map: dict[str, str] = {}
    for table_ref, alias in matches:
        table_name = table_ref.split(".")[-1]
        alias_map[table_name] = table_name
        if alias and alias.lower() not in SQL_KEYWORDS:
            alias_map[alias] = table_name
    return alias_map


def extract_table_references(sql: str) -> set[str]:
    alias_map = extract_table_aliases(sql)
    return {table_name for key, table_name in alias_map.items() if key == table_name}


def extract_column_references(sql: str, alias_map: dict[str, str]) -> set[str]:
    matches = re.findall(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\.([a-zA-Z_][a-zA-Z0-9_]*)\b", sql)
    resolved_columns = set()
    for prefix, column in matches:
        resolved_table = alias_map.get(prefix, prefix)
        resolved_columns.add(f"{resolved_table}.{column}")
    return resolved_columns


def extract_output_aliases(sql: str) -> set[str]:
    aliases = set(
        re.findall(r"\bas\s+([a-zA-Z_][a-zA-Z0-9_]*)\b", sql, flags=re.IGNORECASE)
    )
    return {alias.lower() for alias in aliases}


def extract_function_names(sql: str) -> set[str]:
    return {name.lower() for name in re.findall(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\s*\(", sql)}


def contains_select_star(sql: str) -> bool:
    return bool(re.search(r"\bselect\s+distinct\s+\*|\bselect\s+\*", sql, flags=re.IGNORECASE))


def count_joins(sql: str) -> int:
    return len(re.findall(r"\bjoin\b", sql, flags=re.IGNORECASE))


def has_where_clause(sql: str) -> bool:
    return bool(re.search(r"\bwhere\b", sql, flags=re.IGNORECASE))


def add_expensive_query_warnings(sql: str, warnings: list[str]) -> None:
    lowered = sql.lower()
    if contains_select_star(sql):
        warnings.append("Query uses SELECT *; consider selecting only the needed columns.")
    if count_joins(sql) >= 3:
        warnings.append("Query joins many tables and may be expensive to execute.")
    if not has_where_clause(sql) and ("group by" not in lowered) and ("limit" in lowered):
        warnings.append("Query has no WHERE clause and may scan a large portion of the table.")
    if "order by" in lowered and "limit" not in lowered:
        warnings.append("Query sorts results without an explicit LIMIT and may be expensive.")


def extract_unqualified_identifiers(sql: str) -> set[str]:
    without_qualified_refs = re.sub(
        r"\b[a-zA-Z_][a-zA-Z0-9_]*\.[a-zA-Z_][a-zA-Z0-9_]*\b",
        " ",
        sql,
    )
    tokens = re.findall(r"\b([a-zA-Z_][a-zA-Z0-9_]*)\b", without_qualified_refs)
    return {token.lower() for token in tokens}


def validate_unqualified_columns(
    sql: str,
    referenced_tables: set[str],
    schema_tables: list[dict[str, Any]],
    alias_map: dict[str, str],
) -> tuple[bool, str, list[str]]:
    warnings: list[str] = []
    output_aliases = extract_output_aliases(sql)
    function_names = extract_function_names(sql)
    identifiers = extract_unqualified_identifiers(sql)
    referenced_prefixes = {prefix.lower() for prefix in alias_map}

    available_by_table = {
        table["table_name"]: {column["name"].lower() for column in table.get("columns", [])}
        for table in schema_tables
    }
    global_columns: dict[str, set[str]] = {}
    for table_name, columns in available_by_table.items():
        for column_name in columns:
            global_columns.setdefault(column_name, set()).add(table_name)

    ignored = SQL_KEYWORDS | output_aliases | function_names | referenced_prefixes | {
        "days",
        "day",
        "month",
        "year",
    }

    for identifier in identifiers:
        if identifier in ignored:
            continue
        if identifier not in global_columns:
            continue
        matching_tables = global_columns[identifier].intersection(referenced_tables) if referenced_tables else global_columns[identifier]
        if not matching_tables:
            return False, f"Blocked: referenced column does not exist in scanned schema ({identifier})", warnings
        if len(matching_tables) > 1:
            return (
                False,
                f"Blocked: unqualified column is ambiguous across multiple tables ({identifier})",
                warnings,
            )
    return True, "", warnings


def validate_sql_against_schema(
    sql: str,
    schema_tables: list[dict[str, Any]],
    max_rows: int,
) -> SQLValidationResult:
    normalized = normalize_sql(sql)
    lowered = normalized.lower()
    warnings: list[str] = []

    if not normalized:
        return SQLValidationResult(safe=False, blocked_reason="Blocked: empty SQL query")
    if normalized.count(";") > 0:
        return SQLValidationResult(safe=False, blocked_reason="Blocked: multiple SQL statements are not allowed")

    for keyword in FORBIDDEN_KEYWORDS:
        if re.search(rf"\b{keyword}\b", lowered):
            return SQLValidationResult(
                safe=False,
                blocked_reason=f"Blocked: unsafe SQL operation ({keyword.upper()})",
            )
    if not lowered.startswith(("select", "with")):
        return SQLValidationResult(safe=False, blocked_reason="Blocked: only SELECT queries are allowed")

    available_tables = {table["table_name"] for table in schema_tables}
    available_columns = {
        f"{table['table_name']}.{column['name']}"
        for table in schema_tables
        for column in table.get("columns", [])
    }

    alias_map = extract_table_aliases(normalized)
    referenced_tables = extract_table_references(normalized)
    missing_tables = sorted([table for table in referenced_tables if table not in available_tables])
    if missing_tables:
        return SQLValidationResult(
            safe=False,
            blocked_reason=f"Blocked: referenced table does not exist in scanned schema ({', '.join(missing_tables)})",
        )

    referenced_columns = extract_column_references(normalized, alias_map)
    missing_columns = sorted([column for column in referenced_columns if column not in available_columns])
    if missing_columns:
        return SQLValidationResult(
            safe=False,
            blocked_reason=f"Blocked: referenced column does not exist in scanned schema ({', '.join(missing_columns)})",
            referenced_tables=sorted(referenced_tables),
            referenced_columns=sorted(referenced_columns),
        )

    unqualified_ok, unqualified_reason, unqualified_warnings = validate_unqualified_columns(
        normalized,
        referenced_tables,
        schema_tables,
        alias_map,
    )
    warnings.extend(unqualified_warnings)
    if not unqualified_ok:
        return SQLValidationResult(
            safe=False,
            blocked_reason=unqualified_reason,
            referenced_tables=sorted(referenced_tables),
            referenced_columns=sorted(referenced_columns),
        )

    add_expensive_query_warnings(normalized, warnings)

    normalized, row_limit_applied = apply_row_limit(normalized, max_rows)
    if row_limit_applied:
        warnings.append(f"A row limit of {max_rows} was applied automatically.")

    warnings.append("Query execution uses a 30-second timeout.")

    return SQLValidationResult(
        safe=True,
        blocked_reason="",
        normalized_sql=normalized,
        warnings=warnings,
        row_limit_applied=row_limit_applied,
        referenced_tables=sorted(referenced_tables),
        referenced_columns=sorted(referenced_columns),
    )
