"""Leakage-aware, prediction-time feature construction."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

FULL_FEATURES = (
    "log_amount",
    "night",
    "weekend",
    "cross_border",
    "online",
    "mobile",
    "prior_customer_count",
    "prior_merchant_count",
)
REDUCED_FEATURES = ("log_amount", "night", "cross_border", "online")


def extract(row: dict[str, Any]) -> dict[str, float]:
    timestamp = datetime.fromisoformat(row["timestamp"])
    amount = float(row["amount"])
    prior_customer_count = int(row["prior_customer_count"])
    prior_merchant_count = int(row["prior_merchant_count"])
    if amount < 0 or prior_customer_count < 0 or prior_merchant_count < 0:
        raise ValueError("transaction amount and prior counts must be nonnegative")
    return {
        "log_amount": math.log1p(amount),
        "night": float(timestamp.hour < 6 or timestamp.hour >= 22),
        "weekend": float(timestamp.weekday() >= 5),
        "cross_border": float(row["country"] == "cross_border"),
        "online": float(row["channel"] == "online"),
        "mobile": float(row["channel"] == "mobile"),
        "prior_customer_count": float(prior_customer_count),
        "prior_merchant_count": float(prior_merchant_count),
    }
