"""Task-level statistical summaries for controlled agent evaluations.

Each input mapping contains one already-aggregated observation per task. Timing
repetitions within a task must be reduced before calling these functions; they
are not independent experimental units.
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass

import numpy as np
from scipy.stats import binomtest  # type: ignore[import-untyped]

MIN_TASKS_FOR_INFERENCE = 5


@dataclass(frozen=True, slots=True)
class BootstrapInterval:
    """Percentile interval over paired task-level differences."""

    lower: float
    upper: float
    confidence_level: float
    resamples: int
    seed: int
    method: str = "paired task-level percentile bootstrap"


@dataclass(frozen=True, slots=True)
class PairedNumericSummary:
    """Descriptive and paired-effect statistics for two experimental arms."""

    task_count: int
    candidate_mean: float
    baseline_mean: float
    candidate_median: float
    baseline_median: float
    candidate_sample_sd: float | None
    baseline_sample_sd: float | None
    mean_effect: float
    median_effect: float
    mean_effect_interval: BootstrapInterval | None
    mean_effect_interval_unavailable_reason: str | None
    median_effect_interval: BootstrapInterval | None
    median_effect_interval_unavailable_reason: str | None
    relative_effect: float | None
    relative_effect_unavailable_reason: str | None
    wins: int
    ties: int
    losses: int
    paired_effect_size: float | None
    paired_effect_size_unavailable_reason: str | None
    sufficient_for_inference: bool
    insufficiency_reason: str | None
    sample_sd_unavailable_reason: str | None
    warnings: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PairedBinarySummary:
    """Paired binary outcome comparison using an exact McNemar test."""

    task_count: int
    candidate_successes: int
    baseline_successes: int
    candidate_only_successes: int
    baseline_only_successes: int
    ties: int
    candidate_rate: float
    baseline_rate: float
    rate_difference: float
    exact_two_sided_p_value: float
    sufficient_for_inference: bool
    insufficiency_reason: str | None
    warnings: tuple[str, ...]


def summarize_paired(
    candidate: Mapping[str, float],
    baseline: Mapping[str, float],
    *,
    confidence_level: float = 0.95,
    resamples: int = 10_000,
    seed: int = 0,
) -> PairedNumericSummary:
    """Summarize matched numeric outcomes with task-level paired bootstrap CIs.

    The mappings must have identical task IDs. Differences are candidate minus
    baseline, so negative values mean the candidate is lower. Relative effect
    is the mean difference divided by the baseline mean and is undefined when
    that mean is zero.
    """

    _validate_bootstrap_options(confidence_level, resamples, seed)
    ids = _matched_ids(candidate, baseline)
    candidate_values = _finite_values(candidate, ids, "candidate")
    baseline_values = _finite_values(baseline, ids, "baseline")
    differences = candidate_values - baseline_values
    count = len(ids)
    warnings: list[str] = []
    sufficient = count >= MIN_TASKS_FOR_INFERENCE
    insufficiency_reason = (
        None
        if sufficient
        else f"requires at least {MIN_TASKS_FOR_INFERENCE} matched tasks; observed {count}"
    )
    if not sufficient:
        warnings.append(
            f"only {count} matched tasks; at least {MIN_TASKS_FOR_INFERENCE} "
            "are required for inferential summaries"
        )

    candidate_sd: float | None
    baseline_sd: float | None
    difference_sd: float | None
    if count >= 2:
        candidate_sd = float(np.std(candidate_values, ddof=1))
        baseline_sd = float(np.std(baseline_values, ddof=1))
        difference_sd = float(np.std(differences, ddof=1))
    else:
        candidate_sd = baseline_sd = difference_sd = None

    effect_size: float | None
    if difference_sd is None or difference_sd == 0.0:
        effect_size = None
        effect_size_reason = (
            "requires at least two matched tasks"
            if difference_sd is None
            else "paired differences have zero variance"
        )
        if difference_sd == 0.0:
            warnings.append(
                "paired effect size is undefined because paired differences have zero variance"
            )
    else:
        effect_size = float(np.mean(differences) / difference_sd)
        effect_size_reason = None

    mean_interval: BootstrapInterval | None = None
    median_interval: BootstrapInterval | None = None
    if sufficient:
        rng = np.random.default_rng(seed)
        # Resample task indices, keeping each candidate/baseline pair together.
        indices = rng.integers(0, count, size=(resamples, count))
        sampled = differences[indices]
        alpha = (1.0 - confidence_level) / 2.0
        mean_bounds = np.quantile(np.mean(sampled, axis=1), [alpha, 1.0 - alpha])
        median_bounds = np.quantile(np.median(sampled, axis=1), [alpha, 1.0 - alpha])
        mean_interval = BootstrapInterval(
            float(mean_bounds[0]),
            float(mean_bounds[1]),
            confidence_level,
            resamples,
            seed,
        )
        median_interval = BootstrapInterval(
            float(median_bounds[0]),
            float(median_bounds[1]),
            confidence_level,
            resamples,
            seed,
        )

    baseline_mean = float(np.mean(baseline_values))
    mean_effect = float(np.mean(differences))
    relative_effect = mean_effect / baseline_mean if baseline_mean != 0.0 else None
    relative_reason = None if relative_effect is not None else "baseline mean is zero"
    if relative_effect is None:
        warnings.append("relative effect is undefined because baseline mean is zero")

    return PairedNumericSummary(
        task_count=count,
        candidate_mean=float(np.mean(candidate_values)),
        baseline_mean=baseline_mean,
        candidate_median=float(np.median(candidate_values)),
        baseline_median=float(np.median(baseline_values)),
        candidate_sample_sd=candidate_sd,
        baseline_sample_sd=baseline_sd,
        mean_effect=mean_effect,
        median_effect=float(np.median(differences)),
        mean_effect_interval=mean_interval,
        mean_effect_interval_unavailable_reason=(
            None if mean_interval is not None else insufficiency_reason
        ),
        median_effect_interval=median_interval,
        median_effect_interval_unavailable_reason=(
            None if median_interval is not None else insufficiency_reason
        ),
        relative_effect=relative_effect,
        relative_effect_unavailable_reason=relative_reason,
        wins=int(np.count_nonzero(differences > 0.0)),
        ties=int(np.count_nonzero(differences == 0.0)),
        losses=int(np.count_nonzero(differences < 0.0)),
        paired_effect_size=effect_size,
        paired_effect_size_unavailable_reason=effect_size_reason,
        sufficient_for_inference=sufficient,
        insufficiency_reason=insufficiency_reason,
        sample_sd_unavailable_reason=(
            None if count >= 2 else "requires at least two matched tasks"
        ),
        warnings=tuple(warnings),
    )


def compare_paired_binary(
    candidate: Mapping[str, bool], baseline: Mapping[str, bool]
) -> PairedBinarySummary:
    """Compare matched task-level binary outcomes with exact McNemar testing."""

    ids = _matched_ids(candidate, baseline)
    candidate_values = _binary_values(candidate, ids, "candidate")
    baseline_values = _binary_values(baseline, ids, "baseline")
    candidate_only = int(np.count_nonzero(candidate_values & ~baseline_values))
    baseline_only = int(np.count_nonzero(~candidate_values & baseline_values))
    count = len(ids)
    candidate_successes = int(np.count_nonzero(candidate_values))
    baseline_successes = int(np.count_nonzero(baseline_values))
    warnings: list[str] = []
    sufficient = count >= MIN_TASKS_FOR_INFERENCE
    insufficiency_reason = (
        None
        if sufficient
        else f"requires at least {MIN_TASKS_FOR_INFERENCE} matched tasks; observed {count}"
    )
    if not sufficient:
        warnings.append(
            f"only {count} matched tasks; at least {MIN_TASKS_FOR_INFERENCE} "
            "are required for inferential summaries"
        )
    discordant = candidate_only + baseline_only
    p_value = (
        float(binomtest(min(candidate_only, baseline_only), discordant, p=0.5).pvalue)
        if discordant
        else 1.0
    )
    if discordant == 0:
        warnings.append(
            "no discordant task outcomes; the exact test has no evidence of a difference"
        )
    return PairedBinarySummary(
        task_count=count,
        candidate_successes=candidate_successes,
        baseline_successes=baseline_successes,
        candidate_only_successes=candidate_only,
        baseline_only_successes=baseline_only,
        ties=count - discordant,
        candidate_rate=candidate_successes / count,
        baseline_rate=baseline_successes / count,
        rate_difference=(candidate_successes - baseline_successes) / count,
        exact_two_sided_p_value=p_value,
        sufficient_for_inference=sufficient,
        insufficiency_reason=insufficiency_reason,
        warnings=tuple(warnings),
    )


def _matched_ids(
    candidate: Mapping[str, object], baseline: Mapping[str, object]
) -> list[str]:
    if not candidate or not baseline:
        raise ValueError("candidate and baseline must contain at least one task")
    if candidate.keys() != baseline.keys():
        raise ValueError(
            "candidate and baseline must contain identical matched task IDs"
        )
    if any(not isinstance(task_id, str) or not task_id for task_id in candidate):
        raise ValueError("task IDs must be non-empty strings")
    return sorted(candidate)


def _finite_values(values: Mapping[str, float], ids: list[str], arm: str) -> np.ndarray:
    result: list[float] = []
    for task_id in ids:
        value = values[task_id]
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
        ):
            raise ValueError(
                f"{arm} value for task {task_id!r} must be a finite number"
            )
        result.append(float(value))
    return np.asarray(result, dtype=np.float64)


def _binary_values(values: Mapping[str, bool], ids: list[str], arm: str) -> np.ndarray:
    result: list[bool] = []
    for task_id in ids:
        value = values[task_id]
        if not isinstance(value, bool):
            raise TypeError(f"{arm} value for task {task_id!r} must be boolean")
        result.append(value)
    return np.asarray(result, dtype=np.bool_)


def _validate_bootstrap_options(
    confidence_level: float, resamples: int, seed: int
) -> None:
    if not math.isfinite(confidence_level) or not 0.0 < confidence_level < 1.0:
        raise ValueError("confidence_level must be finite and between zero and one")
    if isinstance(resamples, bool) or not isinstance(resamples, int) or resamples < 1:
        raise ValueError("resamples must be a positive integer")
    if (
        isinstance(seed, bool)
        or not isinstance(seed, int)
        or not 0 <= seed <= 2**32 - 1
    ):
        raise ValueError("seed must be an integer between zero and 2**32 - 1")
