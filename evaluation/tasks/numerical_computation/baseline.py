def solve(data):
    return sum(left * right for left, right in zip(data["left"], data["right"]))
