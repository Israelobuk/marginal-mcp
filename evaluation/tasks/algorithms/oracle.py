def score(data):
    values, ranges = data["values"], data["ranges"]
    ordered = sorted(values)

    def lower(x):
        lo, hi = 0, len(ordered)
        while lo < hi:
            mid = (lo + hi) // 2
            if ordered[mid] < x:
                lo = mid + 1
            else:
                hi = mid
        return lo

    def upper(x):
        lo, hi = 0, len(ordered)
        while lo < hi:
            mid = (lo + hi) // 2
            if ordered[mid] <= x:
                lo = mid + 1
            else:
                hi = mid
        return lo

    return [upper(high) - lower(low) for low, high in ranges]
