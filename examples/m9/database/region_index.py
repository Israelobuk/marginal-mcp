"""Indexed SQLite query candidate for the M9 local database workload."""

from __future__ import annotations

import sqlite3

ROW_COUNT = 8000
REGIONS = ("north", "south", "east", "west")


def setup(config: dict[str, object]) -> sqlite3.Connection:
    if config:
        raise ValueError("this candidate accepts no configuration")
    connection = sqlite3.connect(":memory:")
    connection.execute(
        "CREATE TABLE events (event_id INTEGER, region TEXT, amount INTEGER)"
    )
    connection.executemany(
        "INSERT INTO events VALUES (?, ?, ?)",
        (
            (event_id, REGIONS[event_id % len(REGIONS)], (event_id * 17) % 1000)
            for event_id in range(ROW_COUNT)
        ),
    )
    connection.execute("CREATE INDEX events_region_idx ON events(region)")
    return connection


def execute(state: sqlite3.Connection, region: str) -> list[int]:
    row = state.execute(
        "SELECT count(*), coalesce(sum(amount), 0) FROM events WHERE region = ?",
        (region,),
    ).fetchone()
    assert row is not None
    return [int(row[0]), int(row[1])]


def teardown(state: sqlite3.Connection) -> None:
    state.close()
