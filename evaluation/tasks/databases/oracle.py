from collections import defaultdict


def score(data):
    totals = defaultdict(int)
    for region, amount in data["rows"]:
        totals[region] += amount
    return [[region, totals[region]] for region in data["regions"]]
