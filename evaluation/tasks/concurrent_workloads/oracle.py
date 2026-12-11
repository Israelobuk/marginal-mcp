def score(data):
    return [sum(shard) for shard in data["shards"]]
