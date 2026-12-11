from collections import defaultdict


def score(data):
    selected = (
        row
        for row in data["records"]
        if row["kind"] == data["kind"] and row["active"] is True
    )
    grouped = defaultdict(int)
    for row in selected:
        grouped[row["group"]] += row["value"]
    keys = sorted(grouped.keys())
    return [[key, grouped[key]] for key in keys]
