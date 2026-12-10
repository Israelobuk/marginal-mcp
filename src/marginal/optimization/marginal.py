"""Incremental quality/resource deltas with explicit units."""

from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class MarginalDelta:
    quality_delta: float
    quality_unit: str
    resource_delta: float
    resource_unit: str
    quality_per_resource: float | None
    ratio_unit: str | None


def marginal_delta(
    *,
    baseline_quality: float,
    candidate_quality: float,
    quality_unit: str,
    baseline_resource: float,
    candidate_resource: float,
    resource_unit: str,
) -> MarginalDelta:
    """Compute candidate-minus-baseline change and quality per resource change.

    A zero resource delta has an undefined ratio represented by ``None``.
    Quality/resource orientation is preserved: positive resource delta means the
    candidate consumes more resource.
    """
    if not quality_unit.strip() or not resource_unit.strip():
        raise ValueError("units must not be empty")
    if not all(
        math.isfinite(value)
        for value in (
            baseline_quality,
            candidate_quality,
            baseline_resource,
            candidate_resource,
        )
    ):
        raise ValueError("measurements must be finite")
    dq = candidate_quality - baseline_quality
    dr = candidate_resource - baseline_resource
    return MarginalDelta(
        quality_delta=dq,
        quality_unit=quality_unit,
        resource_delta=dr,
        resource_unit=resource_unit,
        quality_per_resource=None if dr == 0 else dq / dr,
        ratio_unit=None if dr == 0 else f"{quality_unit}/{resource_unit}",
    )
