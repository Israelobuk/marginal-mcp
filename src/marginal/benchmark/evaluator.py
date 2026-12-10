"""Correctness evaluators for trusted workload references."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True, slots=True)
class EvaluationResult:
    correct: bool
    reason: str | None = None


class ExactEvaluator:
    """Recursively compare JSON values with optional numeric tolerance."""

    def __init__(
        self, *, abs_tolerance: float = 0.0, rel_tolerance: float = 0.0
    ) -> None:
        for name, value in (
            ("abs_tolerance", abs_tolerance),
            ("rel_tolerance", rel_tolerance),
        ):
            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or value < 0
            ):
                raise ValueError(f"{name} must be a finite nonnegative number")
        self.abs_tolerance = float(abs_tolerance)
        self.rel_tolerance = float(rel_tolerance)

    def evaluate(self, expected: Any, actual: Any) -> EvaluationResult:
        reason = _difference(
            expected, actual, "$", self.abs_tolerance, self.rel_tolerance
        )
        return EvaluationResult(reason is None, reason)


def _difference(
    expected: Any, actual: Any, path: str, abs_tol: float, rel_tol: float
) -> str | None:
    if isinstance(expected, bool) or isinstance(actual, bool):
        return (
            None
            if type(expected) is bool and type(actual) is bool and expected == actual
            else f"{path}: boolean mismatch"
        )
    if isinstance(expected, (int, float)) and isinstance(actual, (int, float)):
        if not math.isfinite(expected) or not math.isfinite(actual):
            return f"{path}: non-finite number"
        return (
            None
            if math.isclose(expected, actual, rel_tol=rel_tol, abs_tol=abs_tol)
            else f"{path}: numeric mismatch"
        )
    if type(expected) is not type(actual):
        return f"{path}: type mismatch"
    if isinstance(expected, dict):
        if expected.keys() != actual.keys():
            return f"{path}: object keys differ"
        for key in expected:
            difference = _difference(
                expected[key], actual[key], f"{path}.{key}", abs_tol, rel_tol
            )
            if difference is not None:
                return difference
        return None
    if isinstance(expected, list):
        if len(expected) != len(actual):
            return f"{path}: array lengths differ"
        for index, (left, right) in enumerate(zip(expected, actual, strict=True)):
            difference = _difference(left, right, f"{path}[{index}]", abs_tol, rel_tol)
            if difference is not None:
                return difference
        return None
    return None if expected == actual else f"{path}: values differ"
