from collections.abc import Mapping
from typing import Any

from sqlalchemy import URL, MetaData, Table, create_engine, func, inspect, select, text
from sqlalchemy.exc import SQLAlchemyError


def test_database_connection(database_url: str) -> tuple[bool, str]:
    try:
        engine = create_engine(database_url, pool_pre_ping=True)
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        engine.dispose()
        return True, "Database connection succeeded."
    except SQLAlchemyError as exc:
        return False, f"Database connection failed: {exc}"


def build_database_url(connection_details: Mapping[str, object]) -> str:
    return URL.create(
        drivername="postgresql+psycopg",
        username=str(connection_details["username"]),
        password=str(connection_details["password"]),
        host=str(connection_details["host"]),
        port=int(connection_details["port"]),
        database=str(connection_details["database_name"]),
    ).render_as_string(hide_password=False)


def scan_database_schema(database_url: str, sample_limit: int = 3) -> list[dict[str, Any]]:
    engine = create_engine(database_url, pool_pre_ping=True)
    metadata = MetaData()

    try:
        inspector = inspect(engine)
        table_names = sorted(inspector.get_table_names())
        tables: list[dict[str, Any]] = []

        with engine.connect() as connection:
            for table_name in table_names:
                tables.append(scan_table_schema(inspector, metadata, connection, engine, table_name, sample_limit))

        return tables
    finally:
        engine.dispose()


def scan_table_schema(
    inspector: Any,
    metadata: MetaData,
    connection: Any,
    engine: Any,
    table_name: str,
    sample_limit: int,
) -> dict[str, Any]:
    columns = sorted(inspector.get_columns(table_name), key=lambda column: column["name"])
    primary_key = inspector.get_pk_constraint(table_name)
    foreign_keys = inspector.get_foreign_keys(table_name)
    indexes = inspector.get_indexes(table_name)
    warnings: list[str] = []
    row_count: int | None = None
    sample_rows: list[dict[str, Any]] = []

    try:
        table = Table(table_name, metadata, autoload_with=engine)
        row_count = connection.execute(select(func.count()).select_from(table)).scalar_one()
    except SQLAlchemyError as exc:
        warnings.append(f"Row count unavailable: {exc}")
        table = None

    if table is not None:
        try:
            sample_rows_result = connection.execute(select(table).limit(sample_limit))
            sample_rows = [dict(row._mapping) for row in sample_rows_result]
        except SQLAlchemyError as exc:
            warnings.append(f"Sample rows unavailable: {exc}")

    return {
        "table_name": table_name,
        "columns": [
            {
                "name": column["name"],
                "type": str(column["type"]),
                "nullable": bool(column.get("nullable", True)),
            }
            for column in columns
        ],
        "primary_keys": sorted(list(primary_key.get("constrained_columns", []) or [])),
        "foreign_keys": [
            {
                "constrained_columns": sorted(
                    list(foreign_key.get("constrained_columns", []) or [])
                ),
                "referred_table": foreign_key.get("referred_table"),
                "referred_columns": sorted(list(foreign_key.get("referred_columns", []) or [])),
            }
            for foreign_key in foreign_keys
        ],
        "indexes": sorted([index["name"] for index in indexes if index.get("name")]),
        "row_count": int(row_count) if row_count is not None else None,
        "sample_rows": sample_rows,
        "scan_warnings": warnings,
    }
def execute_readonly_sql(database_url: str, sql: str, max_rows: int = 200) -> list[dict[str, Any]]:
    engine = create_engine(database_url, pool_pre_ping=True)
    try:
        with engine.connect() as connection:
            connection.execute(text("SET statement_timeout TO 30000"))
            result = connection.execute(text(sql))
            return [dict(row._mapping) for row in result.fetchmany(max_rows)]
    finally:
        engine.dispose()
