"""Correctness evaluators for trusted workload references."""

from __future__ import annotations

import hashlib
import inspect
import marshal
import math
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol


@dataclass(frozen=True, slots=True)
class EvaluationResult:
    correct: bool
    reason: str | None = None
    metrics: Mapping[str, float] | None = None
    metric_units: Mapping[str, str] | None = None


class Evaluator(Protocol):
    """Trusted evaluator interface. Request data selects an implementation by ID."""

    def evaluate(self, expected: Any, actual: Any) -> EvaluationResult: ...

    def evaluate_many(
        self, expected: Sequence[Any], actual: Sequence[Any]
    ) -> EvaluationResult: ...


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
                or not _finite_number(value)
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

    def evaluate_many(
        self, expected: Sequence[Any], actual: Sequence[Any]
    ) -> EvaluationResult:
        if not _paired(expected, actual):
            return EvaluationResult(
                False, "expected and actual must be non-empty aligned sequences"
            )
        for index, (left, right) in enumerate(zip(expected, actual, strict=True)):
            result = self.evaluate(left, right)
            if not result.correct:
                return EvaluationResult(False, f"case[{index}]: {result.reason}")
        return EvaluationResult(True)


MetricFunction = Callable[[Sequence[Any], Sequence[Any], Mapping[str, Any]], float]


class MetricRegistry:
    """Host-owned metric implementations addressable by stable metric ID.

    The registry deliberately accepts callables only from host code. Evaluator
    manifests can name a registered metric and pass JSON options, but cannot
    supply executable code. Registration requires an explicit host approval bit.
    """

    def __init__(self) -> None:
        self._metrics: dict[str, tuple[MetricFunction, str, str]] = {}

    def register(
        self,
        name: str,
        implementation: MetricFunction,
        *,
        unit: str,
        host_approved: bool,
        implementation_sha256: str | None = None,
    ) -> None:
        if not host_approved:
            raise ValueError("metric implementation must be host-approved")
        if not isinstance(name, str) or not name or not name.isidentifier():
            raise ValueError("metric name must be a non-empty identifier")
        if not callable(implementation):
            raise TypeError("metric implementation must be callable")
        if not isinstance(unit, str) or not unit:
            raise ValueError("metric unit must be a non-empty string")
        actual_sha256 = metric_implementation_sha256(implementation)
        if implementation_sha256 is not None and implementation_sha256 != actual_sha256:
            raise ValueError("metric implementation SHA-256 does not match host code")
        if name in self._metrics:
            raise ValueError(f"metric {name!r} is already registered")
        self._metrics[name] = (implementation, unit, actual_sha256)

    def unit(self, name: str) -> str:
        try:
            return self._metrics[name][1]
        except KeyError as exc:
            raise ValueError(f"metric {name!r} is not registered") from exc

    def implementation_sha256(self, name: str) -> str:
        """Return the source fingerprint of host code registered under ``name``."""
        try:
            implementation, _, registered_sha256 = self._metrics[name]
        except KeyError as exc:
            raise ValueError(f"metric {name!r} is not registered") from exc
        current_sha256 = metric_implementation_sha256(implementation)
        if current_sha256 != registered_sha256:
            raise ValueError(
                f"metric {name!r} implementation changed after registration"
            )
        return current_sha256

    def calculate(
        self,
        name: str,
        expected: Sequence[Any],
        actual: Sequence[Any],
        options: Mapping[str, Any] | None = None,
    ) -> float:
        try:
            implementation = self._metrics[name][0]
        except KeyError as exc:
            raise ValueError(f"metric {name!r} is not registered") from exc
        self.implementation_sha256(name)
        value = implementation(expected, actual, options or {})
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise TypeError(f"metric {name!r} returned a non-numeric value")
        if not _finite_number(value):
            raise ValueError(f"metric {name!r} returned a non-finite value")
        return float(value)


def metric_implementation_sha256(implementation: MetricFunction) -> str:
    """Fingerprint a metric callable and its defining source module.

    Requiring inspectable source intentionally rejects opaque/native callables:
    an approved manifest must pin code that the host can independently identify.
    Including the module bytes also catches changes to helpers and constants in
    the same source file. Imported dependency modules are not included.
    """
    try:
        source = inspect.getsource(implementation)
        code = implementation.__code__
        source_path = inspect.getsourcefile(implementation)
    except (OSError, TypeError) as exc:
        raise ValueError(
            "metric implementation must have inspectable host source"
        ) from exc
    except AttributeError as exc:
        raise ValueError("metric implementation must be a Python function") from exc
    if source_path is None:
        raise ValueError("metric implementation must have a readable source module")
    try:
        module_source = Path(source_path).read_bytes()
    except OSError as exc:
        raise ValueError(
            "metric implementation source module must be readable"
        ) from exc
    material = b"\0".join((module_source, source.encode("utf-8"), marshal.dumps(code)))
    return hashlib.sha256(material).hexdigest()


def _accuracy(
    expected: Sequence[Any], actual: Sequence[Any], _: Mapping[str, Any]
) -> float:
    matches = sum(left == right for left, right in zip(expected, actual, strict=True))
    return float(matches) / len(expected)


def _positive_counts(
    expected: Sequence[Any], actual: Sequence[Any], options: Mapping[str, Any]
) -> tuple[int, int, int]:
    positive = options.get("positive_label", 1)
    tp = sum(
        gold == positive and guess == positive
        for gold, guess in zip(expected, actual, strict=True)
    )
    fp = sum(
        gold != positive and guess == positive
        for gold, guess in zip(expected, actual, strict=True)
    )
    fn = sum(
        gold == positive and guess != positive
        for gold, guess in zip(expected, actual, strict=True)
    )
    return tp, fp, fn


def _precision(
    expected: Sequence[Any], actual: Sequence[Any], options: Mapping[str, Any]
) -> float:
    tp, fp, _ = _positive_counts(expected, actual, options)
    return tp / (tp + fp) if tp + fp else 0.0


def _recall(
    expected: Sequence[Any], actual: Sequence[Any], options: Mapping[str, Any]
) -> float:
    tp, _, fn = _positive_counts(expected, actual, options)
    return tp / (tp + fn) if tp + fn else 0.0


def _f1(
    expected: Sequence[Any], actual: Sequence[Any], options: Mapping[str, Any]
) -> float:
    precision = _precision(expected, actual, options)
    recall = _recall(expected, actual, options)
    return 2 * precision * recall / (precision + recall) if precision + recall else 0.0


def _roc_auc(
    expected: Sequence[Any], actual: Sequence[Any], options: Mapping[str, Any]
) -> float:
    positive = options.get("positive_label", 1)
    labels = [label == positive for label in expected]
    if any(not _finite_number(score) for score in actual):
        raise ValueError("roc_auc requires finite numeric scores")
    positives = sum(labels)
    negatives = len(labels) - positives
    if not positives or not negatives:
        raise ValueError("roc_auc requires both positive and negative labels")
    # Mann-Whitney rank statistic with average ranks for ties.
    ordered = sorted(enumerate(actual), key=lambda pair: float(pair[1]))
    positive_rank_sum = 0.0
    index = 0
    while index < len(ordered):
        end = index + 1
        while end < len(ordered) and ordered[end][1] == ordered[index][1]:
            end += 1
        average_rank = (index + 1 + end) / 2
        positive_rank_sum += (
            sum(labels[ordered[pos][0]] for pos in range(index, end)) * average_rank
        )
        index = end
    return float(
        (positive_rank_sum - positives * (positives + 1) / 2) / (positives * negatives)
    )


def _regression_pairs(
    expected: Sequence[Any], actual: Sequence[Any]
) -> tuple[list[float], list[float]]:
    if any(not _finite_number(value) for value in (*expected, *actual)):
        raise ValueError("regression values must be finite numbers")
    return [float(value) for value in expected], [float(value) for value in actual]


def _mae(expected: Sequence[Any], actual: Sequence[Any], _: Mapping[str, Any]) -> float:
    left, right = _regression_pairs(expected, actual)
    return sum(abs(a - b) for a, b in zip(left, right, strict=True)) / len(left)


def _mse(expected: Sequence[Any], actual: Sequence[Any], _: Mapping[str, Any]) -> float:
    left, right = _regression_pairs(expected, actual)
    return sum((a - b) ** 2 for a, b in zip(left, right, strict=True)) / len(left)


def _rmse(
    expected: Sequence[Any], actual: Sequence[Any], options: Mapping[str, Any]
) -> float:
    return math.sqrt(_mse(expected, actual, options))


def _r2(expected: Sequence[Any], actual: Sequence[Any], _: Mapping[str, Any]) -> float:
    left, right = _regression_pairs(expected, actual)
    mean = sum(left) / len(left)
    total = sum((a - mean) ** 2 for a in left)
    if total == 0:
        raise ValueError("r2 is undefined when expected values are constant")
    residual = sum((a - b) ** 2 for a, b in zip(left, right, strict=True))
    return 1.0 - residual / total


DEFAULT_METRIC_REGISTRY = MetricRegistry()
for _name, _implementation in {
    "accuracy": _accuracy,
    "precision": _precision,
    "recall": _recall,
    "f1": _f1,
    "roc_auc": _roc_auc,
    "mae": _mae,
    "mse": _mse,
    "rmse": _rmse,
    "r2": _r2,
}.items():
    _unit = (
        "ratio"
        if _name in {"accuracy", "precision", "recall", "f1", "roc_auc", "r2"}
        else "target_squared"
        if _name == "mse"
        else "target"
    )
    DEFAULT_METRIC_REGISTRY.register(
        _name, _implementation, unit=_unit, host_approved=True
    )


class QualityEvaluator:
    """Compute registered batch metrics over aligned reference/prediction values."""

    def __init__(
        self,
        metric_names: Sequence[str],
        *,
        options: Mapping[str, Any] | None = None,
        registry: MetricRegistry = DEFAULT_METRIC_REGISTRY,
    ) -> None:
        if not metric_names or len(set(metric_names)) != len(metric_names):
            raise ValueError("metric names must be non-empty and unique")
        self.metric_names = tuple(metric_names)
        self.options = dict(options or {})
        self.registry = registry
        # Fail during approved workload setup instead of halfway through a run.
        for name in self.metric_names:
            if name not in registry._metrics:
                raise ValueError(f"metric {name!r} is not registered")

    def evaluate(self, expected: Any, actual: Any) -> EvaluationResult:
        return self.evaluate_many((expected,), (actual,))

    def evaluate_many(
        self, expected: Sequence[Any], actual: Sequence[Any]
    ) -> EvaluationResult:
        if not _paired(expected, actual):
            return EvaluationResult(
                False, "expected and actual must be non-empty aligned sequences"
            )
        try:
            values = {
                name: self.registry.calculate(name, expected, actual, self.options)
                for name in self.metric_names
            }
        except Exception as exc:  # noqa: BLE001 - host metric errors fail correctness closed
            return EvaluationResult(False, f"invalid quality output: {exc}")
        units = {name: self.registry.unit(name) for name in self.metric_names}
        return EvaluationResult(True, metrics=values, metric_units=units)


class ClassificationEvaluator(QualityEvaluator):
    """Common classification metrics; actual values are predicted labels/scores."""

    DEFAULT_METRICS = ("accuracy", "precision", "recall", "f1")

    def __init__(
        self,
        *,
        metrics: Sequence[str] = DEFAULT_METRICS,
        positive_label: Any = 1,
        registry: MetricRegistry = DEFAULT_METRIC_REGISTRY,
    ) -> None:
        if isinstance(positive_label, (dict, list)):
            raise TypeError("positive_label must be a scalar JSON value")
        super().__init__(
            metrics, options={"positive_label": positive_label}, registry=registry
        )

    def evaluate_many(
        self, expected: Sequence[Any], actual: Sequence[Any]
    ) -> EvaluationResult:
        if not _paired(expected, actual):
            return EvaluationResult(
                False, "expected and actual must be non-empty aligned sequences"
            )
        if any(
            isinstance(value, (dict, list)) or value is None
            for value in (*expected, *actual)
        ):
            return EvaluationResult(
                False, "classification values must be scalar JSON labels or scores"
            )
        return super().evaluate_many(expected, actual)


class BatchClassificationEvaluator(QualityEvaluator):
    """Score flat label arrays returned by batched inference calls.

    Each workload case carries one expected and actual label sequence. The
    evaluator flattens aligned per-case arrays before applying the registered
    scalar classification metrics, so larger batches contribute each example
    to quality rather than counting one whole batch as a single prediction.
    """

    DEFAULT_METRICS = ClassificationEvaluator.DEFAULT_METRICS

    def __init__(
        self,
        *,
        metrics: Sequence[str] = DEFAULT_METRICS,
        positive_label: Any = 1,
        registry: MetricRegistry = DEFAULT_METRIC_REGISTRY,
    ) -> None:
        if isinstance(positive_label, (dict, list)):
            raise TypeError("positive_label must be a scalar JSON value")
        super().__init__(
            metrics, options={"positive_label": positive_label}, registry=registry
        )

    def evaluate(self, expected: Any, actual: Any) -> EvaluationResult:
        return self.evaluate_many((expected,), (actual,))

    def evaluate_many(
        self, expected: Sequence[Any], actual: Sequence[Any]
    ) -> EvaluationResult:
        if not _paired(expected, actual):
            return EvaluationResult(
                False, "expected and actual must be non-empty aligned sequences"
            )
        expected_labels: list[Any] = []
        actual_labels: list[Any] = []
        for expected_batch, actual_batch in zip(expected, actual, strict=True):
            if (
                not isinstance(expected_batch, Sequence)
                or isinstance(expected_batch, (str, bytes))
                or not isinstance(actual_batch, Sequence)
                or isinstance(actual_batch, (str, bytes))
                or not expected_batch
                or len(expected_batch) != len(actual_batch)
            ):
                return EvaluationResult(
                    False,
                    "each expected and actual batch must be non-empty and aligned",
                )
            if any(
                isinstance(value, (dict, list)) or value is None
                for value in (*expected_batch, *actual_batch)
            ):
                return EvaluationResult(
                    False, "classification batch labels must be scalar JSON values"
                )
            expected_labels.extend(expected_batch)
            actual_labels.extend(actual_batch)
        return super().evaluate_many(expected_labels, actual_labels)


class RegressionEvaluator(QualityEvaluator):
    """Common scalar regression metrics over finite numeric predictions."""

    DEFAULT_METRICS = ("mae", "rmse", "r2")

    def __init__(
        self,
        *,
        metrics: Sequence[str] = DEFAULT_METRICS,
        registry: MetricRegistry = DEFAULT_METRIC_REGISTRY,
    ) -> None:
        super().__init__(metrics, registry=registry)


def create_evaluator(
    specification: Mapping[str, Any],
    *,
    registry: MetricRegistry = DEFAULT_METRIC_REGISTRY,
) -> Evaluator:
    """Create a trusted implementation from an approved JSON evaluator spec.

    The spec contains only type, registered metric IDs and scalar options. It
    never loads an import path, source string, or callable from request data.
    """
    if not isinstance(specification, Mapping):
        raise TypeError("evaluator specification must be an object")
    kind = specification.get("type")
    metrics = specification.get("metrics")
    if metrics is not None and (
        not isinstance(metrics, list)
        or any(not isinstance(item, str) for item in metrics)
    ):
        raise ValueError("evaluator metrics must be a list of registered names")
    if kind == "exact":
        allowed = {"type", "abs_tolerance", "rel_tolerance"}
        if set(specification) - allowed:
            raise ValueError("exact evaluator has unknown settings")
        return ExactEvaluator(
            abs_tolerance=specification.get("abs_tolerance", 0),
            rel_tolerance=specification.get("rel_tolerance", 0),
        )
    if kind == "classification":
        allowed = {"type", "metrics", "positive_label"}
        if set(specification) - allowed:
            raise ValueError("classification evaluator has unknown settings")
        return ClassificationEvaluator(
            metrics=metrics or ClassificationEvaluator.DEFAULT_METRICS,
            positive_label=specification.get("positive_label", 1),
            registry=registry,
        )
    if kind == "classification_batch":
        allowed = {"type", "metrics", "positive_label"}
        if set(specification) - allowed:
            raise ValueError("classification batch evaluator has unknown settings")
        return BatchClassificationEvaluator(
            metrics=metrics or BatchClassificationEvaluator.DEFAULT_METRICS,
            positive_label=specification.get("positive_label", 1),
            registry=registry,
        )
    if kind == "regression":
        allowed = {"type", "metrics"}
        if set(specification) - allowed:
            raise ValueError("regression evaluator has unknown settings")
        return RegressionEvaluator(
            metrics=metrics or RegressionEvaluator.DEFAULT_METRICS, registry=registry
        )
    if kind == "custom":
        if set(specification) - {"type", "metrics", "options", "metric_pins"}:
            raise ValueError("custom evaluator has unknown settings")
        if not metrics:
            raise ValueError("custom evaluator requires registered metrics only")
        options = specification.get("options", {})
        if not isinstance(options, Mapping) or any(
            isinstance(value, (dict, list)) for value in options.values()
        ):
            raise ValueError("custom evaluator options must be scalar JSON values")
        for metric in metrics:
            registry.unit(metric)
        pins = specification.get("metric_pins")
        if not isinstance(pins, Mapping) or set(pins) != set(metrics):
            raise ValueError("custom evaluator requires a SHA-256 pin for every metric")
        for metric in metrics:
            pin = pins[metric]
            if (
                not isinstance(pin, str)
                or len(pin) != 64
                or any(character not in "0123456789abcdef" for character in pin)
                or registry.implementation_sha256(metric) != pin
            ):
                raise ValueError(f"custom evaluator metric {metric!r} is not pinned")
        return QualityEvaluator(metrics, options=options, registry=registry)
    raise ValueError("unsupported evaluator type")


def _paired(expected: Any, actual: Any) -> bool:
    return (
        isinstance(expected, Sequence)
        and not isinstance(expected, (str, bytes))
        and isinstance(actual, Sequence)
        and not isinstance(actual, (str, bytes))
        and len(expected) == len(actual)
        and len(expected) > 0
    )


def _finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(value)
    except OverflowError:
        return False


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
        if not _finite_number(expected) or not _finite_number(actual):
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
