#!/usr/bin/env python3
"""Generate (or regenerate) the sample SQLite database.

Usage::

    python scripts/seed_data.py

Writes to ``ANALYTICS_DB_PATH`` if set, otherwise ``sample.db`` at the project
root. Works whether or not the package has been installed (it adds ``src`` to
``sys.path`` as a fallback).
"""

import sys
from pathlib import Path

try:
    from analytics_mcp.database import get_db_path
    from analytics_mcp.sample_data import build_database
except ModuleNotFoundError:  # running from a source checkout without install
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from analytics_mcp.database import get_db_path
    from analytics_mcp.sample_data import build_database


def main() -> None:
    path = get_db_path()
    summary = build_database(path)
    print(f"Created sample database at: {path}")
    for table, count in summary.items():
        print(f"  {table}: {count} rows")


if __name__ == "__main__":
    main()
