"""Python filtering and aggregation alternative."""

from __future__ import annotations

from typing import Any


def setup(config: dict[str, Any]) -> None:
    if config:
        raise ValueError("Python aggregate candidate accepts no configuration")


def execute(state: None, value: dict[str, Any]) -> dict[str, int]:
    query_region = value["query_region"]
    count = 0
    total = 0
    for region, amount in value["rows"]:
        if region == query_region:
            count += 1
            total += amount
    return {"count": count, "total": total}


def teardown(state: None) -> None:
    pass
