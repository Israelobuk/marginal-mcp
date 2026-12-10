"""Create chronological train/optimization/test partitions without shuffling."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def split(rows: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    if len(rows) < 100:
        raise ValueError("at least 100 records are required")
    timestamps = [row["timestamp"] for row in rows]
    if timestamps != sorted(timestamps):
        raise ValueError("input must be sorted chronologically")
    if len({row["transaction_id"] for row in rows}) != len(rows):
        raise ValueError("transaction IDs must be unique")
    train_end = int(len(rows) * 0.60)
    validation_end = int(len(rows) * 0.80)
    partitions = {
        "train": rows[:train_end],
        "optimization": rows[train_end:validation_end],
        "test": rows[validation_end:],
    }
    if any(not partition for partition in partitions.values()):
        raise ValueError("all chronological partitions must be non-empty")
    return partitions


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    rows = [
        json.loads(line) for line in args.input.read_text(encoding="utf-8").splitlines()
    ]
    partitions = split(rows)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    summary: dict[str, Any] = {}
    for name, partition in partitions.items():
        output = args.output_dir / f"{name}.jsonl"
        with output.open("w", encoding="utf-8", newline="\n") as stream:
            for row in partition:
                stream.write(json.dumps(row, sort_keys=True, separators=(",", ":")))
                stream.write("\n")
        summary[name] = {
            "path": str(output),
            "rows": len(partition),
            "first_timestamp": partition[0]["timestamp"],
            "last_timestamp": partition[-1]["timestamp"],
            "positive_count": sum(row["label"] for row in partition),
        }
    print(json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
