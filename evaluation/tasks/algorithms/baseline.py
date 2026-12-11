def solve(data):
    values = data["values"]
    return [
        sum(1 for value in values if low <= value <= high)
        for low, high in data["ranges"]
    ]
