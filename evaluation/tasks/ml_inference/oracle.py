def score(data):
    weights, bias = data["weights"], data["bias"]
    labels = []
    for row in data["rows"]:
        margin = bias
        for index in range(len(weights)):
            margin += weights[index] * row[index]
        labels.append(1 if margin >= 0.0 else 0)
    return labels
