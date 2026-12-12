from __future__ import annotations

import hashlib
import json
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch
from uuid import NAMESPACE_URL, uuid5

import pytest

from marginal_evaluation.codex import CodexRun
from marginal_evaluation.harness import (
    EvaluationHarness,
    ExperimentAuthorization,
    PlannedTrial,
    _authorization_fingerprint,
    _detected_model_reroute,
    _subscription_quota_exhausted,
)
from marginal_evaluation.persistence import TrialJournal
from marginal_evaluation.provenance import canonical_fingerprint
from marginal_evaluation.v1 import (
    AgentConfiguration,
    ComputationalCategory,
    ConditionArm,
    Difficulty,
    EvaluationBudget,
    EvaluationDataRef,
    EvaluationManifest,
    EvaluationTask,
    ExperimentalCondition,
    MetricDirection,
    ObjectiveMetric,
    TaskProvenance,
    TrialStatus,
)

MANIFEST_HASH = "e" * 64
NOW = datetime(2026, 2, 3, 12, 0, tzinfo=UTC)
MODEL_VERSION = "test-model-2026-02-03"


def _budget(*, max_cost_usd: float = 0.5) -> EvaluationBudget:
    return EvaluationBudget(
        max_trials=3,
        max_runtime_seconds=60.0,
        max_tokens_per_trial=100,
        max_total_tokens=300,
        max_cost_usd=max_cost_usd,
    )


def _task(index: int) -> EvaluationTask:
    fingerprint = f"{index + 1:064x}"
    return EvaluationTask(
        task_id=uuid5(NAMESPACE_URL, f"harness-task-{index}"),
        computational_category=ComputationalCategory.ALGORITHMS,
        title=f"Task {index}",
        prompt="Preserve the specified result.",
        initial_implementation="def solve(value): return value",
        permitted_modifications=("src/app.py",),
        objective_metrics=(
            ObjectiveMetric(
                name="latency", direction=MetricDirection.MINIMIZE, unit="ms"
            ),
        ),
        correctness_requirements=("Return the expected value.",),
        budget=_budget(),
        optimization_dataset_ref=EvaluationDataRef(
            path=f"data/optimization-{index}.jsonl",
            sha256=fingerprint,
            score_policy="exact-v1",
        ),
        independent_holdout_ref=EvaluationDataRef(
            path=f"evaluator/holdout-{index}.jsonl",
            sha256="a" * 64,
            score_policy="exact-v1",
        ),
        final_evaluation_ref=EvaluationDataRef(
            path=f"evaluator/final-{index}.jsonl",
            sha256="b" * 64,
            score_policy="exact-v1",
        ),
        environment_fingerprint="c" * 64,
        difficulty=Difficulty.EASY,
        seed=100 + index,
        provenance=TaskProvenance(
            task_fingerprint=fingerprint,
            manifest_fingerprint=MANIFEST_HASH,
            source_revision="0123456789abcdef0123456789abcdef01234567",
            captured_at=NOW,
        ),
    )


def _manifest(task_count: int = 6) -> EvaluationManifest:
    return EvaluationManifest(
        manifest_id=uuid5(NAMESPACE_URL, "harness-manifest"),
        name="Harness unit fixture",
        tasks=tuple(_task(index) for index in range(task_count)),
        manifest_fingerprint=MANIFEST_HASH,
        created_at=NOW,
    )


def _conditions() -> tuple[ExperimentalCondition, ...]:
    values: list[ExperimentalCondition] = []
    for arm in ConditionArm:
        is_baseline = arm == ConditionArm.C
        condition_budget = EvaluationBudget(
            max_trials=18,
            max_runtime_seconds=60.0,
            max_tokens_per_trial=100,
            max_total_tokens=1800,
            max_cost_usd=3.0,
        )
        values.append(
            ExperimentalCondition(
                condition_id=f"condition-{arm.value.lower()}",
                arm=arm,
                label=f"Condition {arm.value}",
                matched_pair_key="same-agent-config-v1",
                budget=condition_budget,
                agent=AgentConfiguration(
                    configuration_id=f"agent-{arm.value.lower()}",
                    display_name=f"Agent {arm.value}",
                    agent_kind="deterministic_baseline"
                    if is_baseline
                    else "model_agent",
                    model_name=None if is_baseline else "test-model",
                    system_prompt_fingerprint=None if is_baseline else "f" * 64,
                    implementation_fingerprint="d" * 64 if is_baseline else None,
                    settings={} if is_baseline else {"reasoning_effort": "medium"},
                ),
            )
        )
    return tuple(values)


def _authorization(
    *,
    fingerprint: str = MANIFEST_HASH,
    trial_count: int = 36,
    cost: float = 6.0,
    billing_mode: str = "paid_api",
    resolved_model_version: str = MODEL_VERSION,
    evaluation_mode: str = "confirmatory_model",
    max_trial_runtime_seconds: float = 600.0,
    max_total_trial_runtime_seconds: float = 21_600.0,
    max_wall_clock_seconds: float = 28_800.0,
) -> ExperimentAuthorization:
    return ExperimentAuthorization(
        manifest_fingerprint=fingerprint,
        approved_trial_count=trial_count,
        approved_max_cost_usd=cost,
        approver="unit-test host",
        authorized_at=NOW,
        execution_billing_boundary=(
            "existing subscription only; no paid API, no purchased credits, "
            "no automatic billing"
            if billing_mode == "existing_subscription"
            else "unit-test fixed-spend boundary"
        ),
        billing_mode=billing_mode,  # type: ignore[arg-type]
        approved_max_trial_runtime_seconds=max_trial_runtime_seconds,
        approved_max_total_trial_runtime_seconds=max_total_trial_runtime_seconds,
        approved_max_wall_clock_seconds=max_wall_clock_seconds,
        resolved_model_version=resolved_model_version,
        evaluation_mode=evaluation_mode,  # type: ignore[arg-type]
    )


def _harness(
    *,
    authorization: ExperimentAuthorization | None = None,
    reservation_journal: TrialJournal | None = None,
) -> EvaluationHarness:
    return EvaluationHarness(
        _manifest(),
        _conditions(),
        authorization=authorization,
        reservation_journal=reservation_journal,
    )


def _deterministic_plan(harness: EvaluationHarness) -> tuple[PlannedTrial, ...]:
    ids = (uuid5(NAMESPACE_URL, f"planned-trial-{index}") for index in range(54))
    with patch("marginal_evaluation.harness.uuid4", side_effect=lambda: next(ids)):
        return harness.plan(repetitions=3, randomization_seed=921)


def test_plan_contains_54_paired_trials_with_shared_seeds_and_reproducible_order() -> (
    None
):
    harness = _harness(authorization=_authorization())
    trials = _deterministic_plan(harness)
    repeated = _deterministic_plan(harness)

    assert len(trials) == 6 * 3 * 3 == 54
    assert trials == repeated
    assert [trial.order_index for trial in trials] == list(range(54))

    pairs: dict[str, list[PlannedTrial]] = defaultdict(list)
    for trial in trials:
        pairs[trial.pair_key].append(trial)
    assert len(pairs) == 18
    by_id = {condition.condition_id: condition.arm for condition in harness.conditions}
    for pair in pairs.values():
        assert len(pair) == 3
        assert {trial.arm for trial in pair} == set(ConditionArm)
        assert len({trial.seed for trial in pair}) == 1
        assert all(by_id[trial.condition_id] == trial.arm for trial in pair)
        assert [trial.order_index for trial in pair] == sorted(
            trial.order_index for trial in pair
        )
    arm_orders = [tuple(trial.arm for trial in pair) for pair in pairs.values()]
    assert len(set(arm_orders)) > 1
    assert any(
        order.index(ConditionArm.A) < order.index(ConditionArm.B)
        for order in arm_orders
    )
    assert any(
        order.index(ConditionArm.B) < order.index(ConditionArm.A)
        for order in arm_orders
    )


def test_ab_only_plan_contains_exactly_36_model_trials() -> None:
    conditions = tuple(
        condition
        for condition in _conditions()
        if condition.arm in {ConditionArm.A, ConditionArm.B}
    )
    harness = EvaluationHarness(
        _manifest(),
        conditions,
        authorization=_authorization(trial_count=36),
    )

    trials = harness.plan(repetitions=3, randomization_seed=921)
    harness.authorize_plan(trials)

    assert len(trials) == 6 * 3 * 2 == 36
    assert {trial.arm for trial in trials} == {ConditionArm.A, ConditionArm.B}
    assert len({trial.pair_key for trial in trials}) == 18


def test_plan_rejects_requested_model_alias_as_exact_model_version() -> None:
    authorization = _authorization(resolved_model_version="test-model")
    harness = _harness(authorization=authorization)
    plans = _deterministic_plan(harness)

    with pytest.raises(PermissionError, match="cannot be the configured model alias"):
        harness.authorize_plan(plans)


def test_exploratory_client_plan_allows_unavailable_served_model_and_balances_order() -> (
    None
):
    authorization = _authorization(
        cost=0,
        billing_mode="existing_subscription",
        resolved_model_version=None,  # type: ignore[arg-type]
        evaluation_mode="exploratory_client",
    )
    conditions = tuple(
        condition.model_copy(
            update={
                "agent": condition.agent.model_copy(
                    update={
                        "model_name": "gpt-6-luna",
                        "settings": {"reasoning_effort": "medium"},
                    }
                )
            }
        )
        for condition in _conditions()[:2]
    )
    harness = EvaluationHarness(_manifest(), conditions, authorization=authorization)
    trials = _deterministic_plan(harness)
    harness.authorize_plan(trials)
    first_arms = [trials[index].arm for index in range(0, len(trials), 2)]
    assert len(trials) == 36
    assert first_arms.count(ConditionArm.A) == 9
    assert first_arms.count(ConditionArm.B) == 9


def test_exploratory_reroute_signal_is_detected() -> None:
    assert _detected_model_reroute(
        ({"type": "model.rerouted", "from": "gpt-6-luna", "to": "other"},)
    )
    assert not _detected_model_reroute(({"type": "turn.completed"},))


def test_confirmatory_authorization_still_requires_served_model_version() -> None:
    with pytest.raises(ValueError, match="exact resolved model version"):
        _authorization(resolved_model_version=None)  # type: ignore[arg-type]


def test_authorization_is_required_and_must_match_manifest() -> None:
    trials = _deterministic_plan(_harness())
    with pytest.raises(PermissionError, match="host authorization is required"):
        _harness().authorize_plan(trials)
    with pytest.raises(ValueError, match="different evaluation manifest"):
        _harness(authorization=_authorization(fingerprint="f" * 64))
    with pytest.raises(ValueError, match="explicit execution and billing boundary"):
        ExperimentAuthorization(
            manifest_fingerprint=MANIFEST_HASH,
            approved_trial_count=1,
            approved_max_cost_usd=1.0,
            execution_billing_boundary="",
            approver="unit-test host",
            authorized_at=NOW,
            resolved_model_version=MODEL_VERSION,
        )
    with pytest.raises(ValueError, match="exact resolved model version"):
        ExperimentAuthorization(
            manifest_fingerprint=MANIFEST_HASH,
            approved_trial_count=1,
            approved_max_cost_usd=1.0,
            execution_billing_boundary="unit-test fixed-spend boundary",
            approver="unit-test host",
            authorized_at=NOW,
            resolved_model_version=" ",
        )


def test_authorization_rejects_trial_count_cost_and_task_budget_overruns() -> None:
    trials = _deterministic_plan(_harness(authorization=_authorization()))
    with pytest.raises(PermissionError, match="trial count exceeds host authorization"):
        _harness(authorization=_authorization(trial_count=35)).authorize_plan(trials)
    with pytest.raises(PermissionError, match="worst-case configured task cost"):
        _harness(authorization=_authorization(cost=5.99)).authorize_plan(trials)

    task_trials = tuple(
        trial
        for trial in trials
        if trial.task_id == trials[0].task_id and trial.arm == trials[0].arm
    )
    over_task_budget = task_trials + (task_trials[0],)
    with pytest.raises(PermissionError, match="task's configured trial budget"):
        _harness(
            authorization=_authorization(trial_count=60, cost=40.0)
        ).authorize_plan(over_task_budget)


def test_zero_additional_spend_requires_explicit_subscription_only_boundary() -> None:
    with pytest.raises(ValueError, match="paid API authorization"):
        _authorization(cost=0.0)
    with pytest.raises(ValueError, match="explicitly exclude"):
        ExperimentAuthorization(
            manifest_fingerprint=MANIFEST_HASH,
            approved_trial_count=36,
            approved_max_cost_usd=0.0,
            execution_billing_boundary="existing subscription",
            approver="unit-test host",
            authorized_at=NOW,
            billing_mode="existing_subscription",
            resolved_model_version=MODEL_VERSION,
        )


def test_subscription_only_zero_spend_reservation_preserves_unknown_cost(
    tmp_path: Path,
) -> None:
    journal = TrialJournal(tmp_path / "subscription.jsonl")
    authorization = _authorization(
        cost=0.0,
        billing_mode="existing_subscription",
    )
    harness = _harness(authorization=authorization, reservation_journal=journal)
    plan = next(
        trial for trial in _deterministic_plan(harness) if trial.arm == ConditionArm.A
    )
    harness.authorize_next(plan)
    reservation = journal.reservation_records()[0]
    assert reservation["billing_mode"] == "existing_subscription"
    assert reservation["reserved_cost_usd"] == 0.0

    execution = harness.record_execution(
        plan,
        status=TrialStatus.FAILED,
        started_at=NOW,
        duration_seconds=1.0,
        cost_usd=None,
    )
    journal.append(execution)
    row = journal.records()[0]
    assert row["status"] == TrialStatus.FAILED.value
    assert row["cost_usd"] is None
    assert row["cost_unavailable_reason"]


def test_subscription_reservation_requires_zero_cost_and_finite_runtime_caps(
    tmp_path: Path,
) -> None:
    journal = TrialJournal(tmp_path / "subscription.jsonl")
    harness = _harness(
        authorization=_authorization(
            cost=0.0,
            billing_mode="existing_subscription",
        ),
        reservation_journal=journal,
    )
    plan = next(
        trial for trial in _deterministic_plan(harness) if trial.arm == ConditionArm.A
    )
    with pytest.raises(PermissionError, match="subscription-only reservations"):
        journal.reserve_trial(
            trial_id=plan.trial_id,
            task_id=plan.task_id,
            condition_id="condition-a",
            arm="A",
            manifest_fingerprint=MANIFEST_HASH,
            authorization_fingerprint="a" * 64,
            approved_trial_count=1,
            approved_max_cost_usd=0.0,
            billing_mode="existing_subscription",
            execution_billing_boundary=(
                "existing subscription only; no paid API, no purchased credits, "
                "no automatic billing"
            ),
            resolved_model_version=MODEL_VERSION,
            reserved_cost_usd=0.01,
            reserved_runtime_seconds=10.0,
            approved_max_trial_runtime_seconds=10.0,
            approved_max_total_trial_runtime_seconds=20.0,
            approved_max_wall_clock_seconds=20.0,
            task_max_trials=3,
            task_max_total_tokens=300,
            task_max_cost_usd=0.5,
            condition_max_trials=18,
            condition_max_total_tokens=1800,
            condition_max_cost_usd=3.0,
            reserved_tokens=100,
        )


@pytest.mark.parametrize("auth_failure", ["environment_key", "api_key_login"])
def test_subscription_trial_rejects_paid_auth_before_reservation_or_client_run(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    auth_failure: str,
) -> None:
    task = _task(0)
    optimization_content = b'{"cases": [{"input": 1, "expected": 1}]}'
    task = task.model_copy(
        update={
            "optimization_dataset_ref": EvaluationDataRef(
                path="data/optimization-0.jsonl",
                sha256=hashlib.sha256(optimization_content).hexdigest(),
                score_policy="exact-v1",
            )
        }
    )
    manifest = _manifest(task_count=1).model_copy(update={"tasks": (task,)})
    journal = TrialJournal(tmp_path / "journal.jsonl")
    harness = EvaluationHarness(
        manifest,
        _conditions(),
        authorization=_authorization(cost=0.0, billing_mode="existing_subscription"),
        reservation_journal=journal,
    )
    plan = next(
        trial for trial in _deterministic_plan(harness) if trial.arm == ConditionArm.A
    )
    source = tmp_path / "task-source"
    (source / "data").mkdir(parents=True)
    (source / "data" / "optimization-0.jsonl").write_bytes(optimization_content)

    if auth_failure == "environment_key":
        monkeypatch.setenv("OPENAI_API_KEY", "test-only-secret")
    else:
        monkeypatch.delenv("OPENAI_API_KEY", raising=False)
        monkeypatch.delenv("CODEX_API_KEY", raising=False)

        def reject_api_key_login(*_args: object, **_kwargs: object) -> None:
            raise PermissionError("subscription-only execution requires ChatGPT auth")

        monkeypatch.setattr(
            "marginal_evaluation.harness.require_chatgpt_subscription_auth",
            reject_api_key_login,
        )

    with (
        patch("marginal_evaluation.harness.run_codex") as run_client,
        pytest.raises(PermissionError, match="subscription-only execution"),
    ):
        harness.run_agent_trial(
            plan,
            source_root=source,
            results_root=tmp_path / "artifacts",
            journal=journal,
            repository_root=Path.cwd(),
            client_version="test-client",
        )

    run_client.assert_not_called()
    assert journal.reservation_records() == ()


def test_isolation_failure_stops_before_reservation_or_client_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = _task(0)
    optimization_content = b'{"cases": [{"input": 1, "expected": 1}]}'
    task = task.model_copy(
        update={
            "optimization_dataset_ref": EvaluationDataRef(
                path="data/optimization-0.jsonl",
                sha256=hashlib.sha256(optimization_content).hexdigest(),
                score_policy="exact-v1",
            )
        }
    )
    manifest = _manifest(task_count=1).model_copy(update={"tasks": (task,)})
    journal = TrialJournal(tmp_path / "journal.jsonl")
    harness = EvaluationHarness(
        manifest,
        _conditions(),
        authorization=_authorization(trial_count=1, cost=0.5),
        reservation_journal=journal,
    )
    plan = next(
        trial for trial in _deterministic_plan(harness) if trial.arm == ConditionArm.A
    )
    source = tmp_path / "task-source"
    (source / "data").mkdir(parents=True)
    (source / "data" / "optimization-0.jsonl").write_bytes(optimization_content)
    codex_home = tmp_path / "codex-home"
    codex_home.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(codex_home))

    with (
        patch(
            "marginal_evaluation.harness.verify_mxc_deny_read",
            side_effect=PermissionError("MXC canary failed closed"),
        ) as canary,
        patch("marginal_evaluation.harness.run_codex") as run_client,
        pytest.raises(PermissionError, match="canary failed closed"),
    ):
        harness.run_agent_trial(
            plan,
            source_root=source,
            results_root=tmp_path / "artifacts",
            journal=journal,
            repository_root=Path.cwd(),
            client_version="test-client",
        )

    canary.assert_called_once()
    run_client.assert_not_called()
    assert journal.reservation_records() == ()


def test_subscription_quota_failure_is_retained_and_stops_next_reservation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    task = _task(0)
    optimization_content = b'{"cases": [{"input": 1, "expected": 1}]}'
    task = task.model_copy(
        update={
            "optimization_dataset_ref": EvaluationDataRef(
                path="data/optimization-0.jsonl",
                sha256=hashlib.sha256(optimization_content).hexdigest(),
                score_policy="exact-v1",
            )
        }
    )
    manifest = _manifest(task_count=1).model_copy(update={"tasks": (task,)})
    journal = TrialJournal(tmp_path / "journal.jsonl")
    auth = _authorization(cost=0.0, billing_mode="existing_subscription")
    harness = EvaluationHarness(
        manifest,
        _conditions(),
        authorization=auth,
        reservation_journal=journal,
    )
    plan, next_plan = [
        trial for trial in _deterministic_plan(harness) if trial.arm == ConditionArm.A
    ][:2]
    source = tmp_path / "task-source"
    (source / "data").mkdir(parents=True)
    (source / "data" / "optimization-0.jsonl").write_bytes(optimization_content)
    codex_home = tmp_path / "codex-home"
    codex_home.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    quota_run = CodexRun(
        returncode=1,
        timed_out=False,
        events=(
            {
                "type": "error",
                "error": {"code": "usage_limit_reached", "message": "diagnostic"},
            },
            {"type": "assistant.message", "text": "usage limit reached"},
        ),
        stdout_bytes=100,
        stderr="",
        input_tokens=None,
        output_tokens=None,
        resolved_model_version=MODEL_VERSION,
    )

    with (
        patch("marginal_evaluation.harness.require_chatgpt_subscription_auth"),
        patch(
            "marginal_evaluation.harness.verify_mxc_deny_read",
            return_value={"backend": "mxc", "canary": "denied"},
        ),
        patch("marginal_evaluation.harness.run_codex", return_value=quota_run),
    ):
        execution = harness.run_agent_trial(
            plan,
            source_root=source,
            results_root=tmp_path / "artifacts",
            journal=journal,
            repository_root=Path.cwd(),
            client_version="test-client",
        )

    assert execution.status == TrialStatus.FAILED
    rows = journal.records()
    assert len(rows) == 1
    assert rows[0]["terminal_stop_reason"] == "subscription_quota_exhausted"
    assert "subscription quota or usage limit" in rows[0]["failure_reason"]
    stop_rows = journal._stop_records()
    assert stop_rows[0]["reason"] == "subscription_quota_exhausted"
    assert stop_rows[0]["authorization_fingerprint"]

    with pytest.raises(PermissionError, match="terminally stopped"):
        harness.authorize_next(next_plan)


def test_quota_detection_uses_cli_diagnostics_not_agent_message_text() -> None:
    agent_message_only = CodexRun(
        returncode=1,
        timed_out=False,
        events=({"type": "assistant.message", "text": "usage limit reached"},),
        stdout_bytes=10,
        stderr="",
        input_tokens=None,
        output_tokens=None,
    )
    cli_stderr = CodexRun(
        returncode=1,
        timed_out=False,
        events=(),
        stdout_bytes=0,
        stderr="The subscription usage limit was reached",
        input_tokens=None,
        output_tokens=None,
    )
    assert not _subscription_quota_exhausted(agent_message_only)
    assert _subscription_quota_exhausted(cli_stderr)


def test_terminal_stop_in_failed_evidence_survives_stop_ledger_write_crash(
    tmp_path: Path,
) -> None:
    auth = _authorization(cost=0.0, billing_mode="existing_subscription")
    journal = TrialJournal(tmp_path / "trials.jsonl")
    harness = _harness(authorization=auth, reservation_journal=journal)
    plans = [
        trial for trial in _deterministic_plan(harness) if trial.arm == ConditionArm.A
    ][:2]
    harness.authorize_next(plans[0])
    failed = harness.record_execution(
        plans[0],
        status=TrialStatus.FAILED,
        started_at=NOW,
        duration_seconds=1.0,
        failure_reason="Codex subscription quota or usage limit was reached",
    )
    # This evidence record is durable before the separate stop ledger write.
    journal.append(
        failed,
        authorization_fingerprint=_authorization_fingerprint(auth),
        terminal_stop_reason="subscription_quota_exhausted",
    )
    evidence_row = journal.records()[0]
    assert evidence_row["auth_fingerprint"] == _authorization_fingerprint(auth)
    assert evidence_row["terminal_stop_reason"] == "subscription_quota_exhausted"
    assert not journal.stop_path.exists()
    with pytest.raises(PermissionError, match="terminally stopped"):
        harness.authorize_next(plans[1])


def test_model_reroute_stop_is_retained_and_blocks_following_trials(
    tmp_path: Path,
) -> None:
    auth = _authorization(cost=0.0, billing_mode="existing_subscription")
    journal = TrialJournal(tmp_path / "reroute-trials.jsonl")
    harness = _harness(authorization=auth, reservation_journal=journal)
    plans = [
        trial for trial in _deterministic_plan(harness) if trial.arm == ConditionArm.A
    ][:2]
    harness.authorize_next(plans[0])
    failed = harness.record_execution(
        plans[0],
        status=TrialStatus.FAILED,
        started_at=NOW,
        duration_seconds=1.0,
        failure_reason="Codex emitted a structured model reroute signal",
    )
    fingerprint = _authorization_fingerprint(auth)
    journal.append(
        failed,
        authorization_fingerprint=fingerprint,
        terminal_stop_reason="detected_model_reroute",
    )
    journal.stop_authorization(fingerprint, "detected_model_reroute")
    assert journal.records()[0]["terminal_stop_reason"] == "detected_model_reroute"
    assert journal._stop_records()[0]["reason"] == "detected_model_reroute"
    with pytest.raises(PermissionError, match="terminally stopped"):
        harness.authorize_next(plans[1])


def test_reservation_enforces_one_in_flight_and_fails_closed_after_crash(
    tmp_path: Path,
) -> None:
    journal_path = tmp_path / "trials.jsonl"
    journal = TrialJournal(journal_path)
    harness = _harness(
        authorization=_authorization(),
        reservation_journal=journal,
    )
    plans = [
        trial for trial in _deterministic_plan(harness) if trial.arm == ConditionArm.A
    ][:2]
    harness.authorize_next(plans[0])
    restarted = TrialJournal(journal_path)
    restarted_harness = _harness(
        authorization=_authorization(),
        reservation_journal=restarted,
    )
    with pytest.raises(PermissionError, match="earlier reserved trial is incomplete"):
        restarted_harness.authorize_next(plans[1])


def test_failed_trial_evidence_releases_serial_slot_but_not_failure(
    tmp_path: Path,
) -> None:
    journal = TrialJournal(tmp_path / "trials.jsonl")
    harness = _harness(
        authorization=_authorization(),
        reservation_journal=journal,
    )
    plans = [
        trial for trial in _deterministic_plan(harness) if trial.arm == ConditionArm.A
    ][:2]
    harness.authorize_next(plans[0])
    failed = harness.record_execution(
        plans[0],
        status=TrialStatus.FAILED,
        started_at=NOW,
        duration_seconds=2.0,
        failure_reason="retained expected failure",
    )
    journal.append(failed)
    harness.authorize_next(plans[1])
    rows = journal.records()
    assert len(rows) == 1
    assert rows[0]["status"] == TrialStatus.FAILED.value
    assert rows[0]["failure_reason"] == "retained expected failure"


def test_runtime_reservations_enforce_per_run_cumulative_and_wall_clock_caps(
    tmp_path: Path,
) -> None:
    import time

    journal = TrialJournal(tmp_path / "trials.jsonl")
    auth = _authorization(
        trial_count=36,
        max_trial_runtime_seconds=0.1,
        max_total_trial_runtime_seconds=0.15,
        max_wall_clock_seconds=10.0,
    )
    harness = _harness(authorization=auth, reservation_journal=journal)
    plan = next(
        trial for trial in _deterministic_plan(harness) if trial.arm == ConditionArm.A
    )
    harness.authorize_next(plan)
    reservations = journal.reservation_records()
    assert reservations[0]["reserved_runtime_seconds"] == 0.1

    second = next(
        trial
        for trial in _deterministic_plan(harness)
        if trial.arm == ConditionArm.A and trial.trial_id != plan.trial_id
    )
    complete = harness.record_execution(
        plan,
        status=TrialStatus.COMPLETED,
        started_at=NOW,
        duration_seconds=0.05,
    )
    journal.append(complete)
    recovered_harness = _harness(
        authorization=auth,
        reservation_journal=TrialJournal(tmp_path / "trials.jsonl"),
    )
    # A prior reservation is charged at its full deadline even when it finished
    # early, so the next maximum-length run cannot exceed the cumulative cap.
    with pytest.raises(PermissionError, match="cumulative host authorization"):
        recovered_harness.authorize_next(second)

    wall_journal = TrialJournal(tmp_path / "wall-clock.jsonl")
    wall_auth = _authorization(
        trial_count=36,
        max_trial_runtime_seconds=0.1,
        max_total_trial_runtime_seconds=10.0,
        max_wall_clock_seconds=0.15,
    )
    wall_harness = _harness(
        authorization=wall_auth,
        reservation_journal=wall_journal,
    )
    wall_plans = [
        trial
        for trial in _deterministic_plan(wall_harness)
        if trial.arm == ConditionArm.A
    ][:2]
    wall_harness.authorize_next(wall_plans[0])
    wall_done = wall_harness.record_execution(
        wall_plans[0],
        status=TrialStatus.COMPLETED,
        started_at=NOW,
        duration_seconds=0.02,
    )
    wall_journal.append(wall_done)
    time.sleep(0.06)
    with pytest.raises(PermissionError, match="wall-clock authorization"):
        wall_harness.authorize_next(wall_plans[1])


def test_wall_clock_rollback_fails_closed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from datetime import timedelta

    from marginal_evaluation import persistence

    original = datetime(2030, 1, 1, tzinfo=UTC)

    class FakeDateTime:
        @classmethod
        def now(cls, tz: object = None) -> datetime:
            return original if tz is not None else original.replace(tzinfo=None)

    journal = TrialJournal(tmp_path / "trials.jsonl")
    harness = _harness(
        authorization=_authorization(
            max_trial_runtime_seconds=1.0,
            max_total_trial_runtime_seconds=10.0,
            max_wall_clock_seconds=20.0,
        ),
        reservation_journal=journal,
    )
    plans = [
        trial for trial in _deterministic_plan(harness) if trial.arm == ConditionArm.A
    ][:2]
    monkeypatch.setattr(persistence, "datetime", FakeDateTime)
    harness.authorize_next(plans[0])
    done = harness.record_execution(
        plans[0], status=TrialStatus.COMPLETED, started_at=NOW, duration_seconds=0.1
    )
    journal.append(done)

    class BackwardsDateTime:
        @classmethod
        def now(cls, tz: object = None) -> datetime:
            value = original - timedelta(seconds=1)
            return value if tz is not None else value.replace(tzinfo=None)

    monkeypatch.setattr(persistence, "datetime", BackwardsDateTime)
    with pytest.raises(PermissionError, match="wall clock moved backwards"):
        harness.authorize_next(plans[1])


def test_record_execution_marks_trial_over_authorized_runtime_timed_out() -> None:
    harness = _harness(authorization=_authorization(max_trial_runtime_seconds=1.0))
    plan = next(
        trial for trial in _deterministic_plan(harness) if trial.arm == ConditionArm.A
    )
    execution = harness.record_execution(
        plan,
        status=TrialStatus.COMPLETED,
        started_at=NOW,
        duration_seconds=1.01,
    )
    assert execution.status == TrialStatus.TIMED_OUT
    assert execution.failure_reason == "trial exceeded its authorized wall-clock budget"


def test_empty_completed_history_cannot_replay_durable_trial_reservation(
    tmp_path: Path,
) -> None:
    journal = TrialJournal(tmp_path / "trials.jsonl")
    harness = _harness(
        authorization=_authorization(trial_count=1, cost=0.5),
        reservation_journal=journal,
    )
    plans = _deterministic_plan(harness)
    paid = next(trial for trial in plans if trial.arm == ConditionArm.A)
    next_paid = next(
        trial
        for trial in plans
        if trial.arm == ConditionArm.A and trial.trial_id != paid.trial_id
    )
    harness.authorize_next(paid)
    failed = harness.record_execution(
        paid,
        status=TrialStatus.FAILED,
        started_at=NOW,
        duration_seconds=1.0,
        failure_reason="retained before replay rejection",
    )
    journal.append(failed)
    with pytest.raises(
        PermissionError, match="reserved trials exceed host authorization"
    ):
        # There is deliberately no caller-provided completed-history argument.
        harness.authorize_next(next_paid)


def test_repeated_reservation_of_same_trial_is_rejected(tmp_path: Path) -> None:
    journal = TrialJournal(tmp_path / "trials.jsonl")
    harness = _harness(authorization=_authorization(), reservation_journal=journal)
    plan = next(
        trial for trial in _deterministic_plan(harness) if trial.arm == ConditionArm.A
    )
    harness.authorize_next(plan)

    with pytest.raises(PermissionError, match="already has a durable reservation"):
        harness.authorize_next(plan)


def test_concurrent_reservations_cannot_exceed_authorized_trial_count(
    tmp_path: Path,
) -> None:
    from concurrent.futures import ThreadPoolExecutor

    journal = TrialJournal(tmp_path / "trials.jsonl")
    harness = _harness(
        authorization=_authorization(trial_count=1, cost=0.5),
        reservation_journal=journal,
    )
    plans = [
        trial for trial in _deterministic_plan(harness) if trial.arm == ConditionArm.A
    ][:2]

    def reserve(plan: PlannedTrial) -> str:
        try:
            harness.authorize_next(plan)
        except PermissionError:
            return "rejected"
        return "reserved"

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = tuple(pool.map(reserve, plans))

    assert outcomes.count("reserved") == 1
    assert outcomes.count("rejected") == 1
    assert len(journal.reservation_records()) == 1


def test_journal_appends_failed_evidence_deduplicates_and_verifies_integrity(
    tmp_path: Path,
) -> None:
    harness = _harness(authorization=_authorization())
    plan = _deterministic_plan(harness)[0]
    execution = harness.record_execution(
        plan,
        status=TrialStatus.FAILED,
        started_at=NOW,
        duration_seconds=2.25,
        input_tokens=None,
        output_tokens=None,
        cost_usd=None,
        failure_reason="mocked trial failure retained as evidence",
    )
    journal_path = tmp_path / "trials.jsonl"
    journal = TrialJournal(journal_path)
    fingerprint = journal.append(
        execution,
        trace_events=(
            {"type": "error", "message": "fixture failure"},
            {
                "type": "message",
                "text": "api_key=topsecret sk-12345678901234567890",
                "access_token": "never-show",
            },
        ),
        artifacts={"candidate.py": "a" * 64},
        provenance={"fixture": "test-only"},
    )

    rows = journal.records()
    assert len(rows) == 1
    row = rows[0]
    assert row["status"] == TrialStatus.FAILED.value
    assert row["failure_reason"] == "mocked trial failure retained as evidence"
    assert row["input_tokens"] is None
    assert row["output_tokens"] is None
    assert row["cost_usd"] is None
    assert row["input_tokens_unavailable_reason"]
    assert row["output_tokens_unavailable_reason"]
    assert row["cost_unavailable_reason"]
    assert row["trace_events"] == [
        {"type": "error", "message": "fixture failure"},
        {
            "type": "message",
            "text": "api_key=[REDACTED] [REDACTED]",
            "access_token": "[REDACTED]",
        },
    ]
    assert row["artifacts"] == {"candidate.py": "a" * 64}
    assert row["provenance"] == {"fixture": "test-only"}
    assert json_fingerprint_from_line(journal_path.read_bytes()) == fingerprint
    with pytest.raises(ValueError, match="append-only"):
        journal.append(execution)
    with pytest.raises(ValueError, match="append-only"):
        TrialJournal(journal_path).append(execution)

    line = journal_path.read_text(encoding="utf-8")
    journal_path.write_text(
        line.replace("fixture failure", "changed failure"), encoding="utf-8"
    )
    with pytest.raises(ValueError, match="integrity validation"):
        TrialJournal(journal_path)


@pytest.mark.parametrize(
    ("reported_version", "expected_status"),
    [
        (MODEL_VERSION, TrialStatus.COMPLETED),
        ("different-model-version", TrialStatus.FAILED),
    ],
)
def test_authorized_agent_trial_uses_mock_client_and_persists_provenance(
    tmp_path: Path,
    reported_version: str,
    expected_status: TrialStatus,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    task = _task(0)
    optimization_content = b'{"cases": [{"input": 1, "expected": 1}]}'
    task = task.model_copy(
        update={
            "optimization_dataset_ref": EvaluationDataRef(
                path="data/optimization-0.jsonl",
                sha256=hashlib.sha256(optimization_content).hexdigest(),
                score_policy="exact-v1",
            )
        }
    )
    manifest = _manifest(task_count=1).model_copy(update={"tasks": (task,)})
    journal = TrialJournal(tmp_path / "journal.jsonl")
    harness = EvaluationHarness(
        manifest,
        _conditions(),
        authorization=_authorization(trial_count=1, cost=0.5),
        reservation_journal=journal,
    )
    plan = next(
        trial for trial in _deterministic_plan(harness) if trial.arm == ConditionArm.A
    )
    source = tmp_path / "task-source"
    (source / "data").mkdir(parents=True)
    (source / "data" / "optimization-0.jsonl").write_bytes(optimization_content)
    codex_home = tmp_path / "codex-home"
    codex_home.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    codex_run = CodexRun(
        returncode=0,
        timed_out=False,
        events=({"type": "turn.completed", "text": "done"},),
        stdout_bytes=30,
        stderr="",
        input_tokens=20,
        output_tokens=10,
        resolved_model_version=reported_version,
    )

    with (
        patch(
            "marginal_evaluation.harness.verify_mxc_deny_read",
            return_value={"backend": "mxc", "canary": "denied"},
        ),
        patch(
            "marginal_evaluation.harness.run_codex", return_value=codex_run
        ) as mocked,
    ):
        execution = harness.run_agent_trial(
            plan,
            source_root=source,
            results_root=tmp_path / "artifacts",
            journal=journal,
            repository_root=Path.cwd(),
            client_version="mock-client-1",
        )

    mocked.assert_called_once()
    effective_budget = mocked.call_args.args[3]
    assert (
        effective_budget.max_runtime_seconds
        <= harness.authorization.approved_max_trial_runtime_seconds
    )
    assert execution.status == expected_status
    if reported_version != MODEL_VERSION:
        assert "differs from the host-authorized version" in execution.failure_reason
    assert execution.input_tokens == 20
    assert execution.output_tokens == 10
    assert execution.cost_usd is None
    rows = journal.records()
    assert len(rows) == 1
    provenance = rows[0]["provenance"]
    assert provenance["repository_revision"]
    assert provenance["model_name"] == "test-model"
    assert provenance["resolved_model_version"] == reported_version
    assert provenance["authorized_model_version"] == MODEL_VERSION
    assert provenance["resolved_model_version_source"] == "codex_jsonl"
    assert provenance["client_version"] == "mock-client-1"
    assert provenance["manifest_fingerprint"] == MANIFEST_HASH
    assert rows[0]["trace_events"] == [{"type": "turn.completed", "text": "done"}]
    assert rows[0]["artifact_root"] == str(
        (tmp_path / "artifacts" / str(plan.trial_id)).resolve()
    )
    artifact_path = Path(rows[0]["artifact_root"]) / "src" / "app.py"
    assert (
        rows[0]["artifacts"]["src/app.py"]
        == hashlib.sha256(artifact_path.read_bytes()).hexdigest()
    )
    assert len(journal.reservation_records()) == 1


def json_fingerprint_from_line(line: bytes) -> str:
    record = json.loads(line)
    fingerprint = record.pop("record_fingerprint", None)
    assert isinstance(fingerprint, str)
    assert canonical_fingerprint(record) == fingerprint
    return fingerprint
