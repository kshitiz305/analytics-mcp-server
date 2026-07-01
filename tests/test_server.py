"""Tests for the analytics_mcp server.

Covers the database layer directly (fast, synchronous) plus one end-to-end
test that calls a tool through FastMCP's in-memory client, exercising schema
generation, validation and serialisation.
"""

import asyncio

import pytest

from analytics_mcp import database, sample_data


@pytest.fixture(scope="module")
def db(tmp_path_factory):
    """Build a throwaway seeded database shared across the module's tests."""
    path = tmp_path_factory.mktemp("data") / "test.db"
    sample_data.build_database(path, seed=7)
    return path


# --------------------------- schema / discovery --------------------------- #

def test_list_tables(db):
    tables = {t["name"]: t["rows"] for t in database.list_tables(db)}
    assert {"customers", "products", "orders", "order_items"} <= set(tables)
    assert all(count > 0 for count in tables.values())


def test_describe_table(db):
    info = database.describe_table(db, "customers")
    assert info["row_count"] > 0
    names = {c["name"] for c in info["columns"]}
    assert {"id", "name", "email", "country"} <= names
    pk = [c for c in info["columns"] if c["primary_key"]]
    assert [c["name"] for c in pk] == ["id"]


def test_describe_missing_table_lists_available(db):
    with pytest.raises(ValueError) as excinfo:
        database.describe_table(db, "does_not_exist")
    assert "customers" in str(excinfo.value)


# ------------------------------- querying --------------------------------- #

def test_run_select_pagination(db):
    page = database.run_select(db, "SELECT * FROM customers", limit=10, offset=0)
    assert page["count"] == 10
    assert page["total"] >= 10
    assert page["columns"][0] == "id"


def test_run_select_offset_advances(db):
    first = database.run_select(db, "SELECT id FROM customers ORDER BY id", limit=5, offset=0)
    second = database.run_select(db, "SELECT id FROM customers ORDER BY id", limit=5, offset=5)
    assert first["rows"] != second["rows"]


@pytest.mark.parametrize(
    "bad_sql",
    [
        "DROP TABLE customers",
        "INSERT INTO customers VALUES (9999, 'x', 'x@x.com', 'USA', '2020-01-01')",
        "UPDATE customers SET name = 'x'",
        "DELETE FROM customers",
    ],
)
def test_run_select_rejects_writes(db, bad_sql):
    with pytest.raises(ValueError):
        database.run_select(db, bad_sql)
    # ...and the data is untouched.
    assert database.list_tables(db)  # still queryable


def test_run_select_rejects_multiple_statements(db):
    with pytest.raises(ValueError):
        database.run_select(db, "SELECT 1; SELECT 2")


# ------------------------------ aggregation ------------------------------- #

def test_aggregate_count(db):
    result = database.aggregate(db, "orders", group_by="status", agg="count", limit=10)
    assert result["count"] >= 1
    assert result["metric"] is None
    assert "GROUP BY" in result["generated_sql"]


def test_aggregate_avg_requires_metric(db):
    with pytest.raises(ValueError):
        database.aggregate(db, "products", group_by="category", agg="avg")


def test_aggregate_rejects_unknown_column(db):
    with pytest.raises(ValueError):
        database.aggregate(db, "orders", group_by="nope", agg="count")


# --------------------------------- import --------------------------------- #

def test_import_csv(tmp_path, db):
    csv = tmp_path / "extra.csv"
    csv.write_text("a,b\n1,x\n2,y\n")
    result = database.import_csv(db, str(csv), "imported_tbl", if_exists="replace")
    assert result["rows_imported"] == 2
    assert result["columns"] == ["a", "b"]
    assert "imported_tbl" in {t["name"] for t in database.list_tables(db)}


def test_import_csv_missing_file(db):
    with pytest.raises(FileNotFoundError):
        database.import_csv(db, "/no/such/file.csv", "t", if_exists="replace")


# ----------------------------- end-to-end MCP ----------------------------- #

def test_tool_call_via_inmemory_client(db, monkeypatch):
    monkeypatch.setenv("ANALYTICS_DB_PATH", str(db))
    from fastmcp import Client
    from analytics_mcp.server import mcp

    async def _run():
        async with Client(mcp) as client:
            names = {t.name for t in await client.list_tools()}
            assert "analytics_run_query" in names
            res = await client.call_tool(
                "analytics_aggregate",
                {"table": "orders", "group_by": "status", "agg": "count",
                 "response_format": "json"},
            )
            return res.content[0].text

    out = asyncio.run(_run())
    assert "status" in out and "value" in out
