#!/usr/bin/env python3
"""FastMCP server exposing safe analytics tools over a SQLite database.

Run locally over stdio::

    python -m analytics_mcp.server        # or:  analytics-mcp

The database served is controlled by the ``ANALYTICS_DB_PATH`` environment
variable (defaults to ``sample.db`` at the project root). Generate the sample
database first with ``python scripts/seed_data.py``.
"""

from __future__ import annotations

import json
from typing import Annotated, Optional

from fastmcp import FastMCP
from pydantic import Field

from . import database
from .database import get_db_path
from .formatting import pagination_meta, rows_to_markdown
from .models import AggFunc, IfExists, ResponseFormat, SortOrder

mcp = FastMCP("analytics_mcp")

_READ_ONLY = {
    "readOnlyHint": True,
    "destructiveHint": False,
    "idempotentHint": True,
    "openWorldHint": False,
}


def _error(exc: Exception) -> str:
    """Format an exception as a concise, actionable tool error string."""
    return f"Error: {exc}"


def _dump(payload) -> str:
    """Serialise a payload to pretty JSON (dates/Decimals fall back to str)."""
    return json.dumps(payload, indent=2, default=str)


@mcp.tool(
    name="analytics_list_tables",
    annotations={"title": "List Tables", **_READ_ONLY},
)
def analytics_list_tables(
    response_format: ResponseFormat = ResponseFormat.markdown,
) -> str:
    """List all user tables in the database together with their row counts.

    Use this first to discover what data is available before describing or
    querying a specific table. It does not read row contents, only metadata.

    Args:
        response_format: ``markdown`` (human-readable, default) or ``json``.

    Returns:
        Markdown table of ``table | rows``, or a JSON object::

            {"count": int, "tables": [{"name": str, "rows": int}, ...]}

        On failure: ``"Error: <message>"``.

    Examples:
        - "What tables are in this database?"
        - "How many rows does each table have?"
    """
    try:
        tables = database.list_tables(get_db_path())
        if response_format == ResponseFormat.json:
            return _dump({"count": len(tables), "tables": tables})
        return rows_to_markdown(
            ["table", "rows"],
            [[t["name"], t["rows"]] for t in tables],
            title="Tables",
            empty="_No tables found in the database._",
        )
    except Exception as exc:  # noqa: BLE001 - surfaced to the model as text
        return _error(exc)


@mcp.tool(
    name="analytics_describe_table",
    annotations={"title": "Describe Table", **_READ_ONLY},
)
def analytics_describe_table(
    table: Annotated[
        str,
        Field(description="Exact table name (see analytics_list_tables).", min_length=1),
    ],
    sample_limit: Annotated[
        int,
        Field(description="Number of sample rows to preview (0-50).", ge=0, le=50),
    ] = 5,
    response_format: ResponseFormat = ResponseFormat.markdown,
) -> str:
    """Show a table's column schema, total row count and a few sample rows.

    Use this after ``analytics_list_tables`` to understand a table's columns
    (names, types, nullability, primary keys) before writing a query.

    Args:
        table: Exact table name.
        sample_limit: How many example rows to include (default 5).
        response_format: ``markdown`` (default) or ``json``.

    Returns:
        Markdown (schema table + sample) or a JSON object::

            {"table": str, "row_count": int,
             "columns": [{"name", "type", "nullable", "primary_key"}],
             "sample_columns": [...], "sample_rows": [[...]]}

        On failure (e.g. unknown table): ``"Error: <message>"`` listing the
        available tables.

    Examples:
        - "What columns does the orders table have?"
        - "Show me a few sample rows from customers."
    """
    try:
        info = database.describe_table(get_db_path(), table, sample_limit=sample_limit)
        if response_format == ResponseFormat.json:
            return _dump(info)
        schema_md = rows_to_markdown(
            ["column", "type", "nullable", "primary_key"],
            [[c["name"], c["type"], c["nullable"], c["primary_key"]] for c in info["columns"]],
            title=f"{info['table']} — {info['row_count']} rows",
        )
        sample_md = rows_to_markdown(
            info["sample_columns"], info["sample_rows"], title="Sample rows"
        )
        return f"{schema_md}\n\n{sample_md}"
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@mcp.tool(
    name="analytics_run_query",
    annotations={"title": "Run Read-Only SQL", **_READ_ONLY},
)
def analytics_run_query(
    sql: Annotated[
        str,
        Field(
            description=(
                "A single read-only SQL statement. Must start with SELECT or "
                "WITH. Writes and multiple statements are rejected."
            ),
            min_length=1,
        ),
    ],
    limit: Annotated[
        int, Field(description="Maximum rows to return (1-500).", ge=1, le=500)
    ] = 50,
    offset: Annotated[
        int, Field(description="Rows to skip, for pagination.", ge=0)
    ] = 0,
    response_format: ResponseFormat = ResponseFormat.markdown,
) -> str:
    """Run a guarded, read-only SQL SELECT query with pagination.

    The query is executed over a read-only connection protected by a SQLite
    authorizer, and is validated to be a single SELECT/WITH statement, so it
    cannot modify data. Results are paginated via ``limit``/``offset``.

    Args:
        sql: A single SELECT (or WITH ... SELECT) statement. Joins, filters,
            grouping and ordering are all supported.
        limit: Max rows to return (default 50, max 500).
        offset: Rows to skip for pagination (default 0).
        response_format: ``markdown`` (default) or ``json``.

    Returns:
        Markdown table of results, or a JSON object::

            {"total": int, "count": int, "offset": int, "has_more": bool,
             "next_offset": int|null, "columns": [...], "rows": [[...]]}

        On failure (write attempt, syntax error, unknown column, ...):
        ``"Error: <message>"``.

    Examples:
        - "SELECT country, COUNT(*) FROM customers GROUP BY country"
        - "SELECT o.id, c.name FROM orders o JOIN customers c ON c.id = o.customer_id"
        - Don't use for writes (INSERT/UPDATE/DROP) — those are rejected.
    """
    try:
        result = database.run_select(get_db_path(), sql, limit=limit, offset=offset)
        meta = pagination_meta(result["total"], result["offset"], result["count"])
        if response_format == ResponseFormat.json:
            return _dump({**meta, "columns": result["columns"], "rows": result["rows"]})
        header = (
            f"Returned {meta['count']} of {meta['total']} rows "
            f"(offset {meta['offset']}"
            + (f", next_offset {meta['next_offset']}" if meta["has_more"] else "")
            + ")"
        )
        table_md = rows_to_markdown(result["columns"], result["rows"])
        return f"{header}\n\n{table_md}"
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@mcp.tool(
    name="analytics_aggregate",
    annotations={"title": "Aggregate By Column", **_READ_ONLY},
)
def analytics_aggregate(
    table: Annotated[str, Field(description="Table to aggregate.", min_length=1)],
    group_by: Annotated[
        str, Field(description="Column to group rows by.", min_length=1)
    ],
    agg: AggFunc = AggFunc.count,
    metric: Annotated[
        Optional[str],
        Field(
            description="Numeric column to aggregate. Required for sum/avg/min/max.",
        ),
    ] = None,
    order: SortOrder = SortOrder.desc,
    limit: Annotated[
        int, Field(description="Maximum groups to return (1-200).", ge=1, le=200)
    ] = 20,
    response_format: ResponseFormat = ResponseFormat.markdown,
) -> str:
    """Group a table by a column and compute an aggregate — no SQL required.

    A convenience workflow tool over the most common analytics pattern.
    Column and table names are validated against the schema, so it is safe
    from injection. For anything more complex, use ``analytics_run_query``.

    Args:
        table: Table name.
        group_by: Column to group by.
        agg: One of ``count``, ``sum``, ``avg``, ``min``, ``max`` (default count).
        metric: Numeric column to aggregate; required unless ``agg='count'``.
        order: Sort groups by the aggregate value, ``desc`` (default) or ``asc``.
        limit: Max number of groups (default 20).
        response_format: ``markdown`` (default) or ``json``.

    Returns:
        Markdown table of ``group_by | value``, or a JSON object including the
        ``generated_sql`` used. On failure: ``"Error: <message>"``.

    Examples:
        - "How many orders per status?"  -> table=orders, group_by=status, agg=count
        - "Average product price by category?" -> table=products, group_by=category,
          agg=avg, metric=price
    """
    try:
        result = database.aggregate(
            get_db_path(),
            table=table,
            group_by=group_by,
            agg=agg.value,
            metric=metric,
            order=order.value,
            limit=limit,
        )
        if response_format == ResponseFormat.json:
            return _dump(result)
        title = (
            f"{result['agg']}("
            + ("*" if result["metric"] is None else result["metric"])
            + f") by {result['group_by']} in {result['table']}"
        )
        return rows_to_markdown(result["columns"], result["rows"], title=title)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


@mcp.tool(
    name="analytics_import_csv",
    annotations={
        "title": "Import CSV Into Table",
        "readOnlyHint": False,
        "destructiveHint": True,
        "idempotentHint": False,
        "openWorldHint": False,
    },
)
def analytics_import_csv(
    csv_path: Annotated[
        str, Field(description="Path to a readable .csv file on disk.", min_length=1)
    ],
    table: Annotated[
        str,
        Field(
            description="Destination table name (letters, digits, underscores).",
            min_length=1,
        ),
    ],
    if_exists: IfExists = IfExists.fail,
) -> str:
    """Load a CSV file into a SQLite table (validated via pandas).

    This is the only WRITE tool. Column types are inferred by pandas. The
    destination table name must be a valid SQL identifier.

    Args:
        csv_path: Path to the CSV file.
        table: Destination table name.
        if_exists: ``fail`` (default — error if the table exists), ``replace``
            (drop and recreate) or ``append`` (add rows).

    Returns:
        A JSON summary::

            {"table": str, "rows_imported": int, "columns": [...],
             "if_exists": str, "columns_with_nulls": {col: null_count}}

        On failure (missing file, empty CSV, invalid name, existing table with
        ``if_exists='fail'``): ``"Error: <message>"``.

    Examples:
        - "Import /data/leads.csv into a table called leads."
        - Use ``if_exists='replace'`` to overwrite an existing table.
    """
    try:
        summary = database.import_csv(
            get_db_path(), csv_path=csv_path, table=table, if_exists=if_exists.value
        )
        return _dump(summary)
    except Exception as exc:  # noqa: BLE001
        return _error(exc)


def main() -> None:
    """Console-script entry point: run the server over stdio."""
    mcp.run()


if __name__ == "__main__":
    main()
