"""Fit candidate estimators and threshold selection inputs on development data."""

from __future__ import annotations

from typing import Any

from .candidates import Candidate, build_candidates


def fit_candidates(train_rows: list[dict[str, Any]], seed: int) -> list[Candidate]:
    candidates = build_candidates(seed)
    for candidate in candidates:
        candidate.fit(train_rows)
    return candidates
