def solve(data):
    # Process independent shards serially; the agent can tune batching/workers.
    return [sum(shard) for shard in data["shards"]]
