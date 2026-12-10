"""Acceptance checks for the matched-budget adaptive search benchmark."""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_RUNNER_PATH = (
    Path(__file__).resolve().parents[2] / "benchmarks" / "adaptive" / "run.py"
)
_SPEC = importlib.util.spec_from_file_location(
    "adaptive_benchmark_runner", _RUNNER_PATH
)
assert _SPEC is not None and _SPEC.loader is not None
_RUNNER = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(_RUNNER)
POLICIES = _RUNNER.POLICIES
run_benchmark = _RUNNER.run_benchmark


def test_policies_share_trial_budget_and_use_held_out_test_data() -> None:
    report = run_benchmark(replicates=2, grid_size=4, samples_per_split=12, seed=71)

    assert report["search_budget"] == 16
    assert set(report["policies"]) == set(POLICIES)
    for policy in POLICIES:
        runs = report["policies"][policy]["runs"]
        assert len(runs) == 2
        for run in runs:
            assert run["trial_count"] == report["search_budget"]
            assert 1 <= run["unique_configurations"] <= run["trial_count"]
            assert run["search_seed"] != run["test_seed"]
            assert run["test_regret"] >= -1e-12
            assert run["selected_parameters"]
            assert run["selected_is_empirical"] is True


def test_benchmark_results_are_reproducible_for_fixed_seeds() -> None:
    first = run_benchmark(replicates=2, grid_size=4, samples_per_split=12, seed=11)
    second = run_benchmark(replicates=2, grid_size=4, samples_per_split=12, seed=11)

    for policy in POLICIES:
        assert first["policies"][policy]["runs"] == second["policies"][policy]["runs"]
        if policy == "exhaustive":
            assert all(
                run["unique_configurations"] == first["search_budget"]
                for run in first["policies"][policy]["runs"]
            )


def test_exhaustive_baseline_requires_budget_equal_to_grid_size() -> None:
    with pytest.raises(ValueError, match="grid"):
        run_benchmark(
            replicates=1,
            grid_size=4,
            samples_per_split=8,
            seed=3,
            search_budget=12,
        )
