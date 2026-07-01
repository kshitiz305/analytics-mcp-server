"""Shared enums used for tool inputs.

Using ``str`` mixin enums keeps the generated JSON schema clean (the client
sends plain strings like ``"markdown"``) while giving us type safety in code.
"""

from enum import Enum


class ResponseFormat(str, Enum):
    """Output format for tool responses."""

    markdown = "markdown"
    json = "json"


class AggFunc(str, Enum):
    """Supported aggregation functions for :func:`analytics_aggregate`."""

    count = "count"
    sum = "sum"
    avg = "avg"
    min = "min"
    max = "max"


class SortOrder(str, Enum):
    """Sort direction for aggregation results."""

    asc = "asc"
    desc = "desc"


class IfExists(str, Enum):
    """Behaviour when the target table already exists during CSV import."""

    fail = "fail"
    replace = "replace"
    append = "append"
