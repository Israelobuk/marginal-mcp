import time
from pathlib import Path
from uuid import uuid4

import pytest

from marginal.benchmark.engine import run_benchmark, to_domain_result
from marginal.config import load_config
from marginal.core.approval import ApprovalRegistry


@pytest.mark.parametrize(
    "candidate", ["native", "alternative", "merge_sort", "numpy_candidate", "incorrect"]
)
def test_pinned_sort_workload(candidate: str) -> None:
    root = Path(__file__).resolve().parents[2]
    registry = ApprovalRegistry(load_config(root / "configs/example.toml"))
    snapshot = registry.approve_candidate("sort-v1", candidate, {})
    result = run_benchmark(snapshot, repetitions=1, deadline=time.monotonic() + 30)
    assert result.status == "completed"
    assert result.correctness == ("failed" if candidate == "incorrect" else "passed")
    if candidate != "incorrect":
        measured = [sample for sample in result.samples if not sample.warmup]
        assert len(measured) == 8


@pytest.mark.parametrize("candidate,expected_count", [("native", 4), ("incorrect", 0)])
def test_domain_conversion_preserves_metric_scope_and_correctness(
    candidate: str, expected_count: int
) -> None:
    root = Path(__file__).resolve().parents[2]
    registry = ApprovalRegistry(load_config(root / "configs/example.toml"))
    snapshot = registry.approve_candidate("sort-v1", candidate, {})
    run = run_benchmark(snapshot, repetitions=1, deadline=time.monotonic() + 30)

    result, measurements = to_domain_result(uuid4(), run, resamples=200)

    assert result.correctness.value == (
        "failed" if candidate == "incorrect" else "passed"
    )
    assert len(result.metrics) == expected_count
    if candidate == "incorrect":
        assert measurements == ()
        assert any("failed or incorrect" in warning for warning in result.warnings)
    else:
        assert len(measurements) == 8 * expected_count
        assert {metric.measurement_scope for metric in result.metrics} == {
            "worker",
            "process",
            "worker_process_tree",
        }
        assert all(metric.sample_count == 8 for metric in result.metrics)
        assert all(metric.expected_sample_count == 8 for metric in result.metrics)
