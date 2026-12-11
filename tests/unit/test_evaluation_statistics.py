from __future__ import annotations

import pytest

from marginal_evaluation.statistics import compare_paired_binary, summarize_paired


def test_paired_numeric_summary_uses_tasks_and_is_reproducible() -> None:
    baseline = {f"task-{i}": float(i + 2) for i in range(8)}
    candidate = {
        task: value + (1.0 if i < 5 else 0.0)
        for i, (task, value) in enumerate(baseline.items())
    }

    result = summarize_paired(candidate, baseline, seed=17, resamples=1_000)
    again = summarize_paired(candidate, baseline, seed=17, resamples=1_000)

    assert result == again
    assert result.task_count == 8
    assert result.candidate_mean == pytest.approx(6.125)
    assert result.baseline_mean == pytest.approx(5.5)
    assert result.candidate_median == pytest.approx(6.5)
    assert result.baseline_median == pytest.approx(5.5)
    assert result.candidate_sample_sd is not None
    assert result.baseline_sample_sd is not None
    assert result.mean_effect == pytest.approx(0.625)
    assert result.relative_effect == pytest.approx(0.625 / 5.5)
    assert (result.wins, result.ties, result.losses) == (5, 3, 0)
    assert result.mean_effect_interval is not None
    assert result.median_effect_interval is not None
    assert result.sufficient_for_inference


def test_small_samples_are_explicit_and_zero_variance_is_handled() -> None:
    result = summarize_paired({"a": 3.0, "b": 3.0}, {"a": 2.0, "b": 2.0})

    assert result.candidate_sample_sd == 0.0
    assert result.paired_effect_size is None
    assert result.mean_effect_interval is None
    assert not result.sufficient_for_inference
    assert result.mean_effect_interval_unavailable_reason is not None
    assert result.insufficiency_reason is not None
    assert result.paired_effect_size_unavailable_reason is not None
    assert any("zero variance" in warning for warning in result.warnings)
    assert any("only 2 matched tasks" in warning for warning in result.warnings)


def test_zero_baseline_mean_has_no_relative_effect() -> None:
    result = summarize_paired(
        {f"t{i}": float(i - 2) for i in range(5)},
        {f"t{i}": float(i - 2) for i in range(5)},
    )

    assert result.baseline_mean == 0.0
    assert result.relative_effect is None
    assert any("relative effect is undefined" in warning for warning in result.warnings)


def test_binary_comparison_uses_exact_paired_test() -> None:
    baseline = {f"t{i}": False for i in range(8)}
    candidate = {f"t{i}": i < 4 for i in range(8)}

    result = compare_paired_binary(candidate, baseline)

    assert result.task_count == 8
    assert result.candidate_successes == 4
    assert result.baseline_successes == 0
    assert result.candidate_only_successes == 4
    assert result.baseline_only_successes == 0
    assert result.ties == 4
    assert result.candidate_rate == 0.5
    assert result.rate_difference == 0.5
    assert result.exact_two_sided_p_value == pytest.approx(0.125)
    assert result.sufficient_for_inference


def test_binary_no_discordance_and_small_sample_are_reported() -> None:
    result = compare_paired_binary({"a": True, "b": False}, {"a": True, "b": False})

    assert result.exact_two_sided_p_value == 1.0
    assert result.ties == 2
    assert not result.sufficient_for_inference
    assert result.insufficiency_reason is not None
    assert any("no discordant" in warning for warning in result.warnings)


def test_invalid_or_unmatched_inputs_are_rejected() -> None:
    with pytest.raises(ValueError, match="identical matched task IDs"):
        summarize_paired({"a": 1.0}, {"b": 1.0})
    with pytest.raises(ValueError, match="finite number"):
        summarize_paired({"a": float("nan")}, {"a": 1.0})
    with pytest.raises(TypeError, match="boolean"):
        compare_paired_binary({"a": 1}, {"a": True})  # type: ignore[dict-item]
    with pytest.raises(ValueError, match="resamples"):
        summarize_paired({"a": 1.0}, {"a": 0.0}, resamples=0)
