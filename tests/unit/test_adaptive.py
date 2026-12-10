"""Contract tests for the opt-in adaptive search policy."""

from __future__ import annotations

import pytest

from marginal.optimization.adaptive import (
    AdaptiveSearch,
    CandidateMetadata,
    CategoricalParameter,
    FloatParameter,
    IntegerParameter,
    SearchSpace,
    enumerate_configurations,
    random_configuration,
)


def test_search_space_validates_unique_names_and_finite_bounds() -> None:
    with pytest.raises(ValueError, match="unique"):
        SearchSpace(
            (
                IntegerParameter("workers", 1, 3),
                CategoricalParameter("workers", ("small", "large")),
            )
        )

    with pytest.raises(ValueError, match="finite"):
        FloatParameter("timeout", 0.0, float("inf"))


def test_optuna_proposal_is_cost_aware_and_never_claimed_as_empirical() -> None:
    pytest.importorskip("optuna")
    space = SearchSpace(
        (
            CategoricalParameter("engine", ("baseline", "vectorized")),
            IntegerParameter("batch", 1, 8, step=1),
            FloatParameter("threads", 1.0, 4.0),
        )
    )
    adaptive = AdaptiveSearch(space, seed=19)
    first = adaptive.propose(
        remaining_trials=8,
        remaining_runtime_seconds=10.0,
        estimated_trial_runtime_seconds=1.0,
    )
    assert first is not None
    assert first.is_prediction is True
    assert first.empirically_validated is False
    assert set(first.parameters) == {"engine", "batch", "threads"}
    assert 1 <= first.parameters["batch"] <= 8

    adaptive.observe(
        first,
        objective_value=0.6,
        evaluation_cost_seconds=1.0,
        constraint_violations=(),
        correctness_passed=True,
        candidate=CandidateMetadata(
            candidate_id="candidate-1",
            content_hash="a" * 64,
            experiment_id="experiment-1",
        ),
    )
    assert adaptive.candidate_metadata(first.trial_number) == CandidateMetadata(
        candidate_id="candidate-1",
        content_hash="a" * 64,
        experiment_id="experiment-1",
    )
    second = adaptive.propose(
        remaining_trials=1,
        remaining_runtime_seconds=0.5,
        estimated_trial_runtime_seconds=1.0,
    )
    assert second is None
    assert "runtime" in adaptive.last_stop_reason.lower()


def test_incorrect_observation_is_recorded_as_infeasible() -> None:
    pytest.importorskip("optuna")
    adaptive = AdaptiveSearch(SearchSpace((IntegerParameter("size", 1, 4),)), seed=3)
    proposal = adaptive.propose(remaining_trials=2)
    assert proposal is not None

    adaptive.observe(
        proposal,
        objective_value=0.1,
        evaluation_cost_seconds=0.2,
        correctness_passed=False,
    )
    assert adaptive.constraint_values(proposal.trial_number) == (1.0,)


def test_seed_observation_restores_evidence_metadata_and_reproducible_proposals() -> (
    None
):
    pytest.importorskip("optuna")
    space = SearchSpace(
        (
            CategoricalParameter("engine", ("baseline", "vectorized")),
            IntegerParameter("batch", 1, 4),
        )
    )
    metadata = CandidateMetadata(
        candidate_id="registered-candidate",
        content_hash="b" * 64,
        experiment_id="completed-experiment",
    )

    def restore() -> AdaptiveSearch:
        search = AdaptiveSearch(space, seed=91)
        trial_number = search.seed_observation(
            parameters={"engine": "vectorized", "batch": 2},
            objective_value=0.4,
            evaluation_cost_seconds=0.3,
            constraint_violations=(0.0,),
            correctness_passed=True,
            candidate=metadata,
        )
        assert trial_number == 0
        assert search.constraint_values(trial_number) == (0.0, 0.0)
        assert search.candidate_metadata(trial_number) == metadata
        return search

    left = restore().propose(remaining_trials=3)
    right = restore().propose(remaining_trials=3)
    assert left is not None and right is not None
    assert dict(left.parameters) == dict(right.parameters)


def test_seed_observation_rejects_parameters_outside_typed_space() -> None:
    pytest.importorskip("optuna")
    adaptive = AdaptiveSearch(SearchSpace((IntegerParameter("batch", 1, 4),)), seed=2)
    with pytest.raises(ValueError, match="space"):
        adaptive.seed_observation(
            parameters={"batch": 9},
            objective_value=1.0,
            evaluation_cost_seconds=0.2,
            correctness_passed=True,
            candidate=CandidateMetadata(
                candidate_id="old-candidate",
                content_hash="c" * 64,
                experiment_id="old-experiment",
            ),
        )


def test_random_and_exhaustive_baselines_are_reproducible_and_budget_comparable() -> (
    None
):
    space = SearchSpace(
        (
            CategoricalParameter("backend", ("cpu", "gpu")),
            IntegerParameter("batch", 1, 2),
        )
    )
    assert len(enumerate_configurations(space, limit=4)) == 4
    assert random_configuration(space, seed=27) == random_configuration(space, seed=27)
    with pytest.raises(ValueError, match="limit"):
        enumerate_configurations(space, limit=3)
