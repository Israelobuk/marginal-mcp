"""Deterministic planning and explicit authorization gates for M10 trials."""

from __future__ import annotations

import hashlib
import math
import random
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4

from marginal_evaluation.codex import (
    CodexRun,
    require_chatgpt_subscription_auth,
    run_codex,
)
from marginal_evaluation.conditions import task_order, trial_prompt, validate_conditions
from marginal_evaluation.isolation import (
    evaluation_protected_paths,
    temporary_m10_permission_profile,
    verify_mxc_deny_read,
)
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
    execution_billing_boundary: str
    approver: str
    authorized_at: datetime
    billing_mode: Literal["paid_api", "existing_subscription"] = "paid_api"
    approved_max_trial_runtime_seconds: float = 600.0
    approved_max_total_trial_runtime_seconds: float = 21_600.0
    approved_max_wall_clock_seconds: float = 28_800.0
    resolved_model_version: str | None = None

    def __post_init__(self) -> None:
        if self.billing_mode not in {"paid_api", "existing_subscription"}:
            raise ValueError("authorization has an unknown billing mode")
        if self.approved_trial_count <= 0:
            raise ValueError("authorization must provide a positive trial limit")
        if not math.isfinite(self.approved_max_cost_usd):
            raise ValueError("authorization cost limit must be finite")
        if self.billing_mode == "paid_api" and self.approved_max_cost_usd <= 0:
            raise ValueError(
                "paid API authorization must provide a positive cost limit"
            )
        if self.billing_mode == "existing_subscription":
            if self.approved_max_cost_usd != 0:
                raise ValueError(
                    "existing subscription authorization must have a zero additional-spend limit"
                )
            if "subscription" not in self.execution_billing_boundary.lower():
                raise ValueError(
                    "existing subscription authorization must name its subscription boundary"
                )
            boundary = self.execution_billing_boundary.casefold()
            for exclusion in (
                "no paid api",
                "no purchased credits",
                "no automatic billing",
            ):
                if exclusion not in boundary:
                    raise ValueError(
                        "subscription-only authorization must explicitly exclude "
                        "paid API, purchased credits, and automatic billing"
                    )
        runtime_limits = (
            self.approved_max_trial_runtime_seconds,
            self.approved_max_total_trial_runtime_seconds,
            self.approved_max_wall_clock_seconds,
        )
        if any(not math.isfinite(value) or value <= 0 for value in runtime_limits):
            raise ValueError("authorization runtime limits must be finite and positive")
        if (
            self.approved_max_trial_runtime_seconds
            > self.approved_max_total_trial_runtime_seconds
            or self.approved_max_trial_runtime_seconds
            > self.approved_max_wall_clock_seconds
        ):
            raise ValueError("runtime limits cannot support one maximum-length trial")
        if not self.execution_billing_boundary.strip():
            raise ValueError(
                "authorization must name an explicit execution and billing boundary"
            )
        if not self.approver.strip():
            raise ValueError("authorization must name the approving host")
        if (
            self.authorized_at.tzinfo is None
            or self.authorized_at.utcoffset() != UTC.utcoffset(None)
        ):
            raise ValueError("authorization timestamp must be UTC")
        if (
            self.resolved_model_version is None
            or not self.resolved_model_version.strip()
            or len(self.resolved_model_version) > 200
        ):
            raise ValueError("authorization requires an exact resolved model version")


def _authorization_fingerprint(authorization: ExperimentAuthorization) -> str:
    return canonical_fingerprint(
        {
            "manifest_fingerprint": authorization.manifest_fingerprint,
            "approved_trial_count": authorization.approved_trial_count,
            "approved_max_cost_usd": authorization.approved_max_cost_usd,
            "execution_billing_boundary": authorization.execution_billing_boundary,
            "approver": authorization.approver,
            "authorized_at": authorization.authorized_at.isoformat(),
            "billing_mode": authorization.billing_mode,
            "approved_max_trial_runtime_seconds": authorization.approved_max_trial_runtime_seconds,
            "approved_max_total_trial_runtime_seconds": authorization.approved_max_total_trial_runtime_seconds,
            "approved_max_wall_clock_seconds": authorization.approved_max_wall_clock_seconds,
            "resolved_model_version": authorization.resolved_model_version,
        }
    )


_SUBSCRIPTION_LIMIT_CODES = {
    "insufficient_quota",
    "quota_exceeded",
    "rate_limit_exceeded",
    "usage_limit_reached",
    "billing_hard_limit_reached",
}
_SUBSCRIPTION_LIMIT_STDERR = re.compile(
    r"\b(?:rate[ _-]?limit(?:[ _-]?(?:exceeded|reached))?|"
    r"quota(?:[ _-]?(?:exceeded|reached))?|"
    r"usage[ _-]?limit(?:[ _-]?(?:exceeded|reached))?|"
    r"subscription[ _-]?(?:quota|usage|limit)|"
    r"billing[ _-]?(?:quota|limit)|http\s*429)\b",
    re.IGNORECASE,
)


def _subscription_quota_exhausted(run: CodexRun) -> bool:
    """Inspect client diagnostics only; never infer quota from agent messages."""
    if run.client_error and run.client_error.casefold() in _SUBSCRIPTION_LIMIT_CODES:
        return True
    for event in run.events:
        event_type = event.get("type")
        if not isinstance(event_type, str) or event_type.casefold() not in {
            "error",
            "turn.failed",
            "response.failed",
            "codex.error",
        }:
            continue
        error = event.get("error")
        if not isinstance(error, dict):
            continue
        code = error.get("code")
        error_type = error.get("type")
        if any(
            isinstance(value, str) and value.casefold() in _SUBSCRIPTION_LIMIT_CODES
            for value in (code, error_type)
        ):
            return True
        status = error.get("status", event.get("status"))
        if status == 429:
            return True
    return bool(_SUBSCRIPTION_LIMIT_STDERR.search(run.stderr))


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
        reservation_journal: TrialJournal | None = None,
    ) -> None:
        validate_conditions(conditions)
        self.manifest = manifest
        self.conditions = conditions
        self.authorization = authorization
        self.reservation_journal = reservation_journal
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
                arm_order = list(
                    task_order(
                        task,
                        seed=randomization_seed + repetition,
                        active_arms=tuple(condition_by_arm),
                    )
                )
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
        if (
            authorization.resolved_model_version is None
            or not authorization.resolved_model_version.strip()
        ):
            raise PermissionError("exact resolved model version is required")
        condition_by_id = {
            condition.condition_id: condition for condition in self.conditions
        }
        model_trials = [
            trial
            for trial in trials
            if condition_by_id[trial.condition_id].agent.agent_kind == "model_agent"
        ]
        configured_aliases = {
            condition_by_id[trial.condition_id].agent.model_name
            for trial in model_trials
        }
        if authorization.resolved_model_version in configured_aliases:
            raise PermissionError(
                "exact resolved model version cannot be the configured model alias"
            )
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
        planned_runtime = 0.0
        for trial in model_trials:
            condition = condition_by_id[trial.condition_id]
            task = task_by_id[trial.task_id]
            planned_runtime += min(
                task.budget.max_runtime_seconds,
                condition.budget.max_runtime_seconds,
                authorization.approved_max_trial_runtime_seconds,
            )
        if planned_runtime > authorization.approved_max_total_trial_runtime_seconds:
            raise PermissionError("planned trial runtime exceeds host authorization")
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
            if (
                authorization.billing_mode == "paid_api"
                and estimated_cost > authorization.approved_max_cost_usd
            ):
                raise PermissionError(
                    "worst-case configured task cost exceeds host authorization"
                )

    def authorize_next(self, plan: PlannedTrial) -> None:
        """Durably reserve one run before launch; caller history is never trusted."""
        self.authorize_plan((plan,))
        authorization = self.authorization
        if authorization is None:
            raise PermissionError(
                "host authorization is required before agent execution"
            )
        if (
            authorization.resolved_model_version is None
            or not authorization.resolved_model_version.strip()
        ):
            raise PermissionError("exact resolved model version is required")
        if not authorization.execution_billing_boundary.strip():
            raise PermissionError(
                "authorization lacks an explicit execution and billing boundary"
            )
        condition_by_id = {
            condition.condition_id: condition for condition in self.conditions
        }
        condition = condition_by_id[plan.condition_id]
        is_model_trial = condition.agent.agent_kind == "model_agent"
        if not is_model_trial:
            raise PermissionError(
                "deterministic trials require the Condition C adapter"
            )
        task = next(
            item for item in self.manifest.tasks if item.task_id == plan.task_id
        )
        trial_token_cap = min(
            task.budget.max_tokens_per_trial,
            condition.budget.max_tokens_per_trial,
        )
        estimated_trial_cost = (
            0.0
            if authorization.billing_mode == "existing_subscription"
            else min(
                task.budget.max_cost_usd / task.budget.max_trials,
                condition.budget.max_cost_usd / max(condition.budget.max_trials, 1),
            )
        )
        reserved_runtime_seconds = min(
            task.budget.max_runtime_seconds,
            condition.budget.max_runtime_seconds,
            authorization.approved_max_trial_runtime_seconds,
        )
        journal = self.reservation_journal
        if journal is None:
            raise PermissionError(
                "a host-owned durable reservation journal is required before execution"
            )
        journal.reserve_trial(
            trial_id=plan.trial_id,
            task_id=plan.task_id,
            condition_id=condition.condition_id,
            arm=plan.arm.value,
            manifest_fingerprint=self.manifest.manifest_fingerprint,
            authorization_fingerprint=_authorization_fingerprint(authorization),
            approved_trial_count=authorization.approved_trial_count,
            approved_max_cost_usd=authorization.approved_max_cost_usd,
            billing_mode=authorization.billing_mode,
            execution_billing_boundary=authorization.execution_billing_boundary,
            resolved_model_version=authorization.resolved_model_version,
            reserved_cost_usd=estimated_trial_cost,
            reserved_runtime_seconds=reserved_runtime_seconds,
            approved_max_trial_runtime_seconds=authorization.approved_max_trial_runtime_seconds,
            approved_max_total_trial_runtime_seconds=authorization.approved_max_total_trial_runtime_seconds,
            approved_max_wall_clock_seconds=authorization.approved_max_wall_clock_seconds,
            task_max_trials=task.budget.max_trials,
            task_max_total_tokens=task.budget.max_total_tokens,
            task_max_cost_usd=task.budget.max_cost_usd,
            condition_max_trials=condition.budget.max_trials,
            condition_max_total_tokens=condition.budget.max_total_tokens,
            condition_max_cost_usd=condition.budget.max_cost_usd,
            reserved_tokens=trial_token_cap,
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
        approved_runtime = (
            self.authorization.approved_max_trial_runtime_seconds
            if self.authorization is not None
            else float("inf")
        )
        max_runtime_seconds = min(
            task.budget.max_runtime_seconds,
            condition.budget.max_runtime_seconds,
            approved_runtime,
        )
        if duration_seconds > max_runtime_seconds:
            status = TrialStatus.TIMED_OUT
            failure_reason = (
                failure_reason or "trial exceeded its authorized wall-clock budget"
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

        if (
            self.reservation_journal is None
            or journal.path != self.reservation_journal.path
        ):
            raise PermissionError(
                "evidence journal must match the host-owned reservation journal"
            )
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
        authorization = self.authorization
        if authorization is None:
            raise PermissionError(
                "host authorization is required before agent execution"
            )
        if (
            authorization.resolved_model_version is None
            or not authorization.resolved_model_version.strip()
        ):
            raise PermissionError("exact resolved model version is required")
        skill_hash: str | None = None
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
            "authorized_model_version": authorization.resolved_model_version,
            "resolved_model_version": None,
            "resolved_model_version_source": "unavailable",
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
        if authorization.billing_mode == "existing_subscription":
            require_chatgpt_subscription_auth(codex_executable)
        protected_paths = evaluation_protected_paths(repository_root)
        profile_name = f"marginal_m10_{plan.trial_id.hex}"
        with TrialWorkspace.prepare(task, source_root) as workspace:
            if marginal_skill is not None:
                assert skill_hash is not None
                workspace.install_skill(marginal_skill, expected_sha256=skill_hash)
            with temporary_m10_permission_profile(profile_name) as profile:
                isolation = verify_mxc_deny_read(
                    codex_executable,
                    profile,
                    workspace.path,
                    protected_paths,
                )
                provenance["isolation"] = isolation
                self.authorize_next(plan)

                started_at = datetime.now(UTC)
                start_monotonic = time.monotonic()
                duration = 0.0
                codex_run: CodexRun | None = None
                failure_reason: str | None = None
                status = TrialStatus.FAILED
                terminal_stop_reason: str | None = None
                artifact_hashes: dict[str, str] = {}
                artifact_root: Path | None = None
                try:
                    codex_run = run_codex(
                        condition,
                        workspace.path,
                        task_prompt,
                        task.budget.model_copy(
                            update={
                                "max_runtime_seconds": min(
                                    task.budget.max_runtime_seconds,
                                    condition.budget.max_runtime_seconds,
                                    authorization.approved_max_trial_runtime_seconds,
                                ),
                                "max_tokens_per_trial": min(
                                    task.budget.max_tokens_per_trial,
                                    condition.budget.max_tokens_per_trial,
                                ),
                            }
                        ),
                        executable=codex_executable,
                        reasoning_effort=reasoning_effort,
                        marginal_mcp=marginal_mcp,
                        skill_installed=skill_hash is not None,
                        permission_profile=profile.name,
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
                        "Codex exited unsuccessfully"
                        if status == TrialStatus.FAILED
                        else None
                    )
                    if codex_run.token_budget_exceeded:
                        failure_reason = (
                            "Codex trial exceeded its configured token budget"
                        )
                    provenance["resolved_model_version"] = (
                        codex_run.resolved_model_version
                    )
                    provenance["resolved_model_version_source"] = (
                        "codex_jsonl"
                        if codex_run.resolved_model_version is not None
                        else "unavailable"
                    )
                    if (
                        codex_run.resolved_model_version
                        != authorization.resolved_model_version
                    ):
                        mismatch = "resolved model version differs from the host-authorized version"
                        failure_reason = (
                            f"{failure_reason}\n{mismatch}"
                            if failure_reason
                            else mismatch
                        )
                        status = TrialStatus.FAILED
                    if (
                        authorization.billing_mode == "existing_subscription"
                        and _subscription_quota_exhausted(codex_run)
                    ):
                        terminal_stop_reason = "subscription_quota_exhausted"
                        quota_failure = (
                            "Codex subscription quota or usage limit was reached"
                        )
                        failure_reason = (
                            f"{failure_reason}\n{quota_failure}"
                            if failure_reason
                            else quota_failure
                        )
                        status = TrialStatus.FAILED
                except (OSError, RuntimeError, TypeError, ValueError) as exc:
                    failure_reason = f"{type(exc).__name__}: {exc}"[:2000]
                    provenance["resolved_model_version"] = None
                    provenance["resolved_model_version_source"] = "unavailable"
                finally:
                    duration = max(duration, time.monotonic() - start_monotonic)
                try:
                    artifact_hashes = workspace.preserve_candidate(
                        results_root / str(plan.trial_id)
                    )
                    artifact_root = results_root / str(plan.trial_id)
                except (OSError, RuntimeError, TypeError, ValueError) as exc:
                    failure_reason = (
                        failure_reason or ""
                    ) + f"\nArtifact preservation failed: {type(exc).__name__}: {exc}"
                    status = TrialStatus.FAILED
                duration = max(duration, time.monotonic() - start_monotonic)
                execution = self.record_execution(
                    plan,
                    status=status,
                    started_at=started_at,
                    duration_seconds=duration,
                    input_tokens=(
                        codex_run.input_tokens if codex_run is not None else None
                    ),
                    output_tokens=(
                        codex_run.output_tokens if codex_run is not None else None
                    ),
                    cost_usd=None,
                    cost_unavailable_reason="Codex CLI did not provide reliable provider billing telemetry",
                    failure_reason=failure_reason,
                )
                journal.append(
                    execution,
                    trace_events=codex_run.events if codex_run is not None else (),
                    artifacts=artifact_hashes,
                    provenance=provenance,
                    artifact_root=artifact_root,
                    authorization_fingerprint=_authorization_fingerprint(authorization),
                    terminal_stop_reason=terminal_stop_reason,
                )
                if terminal_stop_reason is not None:
                    journal.stop_authorization(
                        _authorization_fingerprint(authorization),
                        terminal_stop_reason,
                    )
                return execution


def host_authorization(
    manifest_fingerprint: str,
    *,
    trial_count: int,
    approver: str,
    execution_billing_boundary: str,
    billing_mode: Literal["paid_api", "existing_subscription"] = "paid_api",
    max_trial_runtime_seconds: float = 600.0,
    max_total_trial_runtime_seconds: float = 21_600.0,
    max_wall_clock_seconds: float = 28_800.0,
    max_cost_usd: float | None = None,
    resolved_model_version: str | None = None,
) -> ExperimentAuthorization:
    """Create a host-side authorization record after an explicit human decision."""
    if billing_mode == "existing_subscription" and max_cost_usd not in (None, 0, 0.0):
        raise ValueError(
            "subscription-only authorization cannot approve paid API spend"
        )
    return ExperimentAuthorization(
        manifest_fingerprint=manifest_fingerprint,
        approved_trial_count=trial_count,
        approved_max_cost_usd=(
            0.0
            if billing_mode == "existing_subscription"
            else 0.0
            if max_cost_usd is None
            else max_cost_usd
        ),
        approver=approver,
        authorized_at=datetime.now(UTC),
        execution_billing_boundary=execution_billing_boundary,
        billing_mode=billing_mode,
        approved_max_trial_runtime_seconds=max_trial_runtime_seconds,
        approved_max_total_trial_runtime_seconds=max_total_trial_runtime_seconds,
        approved_max_wall_clock_seconds=max_wall_clock_seconds,
        resolved_model_version=resolved_model_version,
    )
