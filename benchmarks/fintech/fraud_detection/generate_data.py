"""Generate deterministic synthetic, chronologically ordered transactions.

Labels are sampled from a documented toy risk model. The dataset is for
methodology demonstrations only and does not represent real fraud behavior.
"""

from __future__ import annotations

import argparse
import json
import math
import random
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

DEFAULT_SEED = 1847
DEFAULT_COUNT = 30_000
START = datetime(2024, 1, 1, tzinfo=UTC)


def generate(
    seed: int = DEFAULT_SEED, count: int = DEFAULT_COUNT
) -> list[dict[str, Any]]:
    if count < 100:
        raise ValueError("count must be at least 100 to support chronological splits")
    rng = random.Random(seed)
    customers = 1_500
    merchants = 180
    merchant_risk = [rng.random() < 0.12 for _ in range(merchants)]
    customer_counts = [0] * customers
    merchant_counts = [0] * merchants
    rows: list[dict[str, Any]] = []

    # Transactions arrive every 45 seconds. Labels depend only on current
    # transaction attributes and the prior-only entity history features.
    for index in range(count):
        timestamp = START + timedelta(seconds=index * 45)
        customer = rng.randrange(customers)
        merchant = rng.randrange(merchants)
        amount = min(2_500.0, round(rng.lognormvariate(3.4, 0.9), 2))
        channel = rng.choice(("card_present", "online", "mobile"))
        country = rng.choice(("domestic", "domestic", "domestic", "cross_border"))
        hour = timestamp.hour
        # Prior counters are observed before this transaction is recorded;
        # they cannot include the current label or any future transactions.
        prior_customer_count = customer_counts[customer]
        prior_merchant_count = merchant_counts[merchant]
        night = int(hour < 6 or hour >= 22)
        cross_border = int(country == "cross_border")
        risky_merchant = int(merchant_risk[merchant])
        logit = (
            -5.05
            + 0.0010 * amount
            + 0.9 * night
            + 0.85 * cross_border
            + 1.25 * risky_merchant
            + 0.65 * int(prior_customer_count == 0)
            + 0.35 * int(channel == "online")
            + 0.35 * math.sin(index / 8_000)
        )
        probability = 1.0 / (1.0 + math.exp(-logit))
        label = int(rng.random() < probability)
        rows.append(
            {
                "transaction_id": f"txn-{index:08d}",
                "timestamp": timestamp.isoformat().replace("+00:00", "Z"),
                "customer_id": f"customer-{customer:04d}",
                "merchant_id": f"merchant-{merchant:03d}",
                "amount": amount,
                "channel": channel,
                "country": country,
                "prior_customer_count": prior_customer_count,
                "prior_merchant_count": prior_merchant_count,
                "label": label,
            }
        )
        customer_counts[customer] += 1
        merchant_counts[merchant] += 1
    return rows


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--count", type=int, default=DEFAULT_COUNT)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    rows = generate(args.seed, args.count)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="\n") as stream:
        for row in rows:
            stream.write(json.dumps(row, sort_keys=True, separators=(",", ":")))
            stream.write("\n")
    positives = sum(row["label"] for row in rows)
    print(
        json.dumps(
            {
                "path": str(args.output),
                "seed": args.seed,
                "rows": len(rows),
                "positive_count": positives,
                "positive_rate": positives / len(rows),
                "first_timestamp": rows[0]["timestamp"],
                "last_timestamp": rows[-1]["timestamp"],
            },
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
