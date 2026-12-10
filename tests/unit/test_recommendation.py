"""Recommendation and deterministic next-experiment policy fixtures."""

from datetime import UTC, datetime
from uuid import uuid4

from marginal.optimization.recommendation import build_recommendation
from marginal.optimization.search import suggest_next_experiment
from marginal.schemas import (
    AggregateMetric,
    BenchmarkResult,
    Candidate,
    Constraint,
    Experiment,
    OptimizationSession,
)

HASH = "a" * 64


def make_session(*, baseline_id=None, constraints=(), policy=None):
    return OptimizationSession(
        id=uuid4(),
        name="demo",
        workload_id=uuid4(),
        objectives=[{"metric": "latency", "direction": "minimize", "unit": "ms"}],
        constraints=constraints,
        budget={"max_trials": 5, "max_runtime_seconds": 60.0},
        status="running",
        baseline_id=baseline_id,
        selection_policy=policy,
    )


def make_candidate(session, candidate_id=None):
    return Candidate(
        id=candidate_id or uuid4(),
        session_id=session.id,
        implementation_ref="approved",
        language="python",
        configuration={},
        content_hash=HASH,
    )


def make_evidence(
    session, candidate, *, estimate, lower=None, upper=None, correctness="passed"
):
    experiment = Experiment(
        id=uuid4(),
        candidate_id=candidate.id,
        workload_id=session.workload_id,
        environment={
            "os": "test",
            "hardware": {},
            "runtime": {},
            "dependency_hash": HASH,
            "measurement_scope": "worker",
            "instrumentation_version": "1",
        },
        seed=0,
        phase="benchmark",
        split="validation",
        status="completed",
        started_at=datetime.now(UTC),
        finished_at=datetime.now(UTC),
    )
    bounds = {}
    if lower is not None and upper is not None:
        bounds = {"lower_bound": lower, "upper_bound": upper, "confidence_level": 0.95}
    result = BenchmarkResult(
        experiment_id=experiment.id,
        correctness=correctness,
        metrics=[
            AggregateMetric(
                metric="latency",
                unit="ms",
                estimate=estimate,
                sample_count=20,
                method="median",
                **bounds,
            )
        ],
    )
    return experiment, result


def test_frontier_has_only_feasible_correctness_passed_candidates():
    session = make_session(
        constraints=[Constraint(metric="latency", unit="ms", operator="<=", bound=10.0)]
    )
    fast, slow, unknown = (make_candidate(session) for _ in range(3))
    pairs = [
        make_evidence(session, fast, estimate=5.0, lower=4.0, upper=6.0),
        make_evidence(session, slow, estimate=11.0, lower=10.5, upper=11.5),
        make_evidence(session, unknown, estimate=9.0, correctness="unknown"),
    ]
    outcome = build_recommendation(
        session,
        [fast, slow, unknown],
        [p[0] for p in pairs],
        {p[0].id: p[1] for p in pairs},
    )
    assert outcome.recommendation.frontier == (fast.id,)
    assert outcome.recommendation.selected_candidate_id == fast.id
    assert {item.candidate_id for item in outcome.infeasible} == {slow.id}
    assert {item.candidate_id for item in outcome.indeterminate} == {unknown.id}
    assert len(outcome.recommendation.evidence_experiment_ids) == 3
    assert outcome.recommendation.validation_status.value == "pending"


def test_missing_interval_is_indeterminate_and_excluded():
    session = make_session(
        constraints=[Constraint(metric="latency", unit="ms", operator="<=", bound=10.0)]
    )
    candidate = make_candidate(session)
    experiment, result = make_evidence(session, candidate, estimate=5.0)
    outcome = build_recommendation(
        session, [candidate], [experiment], {experiment.id: result}
    )
    assert outcome.recommendation.frontier == ()
    assert outcome.recommendation.selected_candidate_id is None
    assert "uncertainty interval" in outcome.indeterminate[0].reasons[0]


def test_multiple_tradeoffs_have_no_winner_without_policy():
    session = OptimizationSession(
        id=uuid4(),
        name="tradeoffs",
        workload_id=uuid4(),
        objectives=[
            {"metric": "quality", "direction": "maximize", "unit": "ratio"},
            {"metric": "latency", "direction": "minimize", "unit": "ms"},
        ],
        constraints=[],
        budget={"max_trials": 4, "max_runtime_seconds": 60.0},
        status="running",
    )
    first, second = make_candidate(session), make_candidate(session)
    evidence = [
        make_evidence(session, first, estimate=1.0),
        make_evidence(session, second, estimate=2.0),
    ]
    results = {}
    for pair, quality in zip(evidence, (0.8, 0.9), strict=True):
        exp, result = pair
        results[exp.id] = BenchmarkResult(
            experiment_id=exp.id,
            correctness="passed",
            metrics=[
                AggregateMetric(
                    metric="quality",
                    unit="ratio",
                    estimate=quality,
                    sample_count=20,
                    method="median",
                ),
                result.metrics[0],
            ],
        )
    outcome = build_recommendation(
        session,
        [first, second],
        [p[0] for p in evidence],
        results,
        exact_metrics={"quality", "latency"},
    )
    assert set(outcome.recommendation.frontier) == {first.id, second.id}
    assert outcome.recommendation.selected_candidate_id is None


def test_lexicographic_policy_selects_explicit_priority():
    session = OptimizationSession(
        id=uuid4(),
        name="two-objective",
        workload_id=uuid4(),
        objectives=[
            {"metric": "quality", "direction": "maximize", "unit": "ratio"},
            {"metric": "latency", "direction": "minimize", "unit": "ms"},
        ],
        constraints=[],
        budget={"max_trials": 4, "max_runtime_seconds": 60.0},
        status="running",
        selection_policy={"type": "lexicographic", "metrics": ["quality", "latency"]},
    )
    candidates = [make_candidate(session), make_candidate(session)]
    experiments, results = [], {}
    for candidate, quality, latency in zip(
        candidates, (0.8, 0.9), (1.0, 3.0), strict=True
    ):
        exp, result = make_evidence(session, candidate, estimate=latency)
        metrics = [
            AggregateMetric(
                metric="quality",
                unit="ratio",
                estimate=quality,
                sample_count=20,
                method="median",
            ),
            result.metrics[0],
        ]
        experiments.append(exp)
        results[exp.id] = BenchmarkResult(
            experiment_id=exp.id, correctness="passed", metrics=metrics
        )
    outcome = build_recommendation(
        session, candidates, experiments, results, exact_metrics={"quality", "latency"}
    )
    assert outcome.recommendation.selected_candidate_id == candidates[1].id


def test_search_prioritizes_baseline_then_untested_then_boundary():
    baseline_id = uuid4()
    session = make_session(
        baseline_id=baseline_id,
        constraints=[
            Constraint(metric="latency", unit="ms", operator="<=", bound=10.0)
        ],
    )
    baseline, other = make_candidate(session, baseline_id), make_candidate(session)
    assert (
        suggest_next_experiment(
            session, [other, baseline], [], {}, remaining_trials=3
        ).candidate_id
        == baseline.id
    )
    exp, result = make_evidence(session, baseline, estimate=9.5, lower=8.0, upper=12.0)
    suggestion = suggest_next_experiment(
        session, [other, baseline], [exp], {exp.id: result}, remaining_trials=2
    )
    assert suggestion.candidate_id == other.id
    exp2, result2 = make_evidence(session, other, estimate=8.0, lower=7.0, upper=11.0)
    suggestion = suggest_next_experiment(
        session,
        [other, baseline],
        [exp, exp2],
        {exp.id: result, exp2.id: result2},
        remaining_trials=1,
    )
    assert suggestion.candidate_id == baseline.id
    assert "not a prediction" in suggestion.rationale


def test_search_respects_trial_and_runtime_budgets():
    session = make_session()
    candidate = make_candidate(session)
    assert (
        suggest_next_experiment(
            session, [candidate], [], {}, remaining_trials=0
        ).candidate_id
        is None
    )
    assert (
        suggest_next_experiment(
            session,
            [candidate],
            [],
            {},
            remaining_trials=1,
            remaining_runtime_seconds=3.0,
            trial_runtime_seconds=4.0,
        ).candidate_id
        is None
    )
