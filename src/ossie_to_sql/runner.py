"""Read-only SQL runners for DuckDB (local CSV/Parquet) and PostgreSQL.

Both `DuckDBRunner` and `PostgresRunner` implement the `QueryRunner` protocol,
re-check SQL with `assert_read_only`, and return plain JSON-serialisable rows.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Protocol

import duckdb

from .compiler import assert_read_only


@dataclass(frozen=True)
class QueryResult:
    """Tabular result returned by a `QueryRunner.execute` call."""

    columns: tuple[str, ...]
    rows: tuple[tuple[Any, ...], ...]
    truncated: bool


class QueryRunner(Protocol):
    """Protocol for read-only SQL execution backends (DuckDB, PostgreSQL, etc.)."""

    def execute(self, sql: str, limit: int = 200) -> QueryResult:
        """Execute a read-only SQL query and return formatted rows.

        Args:
            sql: Single read-only `SELECT ... LIMIT <n>` SQL statement.
            limit: Maximum number of rows to return.

        Returns:
            A `QueryResult` with column names, formatted rows, and a
            `truncated` flag.
        """
        ...


def _format_cell(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, Decimal):
        return float(value)
    if hasattr(value, "isoformat"):
        return value.isoformat(sep=" ") if hasattr(value, "hour") else value.isoformat()
    if isinstance(value, (bytes, bytearray)):
        return value.decode("utf-8", "replace")
    if isinstance(value, (str, int, float, bool)):
        return value
    return str(value)


class DuckDBRunner:
    """Executes compiled read-only SQL against a local CSV/Parquet dataset in DuckDB."""

    def __init__(self, data_path: str | Path, table_name: str) -> None:
        self.data_path = Path(data_path).resolve()
        self.table_name = table_name
        if not self.data_path.is_file():
            raise FileNotFoundError(f"Data file not found: {self.data_path}")

    def execute(self, sql: str, limit: int = 200) -> QueryResult:
        """Execute a read-only SQL query against the dataset view in DuckDB.

        Re-checks `sql` with `assert_read_only`, opens an in-memory DuckDB
        connection, registers `self.data_path` as `VIEW <self.table_name>`,
        and returns JSON-serialisable rows.

        Args:
            sql: Single read-only `SELECT ... LIMIT <n>` SQL statement.
            limit: Maximum number of rows to return; fetches `limit + 1` to
                detect truncation.

        Returns:
            A `QueryResult` with column names, formatted row tuples, and a
            `truncated` flag.

        Raises:
            QueryRefused: If `sql` fails `assert_read_only`.
        """
        # Second line of defence: never trust callers to have run the guard already.
        assert_read_only(sql)

        con = duckdb.connect(":memory:")
        try:
            escaped_path = str(self.data_path).replace("'", "''")
            if self.data_path.suffix.lower() == ".parquet":
                con.execute(
                    f"CREATE VIEW {self.table_name} AS SELECT * FROM read_parquet('{escaped_path}')"
                )
            else:
                con.execute(
                    f"CREATE VIEW {self.table_name} AS SELECT * FROM read_csv_auto('{escaped_path}')"
                )
            cursor = con.execute(sql)
            columns = tuple(desc[0] for desc in (cursor.description or ()))
            fetched = cursor.fetchmany(limit + 1)
            truncated = len(fetched) > limit
            rows = tuple(tuple(_format_cell(value) for value in row) for row in fetched[:limit])
            return QueryResult(columns=columns, rows=rows, truncated=truncated)
        finally:
            con.close()


class PostgresRunner:
    """Executes compiled read-only SQL against a PostgreSQL database via `psycopg`."""

    def __init__(self, dsn: str, statement_timeout_ms: int = 5000) -> None:
        self.dsn = dsn
        self.statement_timeout_ms = statement_timeout_ms

    def execute(self, sql: str, limit: int = 200) -> QueryResult:
        """Execute a read-only SQL query against PostgreSQL.

        Re-checks `sql` with `assert_read_only`, opens a read-only transaction
        with `statement_timeout`, and returns JSON-serialisable rows.

        Args:
            sql: Single read-only `SELECT ... LIMIT <n>` SQL statement.
            limit: Maximum number of rows to return; fetches `limit + 1` to
                detect truncation.

        Returns:
            A `QueryResult` with column names, formatted row tuples, and a
            `truncated` flag.

        Raises:
            QueryRefused: If `sql` fails `assert_read_only`.
            RuntimeError: If `psycopg` is not installed.
        """
        assert_read_only(sql)
        try:
            import psycopg
        except ImportError as exc:
            raise RuntimeError(
                'PostgreSQL support requires psycopg. Install with: uv sync --extra postgres (or pip install "psycopg[binary]").'
            ) from exc

        with psycopg.connect(self.dsn, autocommit=False) as con:
            with con.cursor() as cur:
                cur.execute("SET TRANSACTION READ ONLY")
                cur.execute(f"SET LOCAL statement_timeout = {int(self.statement_timeout_ms)}")
                cur.execute(sql)
                columns = tuple(desc.name for desc in (cur.description or ()))
                fetched = cur.fetchmany(limit + 1)
                truncated = len(fetched) > limit
                rows = tuple(tuple(_format_cell(value) for value in row) for row in fetched[:limit])
            con.rollback()
        return QueryResult(columns=columns, rows=rows, truncated=truncated)
