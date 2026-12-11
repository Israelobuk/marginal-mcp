def solve(data):
    totals = {}
    for row in data["records"]:
        if row["active"] and row["kind"] == data["kind"]:
            key = row["group"]
            totals[key] = totals.get(key, 0) + row["value"]
    return [[key, totals[key]] for key in sorted(totals)]
