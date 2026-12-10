import time
from pathlib import Path

import pytest

from marginal.benchmark.engine import run_benchmark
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
