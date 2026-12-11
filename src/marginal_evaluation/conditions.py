"""Condition validation and counterbalanced trial scheduling."""

from __future__ import annotations

import random
from collections.abc import Sequence

from marginal_evaluation.v1 import ConditionArm, EvaluationTask, ExperimentalCondition


def validate_conditions(conditions: Sequence[ExperimentalCondition]) -> None:
    """Require a fair A/B comparison and a distinct deterministic baseline."""
    by_arm = {condition.arm: condition for condition in conditions}
    if len(by_arm) != 3 or set(by_arm) != {
        ConditionArm.A,
        ConditionArm.B,
        ConditionArm.C,
    }:
        raise ValueError("exactly one condition for each of A, B, and C is required")
    conventional, marginal, baseline = (by_arm[arm] for arm in ConditionArm)
    if conventional.matched_pair_key != marginal.matched_pair_key:
        raise ValueError("A and B must use the same matched-pair configuration")
    if conventional.agent.model_name != marginal.agent.model_name:
        raise ValueError("A and B must use the same model identifier")
    if (
        conventional.agent.system_prompt_fingerprint
        != marginal.agent.system_prompt_fingerprint
    ):
        raise ValueError("A and B must use the same system prompt")
    if conventional.agent.settings != marginal.agent.settings:
        raise ValueError("A and B must use the same agent settings")
    if conventional.budget != marginal.budget or conventional.budget != baseline.budget:
        raise ValueError("all three conditions must use the same trial budget")
    if baseline.agent.agent_kind != "deterministic_baseline":
        raise ValueError("C must use a deterministic baseline")


def task_order(task: EvaluationTask, *, seed: int) -> tuple[ConditionArm, ...]:
    """Return a deterministic randomized arm order for one matched task block."""
    arms = list(ConditionArm)
    random.Random(f"{task.task_id}:{task.seed}:{seed}").shuffle(arms)
    return tuple(arms)


def agent_visible_payload(task: EvaluationTask) -> dict[str, object]:
    """Export only task prompt and declared inputs; evaluator refs stay private.

    The task manifest itself must remain evaluator-owned. This narrow view is the
    only serializable task data intended for the experimental agent.
    """
    return {
        "task_id": str(task.task_id),
        "computational_category": task.computational_category.value,
        "task_type": task.task_type.value if task.task_type is not None else None,
        "title": task.title,
        "prompt": task.prompt,
        "initial_implementation": task.initial_implementation,
        "permitted_modifications": list(task.permitted_modifications),
        "objective_metrics": [
            metric.model_dump(mode="json") for metric in task.objective_metrics
        ],
        "correctness_requirements": list(task.correctness_requirements),
        "hard_constraints": [
            item.model_dump(mode="json") for item in task.hard_constraints
        ],
        "budget": task.budget.model_dump(mode="json"),
        "files": [
            item.model_dump(mode="json")
            for item in task.files
            if item.role in {"input", "context"}
        ],
        "optimization_dataset": "datasets/optimization.json",
        "difficulty": task.difficulty.value,
        "seed": task.seed,
    }


def trial_prompt(task: EvaluationTask, arm: ConditionArm) -> str:
    """Return the task text with only the intended Marginal treatment added."""
    shared = (
        task.prompt
        + "\nUse available testing and measurement tools, preserve the specified behavior, "
        + "and report only claims supported by evidence.\n"
    )
    if arm == ConditionArm.B:
        return (
            shared
            + "This trial has Marginal installed. Explicitly invoke the Marginal skill "
            + "at .agents/skills/marginal/SKILL.md and use the `marginal` MCP server "
            + "for workload preparation, benchmarking, comparison, optimization, "
            + "and available validation on the declared optimization data.\n"
        )
    if arm == ConditionArm.A:
        return (
            shared
            + "Use conventional development and benchmarking tools available in this workspace.\n"
        )
    raise ValueError("deterministic Condition C does not launch a model agent")
