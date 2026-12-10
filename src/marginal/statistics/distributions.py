"""Distribution summaries with explicit scope and failed-attempt accounting."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass

import numpy as np

from marginal.schemas import Measurement

TAIL_MIN_INDEPENDENT = 1_000


@dataclass(frozen=True, slots=True)
class DistributionSummary:
    metric: str
    unit: str
    measurement_scope: str
    attempt_count: int
    failure_count: int
    sample_count: int
    mean: float | None
    median: float | None
    standard_deviation: float | None
    p95: float | None
    p99: float | None
    quantile_definition: str = "NumPy linear quantile (Hyndman-Fan type 7)"
    warnings: tuple[str, ...] = ()


def summarize(
    measurements: Iterable[Measurement],
    *,
    failed_attempts: int = 0,
    total_attempts: int | None = None,
    independent_groups: Iterable[str] | None = None,
) -> tuple[DistributionSummary, ...]:
    """Summarize success samples, keeping metric and scope groups separate.

    Failed attempts are supplied separately because they have no successful
    Measurement value. ``total_attempts`` may include failures and attempts
    without this metric; when omitted it is successes plus failures.
    """
    if failed_attempts < 0 or (total_attempts is not None and total_attempts < 0):
        raise ValueError("attempt counts must be non-negative")
    rows = tuple(measurements)
    keys = {(m.metric, m.unit, m.measurement_scope) for m in rows}
    if len({(m.metric, m.measurement_scope) for m in rows}) != len(keys):
        raise ValueError("a metric/scope group cannot contain multiple units")
    group_ids = tuple(independent_groups) if independent_groups is not None else ()
    if group_ids and len(group_ids) != len(rows):
        raise ValueError("independent_groups must align with measurements")
    grouped: dict[tuple[str, str, str], list[tuple[int, Measurement]]] = defaultdict(
        list
    )
    for index, measurement in enumerate(rows):
        grouped[
            (measurement.metric, measurement.unit, measurement.measurement_scope)
        ].append((index, measurement))
    results: list[DistributionSummary] = []
    for (metric, unit, scope), indexed_rows in sorted(grouped.items()):
        values = [measurement.value for _, measurement in indexed_rows]
        arr = np.asarray(values, dtype=np.float64)
        n = len(arr)
        independent_n = (
            len({group_ids[index] for index, _ in indexed_rows}) if group_ids else n
        )
        warnings: list[str] = []
        if failed_attempts:
            warnings.append(
                f"{failed_attempts} failed attempt(s) excluded from metric values"
            )
        if total_attempts is not None and total_attempts < n + failed_attempts:
            raise ValueError(
                "total_attempts cannot be less than successes plus failures"
            )
        if independent_n < TAIL_MIN_INDEPENDENT:
            warnings.append(
                f"P95/P99 tails are unreliable with {independent_n} independent observation(s); "
                f"at least {TAIL_MIN_INDEPENDENT} is an initial floor, not a guarantee"
            )
        results.append(
            DistributionSummary(
                metric=metric,
                unit=unit,
                measurement_scope=scope,
                attempt_count=total_attempts
                if total_attempts is not None
                else n + failed_attempts,
                failure_count=failed_attempts,
                sample_count=n,
                mean=float(np.mean(arr)),
                median=float(np.median(arr)),
                standard_deviation=float(np.std(arr, ddof=1)) if n > 1 else 0.0,
                p95=float(np.quantile(arr, 0.95, method="linear")),
                p99=float(np.quantile(arr, 0.99, method="linear")),
                warnings=tuple(warnings),
            )
        )
    return tuple(results)
