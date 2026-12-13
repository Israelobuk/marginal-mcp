"""SQLite covering-index alternative for region aggregation."""

from __future__ import annotations

import sqlite3
from typing import Any


def setup(config: dict[str, Any]) -> sqlite3.Connection:
    if config:
        raise ValueError("covering-index candidate accepts no configuration")
    return sqlite3.connect(":memory:")


def execute(state: sqlite3.Connection, value: dict[str, Any]) -> dict[str, int]:
    state.execute("DROP TABLE IF EXISTS events")
    state.execute("CREATE TABLE events(region TEXT NOT NULL, amount INTEGER NOT NULL)")
    state.executemany("INSERT INTO events VALUES (?, ?)", value["rows"])
    state.execute("CREATE INDEX events_region_amount_idx ON events(region, amount)")
    row = state.execute(
        "SELECT count(*), coalesce(sum(amount), 0) FROM events WHERE region = ?",
        (value["query_region"],),
    ).fetchone()
    assert row is not None
    return {"count": int(row[0]), "total": int(row[1])}


def teardown(state: sqlite3.Connection) -> None:
    state.close()
