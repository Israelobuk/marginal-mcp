from __future__ import annotations

import pytest

from marginal.schemas import Measurement
from marginal.statistics.comparison import compare_paired, compare_relative_paired
from marginal.statistics.confidence import bootstrap_interval
from marginal.statistics.distributions import summarize


def measurement(metric: str, scope: str, value: float, index: int = 0) -> Measurement:
    return Measurement(
        experiment_id="00000000-0000-0000-0000-000000000001",
        metric=metric,
        value=value,
        unit="ms",
        sample_index=index,
        measurement_scope=scope,
    )


def test_distribution_semantics_and_scope_partitioning() -> None:
    rows = [
        measurement("latency", "worker", v, i) for i, v in enumerate([1, 2, 3, 4, 100])
    ]
    rows.append(measurement("latency", "process", 50))
    summaries = summarize(rows, failed_attempts=2, total_attempts=8)
    process, worker = summaries
    assert worker.measurement_scope == "worker"
    assert worker.median == 3
    assert worker.p95 == pytest.approx(80.8)  # Type 7 linear interpolation.
    assert (
        worker.attempt_count == 8
        and worker.failure_count == 2
        and worker.sample_count == 5
    )
    assert worker.standard_deviation == pytest.approx(43.6176569751)
    assert process.sample_count == 1
    assert any("P95/P99" in w for w in worker.warnings)

    paired_rows = [
        measurement("paired", scope, value, index)
        for index, (scope, value) in enumerate(
            [("worker", 1), ("process", 1), ("worker", 2), ("process", 2)]
        )
    ]
    paired = summarize(
        paired_rows,
        independent_groups=["block-a", "block-a", "block-b", "block-b"],
    )
    assert all(
        any("2 independent observation" in warning for warning in item.warnings)
        for item in paired
    )


def test_distribution_rejects_unit_conflict_and_bad_attempt_count() -> None:
    with pytest.raises(ValueError, match="multiple units"):
        summarize(
            [
                measurement("latency", "worker", 1),
                Measurement(
                    experiment_id="00000000-0000-0000-0000-000000000001",
                    metric="latency",
                    value=1,
                    unit="s",
                    sample_index=0,
                    measurement_scope="worker",
                ),
            ]
        )
    with pytest.raises(ValueError, match="total_attempts"):
        summarize(
            [measurement("latency", "worker", 1)], failed_attempts=1, total_attempts=1
        )


def test_seeded_bootstrap_and_constant_data() -> None:
    a = bootstrap_interval([4, 4, 4], resamples=100, seed=42)
    b = bootstrap_interval([4, 4, 4], resamples=100, seed=42)
    assert a == b
    assert (a.estimate, a.lower, a.upper) == (4, 4, 4)
    with pytest.raises(ValueError):
        bootstrap_interval([])


def test_block_bootstrap_warns_when_only_one_block() -> None:
    result = bootstrap_interval([1, 2], block_ids=["a", "a"], resamples=50)
    assert "block" in result.method
    assert result.warnings


def test_block_bootstrap_supports_unequal_repetition_counts_per_case() -> None:
    result = bootstrap_interval(
        [1.0, 2.0, 3.0, 10.0, 11.0],
        block_ids=["case-a", "case-a", "case-a", "case-b", "case-b"],
        resamples=100,
        seed=42,
    )

    assert result.method == "seeded percentile block bootstrap"
    assert result.lower <= result.estimate <= result.upper


def test_relative_latency_interval_bootstraps_ratio_and_respects_bound() -> None:
    baseline = {"a1": 100.0, "a2": 110.0, "b1": 200.0, "b2": 210.0}
    candidate = {"a1": 2.0, "a2": 3.0, "b1": 8.0, "b2": 9.0}
    blocks = {"a1": "a", "a2": "a", "b1": "b", "b2": "b"}

    first = compare_relative_paired(
        candidate,
        baseline,
        metric="latency",
        unit="ms",
        resamples=2000,
        seed=41,
        block_by_pair=blocks,
    )
    second = compare_relative_paired(
        candidate,
        baseline,
        metric="latency",
        unit="ms",
        resamples=2000,
        seed=41,
        block_by_pair=blocks,
    )

    assert first == second
    assert first.interval is not None
    assert first.improvement_pct == pytest.approx(96.45161290322581)
    assert first.interval.upper <= 100.0
    assert first.independent_blocks == 2
    assert first.interval.method == "seeded paired ratio block bootstrap"


def test_relative_throughput_improvement_uses_higher_is_better_direction() -> None:
    result = compare_relative_paired(
        {"a": 300.0, "b": 500.0},
        {"a": 100.0, "b": 200.0},
        metric="throughput",
        unit="items/s",
        beneficial_direction="higher",
        resamples=200,
    )

    assert result.improvement_pct == pytest.approx(166.6666666667)


def test_paired_difference_not_ci_overlap_and_practical_direction() -> None:
    baseline = {str(i): float(i) for i in range(12)}
    candidate = {str(i): float(i) - 3 for i in range(12)}
    result = compare_paired(
        candidate,
        baseline,
        metric="latency",
        unit="ms",
        practical_threshold=2,
        beneficial_direction="lower",
        seed=7,
        resamples=500,
    )
    assert result.effect == -3
    assert result.effect_direction == "lower"
    assert result.practically_significant
    assert result.interval is not None and result.interval.upper < 0
    no_gain = compare_paired(baseline, baseline, metric="latency", unit="ms")
    assert not no_gain.practically_significant


def test_paired_missing_and_single_pair_evidence() -> None:
    with pytest.raises(ValueError, match="matching pair"):
        compare_paired({"a": 1}, {"b": 2}, metric="m", unit="u")
    result = compare_paired({"a": 1}, {"a": 2}, metric="m", unit="u")
    assert result.interval is None and result.warnings
    with pytest.raises(ValueError, match="block_by_pair"):
        compare_paired(
            {"a": 1, "b": 2},
            {"a": 2, "b": 3},
            metric="m",
            unit="u",
            block_by_pair={"a": "x"},
        )


def test_invalid_bootstrap_inputs() -> None:
    for kwargs in ({"confidence_level": 1.0}, {"resamples": 0}, {"block_ids": ["x"]}):
        with pytest.raises(ValueError):
            bootstrap_interval([1, 2], **kwargs)  # type: ignore[arg-type]
