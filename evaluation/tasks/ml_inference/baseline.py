def solve(data):
    weights, bias = data["weights"], data["bias"]
    return [
        int(sum(w * x for w, x in zip(weights, row)) + bias >= 0.0)
        for row in data["rows"]
    ]
