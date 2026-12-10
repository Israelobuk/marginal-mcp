"""Paired candidate-minus-baseline comparisons."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

from marginal.statistics.confidence import ConfidenceInterval, bootstrap_interval


@dataclass(frozen=True, slots=True)
class ComparisonResult:
    metric: str
    unit: str
    effect: float
    effect_direction: str
    interval: ConfidenceInterval | None
    practical_threshold: float
    practically_significant: bool
    paired_count: int
    warnings: tuple[str, ...] = ()


def compare_paired(
    candidate: Mapping[str, float],
    baseline: Mapping[str, float],
    *,
    metric: str,
    unit: str,
    practical_threshold: float = 0.0,
    beneficial_direction: str = "lower",
    confidence_level: float = 0.95,
    resamples: int = 10_000,
    seed: int = 0,
    block_by_pair: Mapping[str, str | int] | None = None,
) -> ComparisonResult:
    if practical_threshold < 0 or not math.isfinite(practical_threshold):
        raise ValueError("practical_threshold must be finite and non-negative")
    if beneficial_direction not in {"lower", "higher"}:
        raise ValueError("beneficial_direction must be 'lower' or 'higher'")
    if not 0 < confidence_level < 1 or not math.isfinite(confidence_level):
        raise ValueError("confidence_level must be between zero and one")
    if resamples < 1:
        raise ValueError("resamples must be positive")
    ids = sorted(candidate.keys() & baseline.keys())
    if not ids:
        raise ValueError("at least one matching pair ID is required")
    diffs = [candidate[i] - baseline[i] for i in ids]
    if any(not math.isfinite(x) for x in diffs):
        raise ValueError("paired values must be finite")
    direction = (
        "lower"
        if sum(diffs) < 0
        else "higher"
        if sum(diffs) > 0
        else "no average change"
    )
    interval = None
    warnings: list[str] = []
    if len(ids) >= 2:
        if block_by_pair is not None and any(i not in block_by_pair for i in ids):
            raise ValueError("block_by_pair must define every matched pair")
        blocks = [block_by_pair[i] for i in ids] if block_by_pair is not None else None
        interval = bootstrap_interval(
            diffs,
            confidence_level=confidence_level,
            resamples=resamples,
            seed=seed,
            block_ids=blocks,
        )
    else:
        warnings.append("one matched pair; insufficient evidence for an interval")
    oriented = -1 if beneficial_direction == "lower" else 1
    effect = sum(diffs) / len(diffs)
    practical = oriented * effect >= practical_threshold and oriented * effect > 0
    return ComparisonResult(
        metric,
        unit,
        effect,
        direction,
        interval,
        practical_threshold,
        practical,
        len(ids),
        tuple(warnings),
    )
