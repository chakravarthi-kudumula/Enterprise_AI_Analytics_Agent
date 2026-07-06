import csv
import hashlib
import io
import time
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.exc import DBAPIError, OperationalError, ProgrammingError, SQLAlchemyError

from backend.config import settings
from backend.schemas import SQLExecutionResult


def serialize_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    return value


def fingerprint_query(sql: str, page: int, page_size: int) -> str:
    digest = hashlib.sha256(f"{sql}|{page}|{page_size}".encode("utf-8")).hexdigest()
    return digest[:16]


def paginate_sql(sql: str, page: int, page_size: int) -> str:
    offset = (page - 1) * page_size
    return f"{sql}\nOFFSET {offset}"


def shape_results(
    rows: list[dict[str, Any]],
    max_columns: int,
) -> tuple[list[dict[str, Any]], int, bool]:
    if not rows:
        return rows, 0, False

    ordered_columns = list(rows[0].keys())
    column_limit_applied = len(ordered_columns) > max_columns
    limited_columns = ordered_columns[:max_columns]

    shaped_rows = []
    for row in rows:
        shaped_rows.append({column: serialize_value(row.get(column)) for column in limited_columns})

    return shaped_rows, len(limited_columns), column_limit_applied


def build_csv(rows: list[dict[str, Any]]) -> str:
    if not rows:
        return ""
    buffer = io.StringIO()
    writer = csv.DictWriter(buffer, fieldnames=list(rows[0].keys()))
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def categorize_db_error(exc: Exception) -> tuple[str, bool]:
    message = str(exc).lower()
    if "statement timeout" in message:
        return "timeout", True
    if "permission denied" in message:
        return "permission", False
    if isinstance(exc, ProgrammingError) or "syntax error" in message:
        return "syntax", False
    if isinstance(exc, OperationalError):
        return "connection", False
    if isinstance(exc, DBAPIError):
        return "runtime", False
    return "execution", False


def execute_validated_sql(
    database_url: str,
    sql: str,
    *,
    page: int = 1,
    page_size: int | None = None,
    max_rows: int | None = None,
    max_columns: int | None = None,
    timeout_ms: int | None = None,
    row_limit_applied: bool = False,
    cached_result: SQLExecutionResult | None = None,
) -> SQLExecutionResult:
    effective_page_size = min(page_size or settings.default_page_size, settings.max_page_size)
    effective_max_rows = max_rows or settings.max_result_rows
    effective_max_columns = max_columns or settings.max_result_columns
    effective_timeout_ms = timeout_ms or settings.query_timeout_ms
    query_fingerprint = fingerprint_query(sql, page, effective_page_size)

    if cached_result is not None:
        cached_copy = cached_result.model_copy(deep=True)
        cached_copy.cache_hit = True
        return cached_copy

    engine = create_engine(database_url, pool_pre_ping=True)
    started_at = time.perf_counter()

    try:
        paginated_sql = paginate_sql(sql, page, effective_page_size)
        with engine.connect() as connection:
            connection.execute(text(f"SET statement_timeout TO {effective_timeout_ms}"))
            result = connection.execute(text(paginated_sql))
            fetched_rows = [dict(row._mapping) for row in result.fetchmany(effective_max_rows)]

        shaped_rows, returned_columns, column_limit_applied = shape_results(
            fetched_rows,
            max_columns=effective_max_columns,
        )
        warnings: list[str] = []
        if column_limit_applied:
            warnings.append(f"Result columns were capped at {effective_max_columns}.")
        if len(fetched_rows) >= effective_max_rows:
            warnings.append(f"Result rows were capped at {effective_max_rows}.")

        execution_ms = int((time.perf_counter() - started_at) * 1000)
        return SQLExecutionResult(
            ok=True,
            results=shaped_rows,
            row_count=len(fetched_rows),
            returned_rows=len(shaped_rows),
            returned_columns=returned_columns,
            execution_ms=execution_ms,
            timed_out=False,
            row_limit_applied=row_limit_applied,
            column_limit_applied=column_limit_applied,
            warnings=warnings,
            page=page,
            page_size=effective_page_size,
            total_available_rows=len(fetched_rows),
            cache_hit=False,
            query_fingerprint=query_fingerprint,
            csv_data=build_csv(shaped_rows),
        )
    except (OperationalError, ProgrammingError, DBAPIError, SQLAlchemyError) as exc:
        execution_ms = int((time.perf_counter() - started_at) * 1000)
        error_type, timed_out = categorize_db_error(exc)
        return SQLExecutionResult(
            ok=False,
            results=[],
            row_count=0,
            returned_rows=0,
            returned_columns=0,
            execution_ms=execution_ms,
            timed_out=timed_out,
            row_limit_applied=row_limit_applied,
            column_limit_applied=False,
            warnings=[],
            error_type=error_type,
            error_message=str(exc),
            page=page,
            page_size=effective_page_size,
            total_available_rows=0,
            cache_hit=False,
            query_fingerprint=query_fingerprint,
            csv_data="",
        )
    finally:
        engine.dispose()


def explain_validated_sql(
    database_url: str,
    sql: str,
    *,
    timeout_ms: int | None = None,
) -> tuple[bool, list[str], str]:
    effective_timeout_ms = timeout_ms or settings.query_timeout_ms
    engine = create_engine(database_url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            connection.execute(text(f"SET statement_timeout TO {effective_timeout_ms}"))
            result = connection.execute(text(f"EXPLAIN {sql}"))
            plan_rows = result.fetchall()
        plan_lines = [str(row[0]) for row in plan_rows]
        return True, plan_lines, ""
    except (OperationalError, ProgrammingError, DBAPIError, SQLAlchemyError) as exc:
        return False, [], str(exc)
    finally:
        engine.dispose()
