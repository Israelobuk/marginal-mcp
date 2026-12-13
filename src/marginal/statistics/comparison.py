"""Paired candidate-minus-baseline comparisons."""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np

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


@dataclass(frozen=True, slots=True)
class RelativeComparisonResult:
    """Paired percent change with a ratio bootstrap over independent blocks."""

    metric: str
    unit: str
    improvement_pct: float
    interval: ConfidenceInterval | None
    paired_count: int
    independent_blocks: int
    warnings: tuple[str, ...] = ()


def compare_relative_paired(
    candidate: Mapping[str, float],
    baseline: Mapping[str, float],
    *,
    metric: str,
    unit: str,
    beneficial_direction: str = "lower",
    confidence_level: float = 0.95,
    resamples: int = 10_000,
    seed: int = 0,
    block_by_pair: Mapping[str, str | int] | None = None,
) -> RelativeComparisonResult:
    """Estimate baseline-relative improvement and bootstrap the ratio itself.

    For a lower-is-better metric, improvement is ``100 * (1 - candidate /
    baseline)``. Each bootstrap resample uses the *same* paired observations
    for numerator and denominator, and samples independent blocks jointly.
    Positive observations and baseline therefore keep latency reduction at or
    below 100%; this is an algebraic property, not an interval clamp.
    """
    if beneficial_direction not in {"lower", "higher"}:
        raise ValueError("beneficial_direction must be 'lower' or 'higher'")
    if not 0 < confidence_level < 1 or not math.isfinite(confidence_level):
        raise ValueError("confidence_level must be between zero and one")
    if resamples < 1:
        raise ValueError("resamples must be positive")
    ids = sorted(candidate.keys() & baseline.keys())
    if not ids:
        raise ValueError("at least one matching pair ID is required")
    candidate_values = np.asarray([candidate[key] for key in ids], dtype=np.float64)
    baseline_values = np.asarray([baseline[key] for key in ids], dtype=np.float64)
    if (
        not np.isfinite(candidate_values).all()
        or not np.isfinite(baseline_values).all()
    ):
        raise ValueError("paired values must be finite")
    if np.any(candidate_values < 0) or np.any(baseline_values <= 0):
        raise ValueError("candidate values must be non-negative and baseline positive")
    oriented = 1.0 if beneficial_direction == "lower" else -1.0

    def improvement(indices: np.ndarray) -> float:
        candidate_mean = float(np.mean(candidate_values[indices]))
        baseline_mean = float(np.mean(baseline_values[indices]))
        ratio_change = 1.0 - candidate_mean / baseline_mean
        return oriented * 100.0 * ratio_change

    estimate = improvement(np.arange(len(ids)))
    interval = None
    warnings: list[str] = []
    if block_by_pair is not None and any(key not in block_by_pair for key in ids):
        raise ValueError("block_by_pair must define every matched pair")
    labels = (
        [block_by_pair[key] for key in ids] if block_by_pair is not None else list(ids)
    )
    unique_labels = list(dict.fromkeys(labels))
    blocks = [
        np.flatnonzero(np.asarray(labels, dtype=object) == label)
        for label in unique_labels
    ]
    if len(blocks) < 2:
        warnings.append("fewer than two independent blocks; interval is unreliable")
    else:
        rng = np.random.default_rng(seed)
        bootstrap_estimates = np.empty(resamples, dtype=np.float64)
        for index in range(resamples):
            selected_blocks = rng.integers(0, len(blocks), size=len(blocks))
            selected_pairs = np.concatenate([blocks[item] for item in selected_blocks])
            bootstrap_estimates[index] = improvement(selected_pairs)
        alpha = (1.0 - confidence_level) / 2.0
        lower, upper = np.quantile(
            bootstrap_estimates, [alpha, 1.0 - alpha], method="linear"
        )
        interval = ConfidenceInterval(
            estimate=estimate,
            lower=float(lower),
            upper=float(upper),
            confidence_level=confidence_level,
            method="seeded paired ratio block bootstrap",
            resamples=resamples,
            warnings=tuple(warnings),
        )
    return RelativeComparisonResult(
        metric=metric,
        unit=unit,
        improvement_pct=estimate,
        interval=interval,
        paired_count=len(ids),
        independent_blocks=len(blocks),
        warnings=tuple(warnings),
    )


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
