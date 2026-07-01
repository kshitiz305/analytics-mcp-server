"""Helpers for formatting tool output as JSON or human-readable Markdown."""

from typing import Any, Dict, List, Optional, Sequence


def pagination_meta(total: int, offset: int, count: int) -> Dict[str, Any]:
    """Build a standard pagination metadata block.

    Args:
        total: Total number of rows matching the query.
        offset: Current offset applied to the result set.
        count: Number of rows returned in this page.

    Returns:
        Dict with ``total``, ``count``, ``offset``, ``has_more`` and
        ``next_offset`` keys.
    """
    has_more = (offset + count) < total
    return {
        "total": total,
        "count": count,
        "offset": offset,
        "has_more": has_more,
        "next_offset": (offset + count) if has_more else None,
    }


def _cell(value: Any) -> str:
    """Render a single cell for a Markdown table.

    Floats are trimmed to at most 4 decimal places for readability (this is a
    display-only concern; JSON output keeps full precision). Pipes and
    newlines are escaped so they don't break the table layout.
    """
    if value is None:
        return ""
    if isinstance(value, float):
        value = f"{value:.4f}".rstrip("0").rstrip(".")
    return str(value).replace("|", "\\|").replace("\n", " ")


def rows_to_markdown(
    columns: Sequence[str],
    rows: Sequence[Sequence[Any]],
    title: Optional[str] = None,
    empty: str = "_No rows._",
) -> str:
    """Render tabular data as a GitHub-flavoured Markdown table.

    Args:
        columns: Column headers.
        rows: Row values (each row a sequence aligned with ``columns``).
        title: Optional heading rendered above the table.
        empty: Text to show when there are no rows.

    Returns:
        A Markdown string.
    """
    lines: List[str] = []
    if title:
        lines += [f"### {title}", ""]
    if not rows:
        lines.append(empty)
        return "\n".join(lines)
    lines.append("| " + " | ".join(str(c) for c in columns) + " |")
    lines.append("| " + " | ".join("---" for _ in columns) + " |")
    for row in rows:
        lines.append("| " + " | ".join(_cell(v) for v in row) + " |")
    return "\n".join(lines)
