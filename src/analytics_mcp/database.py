"""SQLite access layer with defence-in-depth read-only safety.

Design notes
------------
The database is untrusted input from the LLM's perspective, so every code path
that touches user-supplied SQL is guarded on **three** independent layers:

1. **Read-only connection** — user queries run over a ``file:...?mode=ro`` URI
   connection, so SQLite itself rejects any write at the storage level.
2. **Authorizer callback** — an allow-list authorizer permits only read
   actions (``SELECT``/``READ``/``FUNCTION``), blocking ``ATTACH``, ``PRAGMA``
   writes, etc. even inside otherwise-valid statements.
3. **Statement validation** — ``run_select`` accepts a single ``SELECT``/``WITH``
   statement only, giving fast, actionable errors before hitting SQLite.

Tools that build SQL internally (``list_tables``, ``describe_table``,
``aggregate``) never interpolate raw user text: table/column names are
validated against the live schema and quoted, so they are injection-safe.
"""

from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd

# Default database lives at the project root (../../sample.db from this file).
DEFAULT_DB_PATH = Path(__file__).resolve().parents[2] / "sample.db"

_IDENTIFIER_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")

# Authorizer actions we consider safe (read-only). Built defensively with
# ``getattr`` so the module still imports if a constant is unavailable.
_ALLOWED_ACTIONS = {
    getattr(sqlite3, name)
    for name in ("SQLITE_SELECT", "SQLITE_READ", "SQLITE_FUNCTION", "SQLITE_RECURSIVE")
    if hasattr(sqlite3, name)
}


def get_db_path() -> Path:
    """Resolve the active database path from ``ANALYTICS_DB_PATH`` or default."""
    return Path(os.environ.get("ANALYTICS_DB_PATH", str(DEFAULT_DB_PATH)))


def _read_only_authorizer(action: int, *_: Any) -> int:
    """Allow only read actions; deny everything else."""
    if action in _ALLOWED_ACTIONS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def _connect_ro(path: Path, restrict: bool = False) -> sqlite3.Connection:
    """Open a read-only connection.

    Args:
        path: Path to the SQLite database file.
        restrict: When ``True``, install the allow-list authorizer (used for
            untrusted user SQL). Internal, trusted queries pass ``False`` so
            they may use ``PRAGMA`` for introspection.
    """
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(
            f"Database not found at '{p}'. Generate it with "
            f"`python scripts/seed_data.py`, or set ANALYTICS_DB_PATH to an "
            f"existing SQLite file."
        )
    con = sqlite3.connect(f"file:{p}?mode=ro", uri=True)
    if restrict:
        con.set_authorizer(_read_only_authorizer)
    return con


def _assert_table_exists(con: sqlite3.Connection, table: str) -> None:
    """Raise ``ValueError`` (listing valid tables) if ``table`` is unknown."""
    row = con.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name = ?",
        (table,),
    ).fetchone()
    if row is None:
        available = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )]
        raise ValueError(
            f"Table '{table}' not found. Available tables: "
            f"{', '.join(available) or '(none)'}."
        )


def _column_names(con: sqlite3.Connection, table: str) -> List[str]:
    """Return the column names for a validated table."""
    return [r[1] for r in con.execute(f'PRAGMA table_info("{table}")').fetchall()]


def _validate_select(sql: str) -> str:
    """Validate that ``sql`` is a single read-only SELECT/WITH statement.

    Returns the cleaned statement (trailing semicolon stripped).
    Raises ``ValueError`` with an actionable message otherwise.
    """
    cleaned = sql.strip()
    while cleaned.endswith(";"):
        cleaned = cleaned[:-1].strip()
    if not cleaned:
        raise ValueError("Query is empty. Provide a SELECT statement.")
    if ";" in cleaned:
        raise ValueError(
            "Multiple statements are not allowed. Submit a single SELECT query."
        )
    head = cleaned.lstrip("(").lower()
    if not (head.startswith("select") or head.startswith("with")):
        raise ValueError(
            "Only read-only queries are permitted. The statement must start "
            "with SELECT or WITH."
        )
    return cleaned


# --------------------------------------------------------------------------- #
# Public data operations                                                       #
# --------------------------------------------------------------------------- #

def list_tables(path: Path) -> List[Dict[str, Any]]:
    """List user tables with their row counts."""
    con = _connect_ro(path)
    try:
        names = [r[0] for r in con.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        )]
        return [
            {"name": name, "rows": con.execute(f'SELECT COUNT(*) FROM "{name}"').fetchone()[0]}
            for name in names
        ]
    finally:
        con.close()


def describe_table(path: Path, table: str, sample_limit: int = 5) -> Dict[str, Any]:
    """Return schema, row count and a small sample for ``table``."""
    con = _connect_ro(path)
    try:
        _assert_table_exists(con, table)
        columns = [
            {
                "name": name,
                "type": (ctype or ""),
                "nullable": not bool(notnull),
                "primary_key": bool(pk),
            }
            for _cid, name, ctype, notnull, _dflt, pk in con.execute(
                f'PRAGMA table_info("{table}")'
            ).fetchall()
        ]
        total = con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
        cur = con.execute(f'SELECT * FROM "{table}" LIMIT ?', (sample_limit,))
        sample_columns = [d[0] for d in cur.description] if cur.description else []
        sample_rows = [list(r) for r in cur.fetchall()]
        return {
            "table": table,
            "row_count": total,
            "columns": columns,
            "sample_columns": sample_columns,
            "sample_rows": sample_rows,
        }
    finally:
        con.close()


def run_select(path: Path, sql: str, limit: int = 50, offset: int = 0) -> Dict[str, Any]:
    """Execute a guarded read-only SELECT with pagination.

    The user statement is wrapped as a sub-query so ``LIMIT``/``OFFSET`` and a
    ``COUNT(*)`` can be applied uniformly to any SELECT/WITH query.
    """
    cleaned = _validate_select(sql)
    con = _connect_ro(path, restrict=True)
    try:
        total = con.execute(f"SELECT COUNT(*) FROM ({cleaned}) AS _sub").fetchone()[0]
        cur = con.execute(
            f"SELECT * FROM ({cleaned}) AS _sub LIMIT ? OFFSET ?",
            (limit, offset),
        )
        columns = [d[0] for d in cur.description] if cur.description else []
        rows = [list(r) for r in cur.fetchall()]
        return {
            "columns": columns,
            "rows": rows,
            "total": total,
            "offset": offset,
            "count": len(rows),
        }
    finally:
        con.close()


def aggregate(
    path: Path,
    table: str,
    group_by: str,
    agg: str = "count",
    metric: Optional[str] = None,
    order: str = "desc",
    limit: int = 20,
) -> Dict[str, Any]:
    """Group ``table`` by a column and apply an aggregate function.

    Table and column names are validated against the live schema and quoted,
    so this is safe from SQL injection even though it builds SQL dynamically.
    """
    agg = agg.lower()
    valid_aggs = {"count", "sum", "avg", "min", "max"}
    if agg not in valid_aggs:
        raise ValueError(f"agg must be one of: {', '.join(sorted(valid_aggs))}.")

    con = _connect_ro(path)
    try:
        _assert_table_exists(con, table)
        columns = set(_column_names(con, table))
        if group_by not in columns:
            raise ValueError(
                f"Column '{group_by}' not in table '{table}'. "
                f"Available columns: {', '.join(sorted(columns))}."
            )
        if agg == "count":
            metric_sql = "COUNT(*)"
        else:
            if not metric:
                raise ValueError(f"A 'metric' column is required for agg='{agg}'.")
            if metric not in columns:
                raise ValueError(
                    f"Column '{metric}' not in table '{table}'. "
                    f"Available columns: {', '.join(sorted(columns))}."
                )
            metric_sql = f'{agg.upper()}("{metric}")'

        direction = "ASC" if str(order).lower() == "asc" else "DESC"
        sql = (
            f'SELECT "{group_by}" AS "{group_by}", {metric_sql} AS value '
            f'FROM "{table}" GROUP BY "{group_by}" ORDER BY value {direction} LIMIT ?'
        )
        cur = con.execute(sql, (limit,))
        columns_out = [d[0] for d in cur.description]
        rows = [list(r) for r in cur.fetchall()]
        return {
            "table": table,
            "group_by": group_by,
            "agg": agg,
            "metric": None if agg == "count" else metric,
            "columns": columns_out,
            "rows": rows,
            "count": len(rows),
            "generated_sql": sql.replace(" LIMIT ?", f" LIMIT {limit}"),
        }
    finally:
        con.close()


def import_csv(
    path: Path,
    csv_path: str,
    table: str,
    if_exists: str = "fail",
) -> Dict[str, Any]:
    """Validate and load a CSV file into a new/existing table via pandas."""
    if if_exists not in {"fail", "replace", "append"}:
        raise ValueError("if_exists must be one of: fail, replace, append.")
    if not _IDENTIFIER_RE.fullmatch(table):
        raise ValueError(
            "table must be a valid identifier (letters, digits and underscores; "
            "not starting with a digit)."
        )
    source = Path(csv_path)
    if not source.exists():
        raise FileNotFoundError(f"CSV file not found: {source}")

    frame = pd.read_csv(source)
    if frame.empty:
        raise ValueError("CSV contains a header but no data rows.")

    con = sqlite3.connect(str(Path(path)))
    try:
        frame.to_sql(table, con, if_exists=if_exists, index=False)
        con.commit()
    finally:
        con.close()

    null_counts = {
        col: int(frame[col].isna().sum())
        for col in frame.columns
        if int(frame[col].isna().sum()) > 0
    }
    return {
        "table": table,
        "rows_imported": int(len(frame)),
        "columns": list(frame.columns),
        "if_exists": if_exists,
        "columns_with_nulls": null_counts,
    }
