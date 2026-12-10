import json
from types import MappingProxyType

import pytest
from marginal.benchmark.workload import load_workload

from marginal.benchmark.evaluator import ExactEvaluator
from marginal.core.approval import ApprovedSnapshot
from marginal.errors import DomainError, ErrorCode


def _snapshot(*, evaluator=None, metrics=None, splits=None) -> ApprovedSnapshot:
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
    assert first.entrypoint == "candidate.py"
    assert first.warmups == 2


def test_workload_rejects_unapproved_seed_and_repetition_limit() -> None:
    snapshot = _snapshot()

    with pytest.raises(DomainError) as error:
        load_workload(snapshot, "optimization", seed=8)
    assert error.value.code is ErrorCode.NOT_APPROVED

    with pytest.raises(DomainError) as error:
        load_workload(snapshot, "optimization", repetitions=9)
    assert error.value.code is ErrorCode.INVALID_ARGUMENT


def test_workload_fails_closed_on_unknown_split_evaluator_or_metric() -> None:
    with pytest.raises(DomainError):
        load_workload(
            _snapshot(splits={"optimization": "optimization.json"}), "holdout"
        )
    with pytest.raises(DomainError):
        load_workload(_snapshot(evaluator={"type": "custom"}), "optimization")
    with pytest.raises(DomainError):
        load_workload(_snapshot(metrics={"mystery": "widgets"}), "optimization")
