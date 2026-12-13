import importlib.util
import json
from dataclasses import replace
from pathlib import Path
from types import MappingProxyType
from typing import Any

import pytest

from marginal.benchmark.evaluator import (
    BatchClassificationEvaluator,
    ClassificationEvaluator,
    ExactEvaluator,
    MetricRegistry,
    RegressionEvaluator,
    create_evaluator,
)
from marginal.benchmark.workload import load_workload
from marginal.core.approval import ApprovedSnapshot
from marginal.errors import DomainError, ErrorCode


def _snapshot(
    *, evaluator: Any = None, metrics: Any = None, splits: Any = None
) -> ApprovedSnapshot:
    cases = [{"id": f"case-{i}", "input": i, "expected": i} for i in range(5)]
    manifest = {
        "protocol_version": 1,
        "workload_id": "sample",
        "candidates": {"candidate": {"path": "candidate.py", "sha256": "0" * 64}},
        "entrypoints": {"candidate": "candidate.py"},
        "splits": splits
        or {"optimization": "optimization.json", "holdout": "holdout.json"},
        "warmups": 2,
        "repetitions": 4,
        "max_repetitions": 8,
        "seed": 42,
        "allowed_seeds": [42, 7],
        "evaluator": evaluator
        or {"type": "exact", "abs_tolerance": 0, "rel_tolerance": 0},
        "metrics": metrics
        or {
            "function_latency_ms": "ms",
            "process_latency_ms": "ms",
            "peak_rss_bytes": "bytes",
            "cpu_seconds": "s",
        },
    }
    return ApprovedSnapshot(
        workload_id="sample",
        candidate_id="candidate",
        configuration=MappingProxyType({}),
        manifest_hash="a" * 64,
        artifacts=MappingProxyType({"candidate.py": b""}),
        data=json.dumps(cases).encode(),
        data_artifacts=MappingProxyType(
            {
                "optimization.json": json.dumps(cases).encode(),
                "holdout.json": json.dumps(cases).encode(),
            }
        ),
        dependencies=b"",
        dependency_artifacts=MappingProxyType({}),
        data_hash="b" * 64,
        dependency_hash="c" * 64,
        candidate_hash="d" * 64,
        manifest_bytes=json.dumps(manifest).encode(),
    )


def test_exact_evaluator_uses_recursive_structure_and_numeric_tolerance() -> None:
    evaluator = ExactEvaluator(abs_tolerance=0.01, rel_tolerance=0)

    assert evaluator.evaluate({"x": [1, True]}, {"x": [1.005, True]}).correct
    assert not evaluator.evaluate({"x": [1, True]}, {"x": [1, 1]}).correct
    assert not evaluator.evaluate({"x": [1]}, {"x": [1, 2]}).correct
    assert not evaluator.evaluate({"x": 1}, {"x": 1.1}).correct


def test_exact_evaluator_rejects_non_finite_actual_numbers() -> None:
    result = ExactEvaluator().evaluate(1.0, float("nan"))
    assert not result.correct


def test_classification_evaluator_reports_registered_binary_metrics() -> None:
    evaluator = ClassificationEvaluator()

    result = evaluator.evaluate_many([1, 1, 0, 0], [1, 0, 0, 0])

    assert result.correct
    assert result.metrics == {
        "accuracy": 0.75,
        "precision": 1.0,
        "recall": 0.5,
        "f1": 2 / 3,
    }
    assert result.metric_units == {
        "accuracy": "ratio",
        "precision": "ratio",
        "recall": "ratio",
        "f1": "ratio",
    }


def test_classification_auc_uses_finite_scores_and_handles_ties() -> None:
    evaluator = ClassificationEvaluator(metrics=("roc_auc",))

    result = evaluator.evaluate_many([1, 0, 1, 0], [0.9, 0.5, 0.5, 0.1])

    assert result.correct
    assert result.metrics == {"roc_auc": 0.875}
    malformed = evaluator.evaluate_many([1, 0], [float("nan"), 0.1])
    assert not malformed.correct and malformed.reason is not None
    assert "finite numeric scores" in malformed.reason


def test_batch_classification_evaluator_flattens_aligned_inference_batches() -> None:
    evaluator = BatchClassificationEvaluator(metrics=("accuracy",))

    result = evaluator.evaluate_many([[1, 0], [1, 1]], [[1, 0], [0, 1]])

    assert result.correct
    assert result.metrics == {"accuracy": 0.75}
    assert result.metric_units == {"accuracy": "ratio"}
    assert not evaluator.evaluate_many([[1, 0]], [[1]]).correct
    assert not evaluator.evaluate_many([[]], [[]]).correct
    assert not evaluator.evaluate_many([[1, [0]]], [[1, 0]]).correct


def test_regression_evaluator_reports_error_metrics_and_rejects_bad_values() -> None:
    result = RegressionEvaluator().evaluate_many([1, 2, 3], [1, 3, 2])

    assert result.correct
    assert result.metrics == {"mae": 2 / 3, "rmse": (2 / 3) ** 0.5, "r2": 0.0}
    assert result.metric_units == {"mae": "target", "rmse": "target", "r2": "ratio"}
    assert not RegressionEvaluator().evaluate_many([1, float("inf")], [1, 2]).correct
    assert (
        not RegressionEvaluator(metrics=("r2",)).evaluate_many([1, 1], [1, 1]).correct
    )


def test_evaluator_factory_fails_closed_on_malformed_or_unregistered_metrics() -> None:
    assert isinstance(create_evaluator({"type": "exact"}), ExactEvaluator)
    assert isinstance(
        create_evaluator({"type": "classification", "metrics": ["accuracy"]}),
        ClassificationEvaluator,
    )
    assert isinstance(
        create_evaluator({"type": "classification_batch", "metrics": ["accuracy"]}),
        BatchClassificationEvaluator,
    )
    with pytest.raises(ValueError, match="registered"):
        create_evaluator({"type": "custom", "metrics": ["os_system"]})
    with pytest.raises(ValueError, match="unknown settings"):
        create_evaluator({"type": "exact", "implementation": "module:function"})


def test_custom_metric_is_registered_by_host_and_never_supplied_in_spec() -> None:
    registry = MetricRegistry()
    with pytest.raises(ValueError, match="host-approved"):
        registry.register(
            "first",
            lambda expected, actual, options: 1.0,
            unit="widgets",
            host_approved=False,
        )
    registry.register(
        "first",
        lambda expected, actual, options: float(len(actual)),
        unit="widgets",
        host_approved=True,
    )

    evaluator = create_evaluator(
        {
            "type": "custom",
            "metrics": ["first"],
            "options": {"mode": "safe"},
            "metric_pins": {"first": registry.implementation_sha256("first")},
        },
        registry=registry,
    )
    result = evaluator.evaluate_many([1, 2], [3, 4])
    assert result.correct and result.metrics == {"first": 2.0}
    assert result.metric_units == {"first": "widgets"}
    with pytest.raises(ValueError, match="SHA-256 pin"):
        create_evaluator({"type": "custom", "metrics": ["first"]}, registry=registry)
    with pytest.raises(ValueError, match="not pinned"):
        create_evaluator(
            {
                "type": "custom",
                "metrics": ["first"],
                "metric_pins": {"first": "0" * 64},
            },
            registry=registry,
        )
    with pytest.raises(ValueError, match="unknown settings"):
        create_evaluator(
            {"type": "custom", "metrics": ["first"], "code": "print(1)"},
            registry=registry,
        )


def test_custom_metric_pin_covers_module_source_and_fails_closed_if_missing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    module_path = tmp_path / "trusted_metric.py"
    module_path.write_text(
        "def score(expected, actual, options):\n    return float(len(actual))\n",
        encoding="utf-8",
    )
    spec = importlib.util.spec_from_file_location("trusted_metric", module_path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    registry = MetricRegistry()
    registry.register("score", module.score, unit="count", host_approved=True)
    original_sha256 = registry.implementation_sha256("score")

    module_path.write_text(
        module_path.read_text(encoding="utf-8") + "\n# reviewed module changed\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="changed after registration"):
        registry.implementation_sha256("score")

    module_path.write_text(
        "def score(expected, actual, options):\n    return float(len(actual))\n",
        encoding="utf-8",
    )
    original_read_bytes = Path.read_bytes

    def fail_source_read(path: Path) -> bytes:
        if path == module_path:
            raise OSError("source unavailable")
        return original_read_bytes(path)

    monkeypatch.setattr(Path, "read_bytes", fail_source_read)
    with pytest.raises(ValueError, match="source module must be readable"):
        registry.implementation_sha256("score")

    assert len(original_sha256) == 64


def test_workload_uses_pinned_split_and_stable_seeded_order() -> None:
    snapshot = _snapshot()

    first = load_workload(snapshot, "optimization", repetitions=8, seed=7)
    second = load_workload(snapshot, "optimization", repetitions=8, seed=7)
    holdout = load_workload(snapshot, "holdout", repetitions=3, seed=7)

    assert first.cases == second.cases
    assert len(first.cases) == 8
    assert [case.pair_id for case in first.cases] == [
        case.pair_id for case in second.cases
    ]
    assert len(holdout.cases) == 3
    assert first.entrypoint == "candidate:execute"
    assert first.warmups == 2


def test_workload_rejects_unapproved_seed_and_repetition_limit() -> None:
    snapshot = _snapshot()

    with pytest.raises(DomainError) as error:
        load_workload(snapshot, "optimization", seed=8)
    assert error.value.code is ErrorCode.NOT_APPROVED

    with pytest.raises(DomainError) as error:
        load_workload(snapshot, "optimization", repetitions=9)
    assert error.value.code is ErrorCode.INVALID_ARGUMENT


def test_workload_accepts_pinned_rust_source_and_toolchain() -> None:
    snapshot = _snapshot()
    manifest = json.loads(snapshot.manifest_bytes)
    manifest["execution"] = {
        "candidate": {
            "language": "rust",
            "source": "candidate.rs",
            "compiler": "rustc",
            "compiler_path": "/toolchain/bin/rustc",
            "compiler_version": "rustc 1.100.1",
            "compiler_sha256": "a" * 64,
            "target_triple": "x86_64-unknown-linux-gnu",
            "flags": ["--edition=2021"],
        }
    }
    rust_snapshot = replace(
        snapshot,
        artifacts=MappingProxyType({"candidate.rs": b"fn main() {}"}),
        manifest_bytes=json.dumps(manifest).encode(),
    )

    workload = load_workload(rust_snapshot, "optimization")

    assert workload.entrypoint == "candidate.rs"
    assert workload.execution["language"] == "rust"


def test_workload_rejects_unpinned_or_unsafe_rust_source() -> None:
    snapshot = _snapshot()
    manifest = json.loads(snapshot.manifest_bytes)
    execution = {
        "language": "rust",
        "source": "../candidate.rs",
        "compiler": "rustc",
        "compiler_path": "/toolchain/bin/rustc",
        "compiler_version": "rustc 1.100.1",
        "compiler_sha256": "a" * 64,
        "target_triple": "x86_64-unknown-linux-gnu",
        "flags": ["--edition=2021"],
    }
    manifest["execution"] = {"candidate": execution}
    rust_snapshot = replace(
        snapshot,
        artifacts=MappingProxyType({"candidate.rs": b"fn main() {}"}),
        manifest_bytes=json.dumps(manifest).encode(),
    )

    with pytest.raises(DomainError, match="manifest is invalid"):
        load_workload(rust_snapshot, "optimization")


def test_workload_fails_closed_on_unknown_split_evaluator_or_metric() -> None:
    with pytest.raises(DomainError):
        load_workload(
            _snapshot(splits={"optimization": "optimization.json"}), "holdout"
        )
    with pytest.raises(DomainError):
        load_workload(_snapshot(evaluator={"type": "custom"}), "optimization")
    with pytest.raises(DomainError):
        load_workload(_snapshot(metrics={"mystery": "widgets"}), "optimization")
