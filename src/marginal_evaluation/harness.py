"""Deterministic planning and explicit authorization gates for M10 trials."""

from __future__ import annotations

import hashlib
import random
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

from marginal_evaluation.codex import CodexRun, run_codex
from marginal_evaluation.conditions import task_order, trial_prompt, validate_conditions
from marginal_evaluation.persistence import TrialJournal
from marginal_evaluation.provenance import (
    canonical_fingerprint,
    environment_fingerprint,
    file_sha256,
    repository_revision,
)
from marginal_evaluation.v1 import (
    ConditionArm,
    EvaluationManifest,
    ExperimentalCondition,
    TrialStatus,
)


@dataclass(frozen=True, slots=True)
class PlannedTrial:
    trial_id: UUID
    task_id: UUID
    condition_id: str
    arm: ConditionArm
    seed: int
    pair_key: str
    order_index: int


@dataclass(frozen=True, slots=True)
class ExperimentAuthorization:
    """Host-recorded approval for one exact manifest and bounded trial plan."""

    manifest_fingerprint: str
    approved_trial_count: int
    approved_max_cost_usd: float
    approver: str
    authorized_at: datetime

    def __post_init__(self) -> None:
        if self.approved_trial_count <= 0 or self.approved_max_cost_usd <= 0:
            raise ValueError(
                "authorization must provide positive trial and cost limits"
            )
        if not self.approver.strip():
            raise ValueError("authorization must name the approving host")
        if (
            self.authorized_at.tzinfo is None
            or self.authorized_at.utcoffset() != UTC.utcoffset(None)
        ):
            raise ValueError("authorization timestamp must be UTC")


@dataclass(frozen=True, slots=True)
class TrialExecution:
    plan: PlannedTrial
    status: TrialStatus
    started_at: datetime
    duration_seconds: float
    input_tokens: int | None = None
    output_tokens: int | None = None
    cost_usd: float | None = None
    input_tokens_unavailable_reason: str | None = None
    output_tokens_unavailable_reason: str | None = None
    cost_unavailable_reason: str | None = None
    failure_reason: str | None = None


class EvaluationHarness:
    """Build matched schedules and reject plans outside host authorization."""

    def __init__(
        self,
        manifest: EvaluationManifest,
        conditions: tuple[ExperimentalCondition, ...],
        *,
        authorization: ExperimentAuthorization | None = None,
    ) -> None:
        validate_conditions(conditions)
        self.manifest = manifest
        self.conditions = conditions
        self.authorization = authorization
        if (
            authorization is not None
            and authorization.manifest_fingerprint != manifest.manifest_fingerprint
        ):
            raise ValueError("authorization is for a different evaluation manifest")

    def plan(
        self, *, repetitions: int, randomization_seed: int
    ) -> tuple[PlannedTrial, ...]:
        if repetitions <= 0:
            raise ValueError("repetitions must be positive")
        condition_by_arm = {condition.arm: condition for condition in self.conditions}
        trials: list[PlannedTrial] = []
        order_index = 0
        for task in self.manifest.tasks:
            arm_rng = random.Random(f"{task.task_id}:{randomization_seed}")
            for repetition in range(repetitions):
                arm_order = list(task_order(task, seed=randomization_seed + repetition))
                arm_rng.shuffle(arm_order)
                pair_key = f"{task.task_id}:{repetition}"
                trial_seed = random.Random(
                    pair_key + f":{randomization_seed}"
                ).randrange(0, 2**32)
                for arm in arm_order:
                    condition = condition_by_arm[arm]
                    trials.append(
                        PlannedTrial(
                            trial_id=uuid4(),
                            task_id=task.task_id,
                            condition_id=condition.condition_id,
                            arm=arm,
                            seed=trial_seed,
                            pair_key=pair_key,
                            order_index=order_index,
                        )
                    )
                    order_index += 1
        return tuple(trials)

    def authorize_plan(self, trials: tuple[PlannedTrial, ...]) -> None:
        authorization = self.authorization
        if authorization is None:
            raise PermissionError(
                "host authorization is required before agent execution"
            )
        condition_by_id = {
            condition.condition_id: condition for condition in self.conditions
        }
        model_trials = [
            trial
            for trial in trials
            if condition_by_id[trial.condition_id].agent.agent_kind == "model_agent"
        ]
        if len(model_trials) > authorization.approved_trial_count:
            raise PermissionError("planned trial count exceeds host authorization")
        condition_trial_counts: dict[str, int] = {}
        condition_total_tokens: dict[str, int] = {}
        for trial in trials:
            condition = condition_by_id[trial.condition_id]
            condition_trial_counts[condition.condition_id] = (
                condition_trial_counts.get(condition.condition_id, 0) + 1
            )
            condition_total_tokens[condition.condition_id] = (
                condition_total_tokens.get(condition.condition_id, 0)
                + condition.budget.max_tokens_per_trial
            )
        for condition_id, count in condition_trial_counts.items():
            budget = condition_by_id[condition_id].budget
            if count > budget.max_trials:
                raise PermissionError("trial count exceeds the condition budget")
            if condition_total_tokens[condition_id] > budget.max_total_tokens:
                raise PermissionError("configured tokens exceed the condition budget")
        per_task_arm_counts: dict[tuple[UUID, ConditionArm], int] = {}
        for trial in trials:
            key = (trial.task_id, trial.arm)
            per_task_arm_counts[key] = per_task_arm_counts.get(key, 0) + 1
        task_by_id = {task.task_id: task for task in self.manifest.tasks}
        for (task_id, _arm), count in per_task_arm_counts.items():
            if count > task_by_id[task_id].budget.max_trials:
                raise PermissionError(
                    "trial plan exceeds the task's configured trial budget"
                )
        estimated_cost = 0.0
        for condition in self.conditions:
            if condition.agent.agent_kind != "model_agent":
                continue
            planned_for_condition = [
                trial
                for trial in trials
                if trial.condition_id == condition.condition_id
            ]
            condition_estimated_cost = 0.0
            for task in self.manifest.tasks:
                count = sum(t.task_id == task.task_id for t in planned_for_condition)
                if count:
                    condition_estimated_cost += task.budget.max_cost_usd
            if condition_estimated_cost > condition.budget.max_cost_usd:
                raise PermissionError(
                    "configured task costs exceed the condition budget"
                )
            estimated_cost += condition_estimated_cost
            if estimated_cost > authorization.approved_max_cost_usd:
                raise PermissionError(
                    "worst-case configured task cost exceeds host authorization"
                )

    def authorize_next(
        self, plan: PlannedTrial, completed: tuple[TrialExecution, ...] = ()
    ) -> None:
        """Reserve one run; stop if telemetry cannot enforce remaining limits."""
        self.authorize_plan((plan,))
        condition_by_id = {
            condition.condition_id: condition for condition in self.conditions
        }
        condition = condition_by_id[plan.condition_id]
        completed_model_trials = sum(
            1
            for execution in completed
            if condition_by_id.get(execution.plan.condition_id) is not None
            and condition_by_id[execution.plan.condition_id].agent.agent_kind
            == "model_agent"
        )
        is_model_trial = condition.agent.agent_kind == "model_agent"
        if (
            self.authorization is None
            or completed_model_trials + int(is_model_trial)
            > self.authorization.approved_trial_count
        ):
            raise PermissionError("trial count exceeds host authorization")
        if not is_model_trial:
            return
        total_cost = 0.0
        total_tokens: dict[str, int] = {}
        task_tokens: dict[tuple[UUID, ConditionArm], int] = {}
        task_cost: dict[tuple[UUID, ConditionArm], float] = {}
        condition_cost: dict[str, float] = {}
        condition_trials: dict[str, int] = {}
        for execution in completed:
            prior_condition = condition_by_id[execution.plan.condition_id]
            if prior_condition.agent.agent_kind != "model_agent":
                continue
            if execution.cost_usd is None:
                raise PermissionError(
                    "cannot safely continue paid trials because prior billing usage is unavailable"
                )
            if execution.input_tokens is None or execution.output_tokens is None:
                raise PermissionError(
                    "cannot safely continue trials because prior token usage is unavailable"
                )
            total_cost += execution.cost_usd
            condition_trials[prior_condition.condition_id] = (
                condition_trials.get(prior_condition.condition_id, 0) + 1
            )
            total_tokens[prior_condition.condition_id] = (
                total_tokens.get(prior_condition.condition_id, 0)
                + execution.input_tokens
                + execution.output_tokens
            )
            task_key = (execution.plan.task_id, execution.plan.arm)
            task_tokens[task_key] = (
                task_tokens.get(task_key, 0)
                + execution.input_tokens
                + execution.output_tokens
            )
            task_cost[task_key] = task_cost.get(task_key, 0.0) + execution.cost_usd
            condition_cost[prior_condition.condition_id] = (
                condition_cost.get(prior_condition.condition_id, 0.0)
                + execution.cost_usd
            )
        task = next(
            item for item in self.manifest.tasks if item.task_id == plan.task_id
        )
        same_task_prior = [
            execution
            for execution in completed
            if execution.plan.task_id == plan.task_id and execution.plan.arm == plan.arm
        ]
        if len(same_task_prior) >= task.budget.max_trials:
            raise PermissionError("task trial count exceeds its configured budget")
        task_key = (plan.task_id, plan.arm)
        trial_token_cap = min(
            task.budget.max_tokens_per_trial,
            condition.budget.max_tokens_per_trial,
        )
        if (
            task_tokens.get(task_key, 0) + trial_token_cap
            > task.budget.max_total_tokens
        ):
            raise PermissionError("task token usage exceeds its aggregate budget")
        if (
            task_cost.get(task_key, 0.0)
            + task.budget.max_cost_usd / task.budget.max_trials
            > task.budget.max_cost_usd
        ):
            raise PermissionError("task cost budget has been exhausted")
        if (
            condition_trials.get(condition.condition_id, 0)
            >= condition.budget.max_trials
        ):
            raise PermissionError("condition trial count exceeds its aggregate budget")
        if (
            total_tokens.get(condition.condition_id, 0) + trial_token_cap
            > condition.budget.max_total_tokens
        ):
            raise PermissionError("condition token usage exceeds its aggregate budget")
        estimated_trial_cost = min(
            task.budget.max_cost_usd / task.budget.max_trials,
            condition.budget.max_cost_usd / max(condition.budget.max_trials, 1),
        )
        if (
            task_cost.get(task_key, 0.0) + estimated_trial_cost
            > task.budget.max_cost_usd
        ):
            raise PermissionError("task cost usage exceeds its aggregate budget")
        if (
            condition_cost.get(condition.condition_id, 0.0) + estimated_trial_cost
            > condition.budget.max_cost_usd
        ):
            raise PermissionError("condition cost usage exceeds its aggregate budget")
        if total_cost + estimated_trial_cost > self.authorization.approved_max_cost_usd:
            raise PermissionError(
                "worst-case remaining trial cost exceeds host authorization"
            )

    def record_execution(
        self,
        plan: PlannedTrial,
        *,
        status: TrialStatus,
        started_at: datetime,
        duration_seconds: float,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        cost_usd: float | None = None,
        input_tokens_unavailable_reason: str | None = None,
        output_tokens_unavailable_reason: str | None = None,
        cost_unavailable_reason: str | None = None,
        failure_reason: str | None = None,
    ) -> TrialExecution:
        """Validate and retain one outcome, including failed and cancelled runs."""
        if started_at.tzinfo is None or started_at.utcoffset() != UTC.utcoffset(None):
            raise ValueError("trial start timestamp must be UTC")
        if (
            duration_seconds < 0
            or (cost_usd is not None and cost_usd < 0)
            or (input_tokens is not None and input_tokens < 0)
            or (output_tokens is not None and output_tokens < 0)
        ):
            raise ValueError("trial measurements cannot be negative")
        if input_tokens is None:
            input_tokens_unavailable_reason = (
                input_tokens_unavailable_reason
                or "Codex did not report reliable input token usage"
            )
        if output_tokens is None:
            output_tokens_unavailable_reason = (
                output_tokens_unavailable_reason
                or "Codex did not report reliable output token usage"
            )
        if cost_usd is None:
            cost_unavailable_reason = (
                cost_unavailable_reason or "provider billing telemetry is unavailable"
            )
        task = next(
            (item for item in self.manifest.tasks if item.task_id == plan.task_id), None
        )
        if task is None:
            raise ValueError("trial task is not part of this evaluation manifest")
        condition = next(
            (
                item
                for item in self.conditions
                if item.condition_id == plan.condition_id
            ),
            None,
        )
        if condition is None or condition.arm != plan.arm:
            raise ValueError("trial condition does not match its configured arm")
        if duration_seconds > task.budget.max_runtime_seconds:
            status = TrialStatus.TIMED_OUT
            failure_reason = (
                failure_reason or "trial exceeded its task wall-clock budget"
            )
        if cost_usd is not None and cost_usd > task.budget.max_cost_usd:
            failure_reason = (
                failure_reason or "trial exceeded its task's aggregate cost budget"
            )
            status = TrialStatus.FAILED
        if (
            input_tokens is not None
            and output_tokens is not None
            and input_tokens + output_tokens
            > min(
                task.budget.max_tokens_per_trial, condition.budget.max_tokens_per_trial
            )
        ):
            failure_reason = (
                failure_reason or "trial exceeded its configured token budget"
            )
            status = TrialStatus.FAILED
        return TrialExecution(
            plan=plan,
            status=status,
            started_at=started_at.astimezone(UTC),
            duration_seconds=duration_seconds,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            cost_usd=cost_usd,
            input_tokens_unavailable_reason=input_tokens_unavailable_reason,
            output_tokens_unavailable_reason=output_tokens_unavailable_reason,
            cost_unavailable_reason=cost_unavailable_reason,
            failure_reason=failure_reason,
        )

    def run_agent_trial(
        self,
        plan: PlannedTrial,
        *,
        completed: tuple[TrialExecution, ...],
        source_root: Path,
        results_root: Path,
        journal: TrialJournal,
        repository_root: Path,
        client_version: str,
        codex_executable: str = "codex",
        reasoning_effort: str = "medium",
        marginal_mcp: dict[str, object] | None = None,
        marginal_skill: Path | None = None,
        marginal_skill_sha256: str | None = None,
    ) -> TrialExecution:
        """Run one explicitly authorized model trial and persist every outcome.

        This produces candidate artifacts only; it never executes the generated
        candidate. Any later candidate execution remains subject to separate
        host review and approval.
        """
        from marginal_evaluation.workspace import TrialWorkspace

        self.authorize_next(plan, completed)
        condition = next(
            (
                item
                for item in self.conditions
                if item.condition_id == plan.condition_id
            ),
            None,
        )
        task = next(
            (item for item in self.manifest.tasks if item.task_id == plan.task_id), None
        )
        if condition is None or task is None or condition.arm == ConditionArm.C:
            raise ValueError(
                "trial must reference a configured A or B condition and manifest task"
            )
        if condition.arm == ConditionArm.B and marginal_skill is None:
            raise ValueError("Condition B requires the reviewed Marginal skill file")
        if condition.arm == ConditionArm.B and marginal_skill_sha256 is None:
            raise ValueError(
                "Condition B requires the host-pinned Marginal skill fingerprint"
            )
        if condition.arm == ConditionArm.A and marginal_skill is not None:
            raise ValueError("Condition A must not receive the Marginal skill")

        started_at = datetime.now(UTC)
        start_monotonic = time.monotonic()
        duration = 0.0
        codex_run: CodexRun | None = None
        failure_reason: str | None = None
        status = TrialStatus.FAILED
        artifact_hashes: dict[str, str] = {}
        skill_hash: str | None = None
        workspace: TrialWorkspace | None = None
        task_prompt = trial_prompt(task, condition.arm)
        env_fingerprint, env_details = environment_fingerprint()
        repository_commit = repository_revision(repository_root)
        if marginal_skill is not None and marginal_skill_sha256 is not None:
            skill_hash = file_sha256(marginal_skill)
            if skill_hash != marginal_skill_sha256.lower().removeprefix("sha256:"):
                raise ValueError("host-pinned Marginal skill fingerprint mismatch")
        provenance: dict[str, Any] = {
            "repository_revision": repository_commit,
            "task_fingerprint": task.provenance.task_fingerprint,
            "manifest_fingerprint": self.manifest.manifest_fingerprint,
            "environment_fingerprint": env_fingerprint,
            "environment": env_details,
            "model_name": condition.agent.model_name,
            "system_prompt_fingerprint": condition.agent.system_prompt_fingerprint,
            "client_version": client_version,
            "reasoning_effort": reasoning_effort,
            "random_seed": plan.seed,
            "order_index": plan.order_index,
            "prompt_fingerprint": hashlib.sha256(
                task_prompt.encode("utf-8")
            ).hexdigest(),
            "condition_settings_fingerprint": canonical_fingerprint(
                condition.agent.settings
            ),
            "marginal_mcp_fingerprint": canonical_fingerprint(marginal_mcp)
            if marginal_mcp
            else None,
            "marginal_skill_sha256": skill_hash,
        }
        try:
            workspace = TrialWorkspace.prepare(task, source_root)
            if marginal_skill is not None:
                assert skill_hash is not None
                workspace.install_skill(marginal_skill, expected_sha256=skill_hash)
            codex_run = run_codex(
                condition,
                workspace.path,
                task_prompt,
                task.budget,
                executable=codex_executable,
                reasoning_effort=reasoning_effort,
                marginal_mcp=marginal_mcp,
                skill_installed=skill_hash is not None,
            )
            status = (
                TrialStatus.TIMED_OUT
                if codex_run.timed_out
                else TrialStatus.FAILED
                if codex_run.token_budget_exceeded
                else TrialStatus.COMPLETED
                if codex_run.returncode == 0
                else TrialStatus.FAILED
            )
            failure_reason = codex_run.stderr or (
                "Codex exited unsuccessfully" if status == TrialStatus.FAILED else None
            )
            if codex_run.token_budget_exceeded:
                failure_reason = "Codex trial exceeded its configured token budget"
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            failure_reason = f"{type(exc).__name__}: {exc}"[:2000]
        finally:
            duration = max(duration, time.monotonic() - start_monotonic)
        if workspace is not None:
            try:
                artifact_hashes = workspace.preserve_candidate(
                    results_root / str(plan.trial_id)
                )
            except (OSError, RuntimeError, TypeError, ValueError) as exc:
                failure_reason = (
                    failure_reason or ""
                ) + f"\nArtifact preservation failed: {type(exc).__name__}: {exc}"
                status = TrialStatus.FAILED
            finally:
                workspace.close()
        execution = self.record_execution(
            plan,
            status=status,
            started_at=started_at,
            duration_seconds=duration,
            input_tokens=codex_run.input_tokens if codex_run is not None else None,
            output_tokens=codex_run.output_tokens if codex_run is not None else None,
            cost_usd=None,
            cost_unavailable_reason="Codex CLI did not provide reliable provider billing telemetry",
            failure_reason=failure_reason,
        )
        journal.append(
            execution,
            trace_events=codex_run.events if codex_run is not None else (),
            artifacts=artifact_hashes,
            provenance=provenance,
        )
        return execution


def host_authorization(
    manifest_fingerprint: str,
    *,
    trial_count: int,
    max_cost_usd: float,
    approver: str,
) -> ExperimentAuthorization:
    """Create a host-side authorization record after an explicit human decision."""
    return ExperimentAuthorization(
        manifest_fingerprint=manifest_fingerprint,
        approved_trial_count=trial_count,
        approved_max_cost_usd=max_cost_usd,
        approver=approver,
        authorized_at=datetime.now(UTC),
    )
