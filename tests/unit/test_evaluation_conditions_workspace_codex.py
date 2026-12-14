from __future__ import annotations

import hashlib
import io
import json
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import cast
from unittest.mock import patch
from uuid import NAMESPACE_URL, UUID, uuid5

import pytest
from pydantic import ValidationError

from marginal_evaluation.codex import (
    command_for,
    command_for_condition,
    parse_codex_jsonl,
    run_codex,
)
from marginal_evaluation.conditions import (
    agent_visible_payload,
    task_order,
    trial_prompt,
    validate_conditions,
)
from marginal_evaluation.provenance import (
    canonical_fingerprint,
    environment_fingerprint,
    file_sha256,
    repository_revision,
)
from marginal_evaluation.v1 import (
    AgentConfiguration,
    ComputationalCategory,
    ConditionArm,
    Difficulty,
    EvaluationBudget,
    EvaluationDataRef,
    EvaluationTask,
    ExperimentalCondition,
    MetricDirection,
    ObjectiveMetric,
    TaskFile,
    TaskProvenance,
    TaskType,
)
from marginal_evaluation.workspace import TrialWorkspace

HASH = "a" * 64
NOW = datetime(2026, 1, 1, tzinfo=UTC)
TASK_CODE = "def solve(value):\n    return value\n"
OPTIMIZATION_DATA = b'{"cases": [{"input": 1, "expected": 1}]}'


def _budget() -> EvaluationBudget:
    return EvaluationBudget(
        max_trials=3,
        max_runtime_seconds=60.0,
        max_tokens_per_trial=1_000,
        max_total_tokens=3_000,
        max_cost_usd=1.0,
    )


def _task(*, files: tuple[TaskFile, ...] | None = None) -> EvaluationTask:
    return EvaluationTask(
        task_id=UUID("00000000-0000-0000-0000-000000000001"),
        computational_category=ComputationalCategory.ALGORITHMS,
        task_type=TaskType.PERFORMANCE_OPTIMIZATION,
        title="Test optimization task",
        prompt="Improve this implementation while preserving its result.",
        initial_implementation=TASK_CODE,
        permitted_modifications=("src/app.py",),
        objective_metrics=(
            ObjectiveMetric(
                name="latency", direction=MetricDirection.MINIMIZE, unit="ms"
            ),
        ),
        correctness_requirements=("Return the same value.",),
        budget=_budget(),
        optimization_dataset_ref=EvaluationDataRef(
            path="evaluator/optimization.jsonl",
            sha256=hashlib.sha256(OPTIMIZATION_DATA).hexdigest(),
            score_policy="exact-v1",
        ),
        independent_holdout_ref=EvaluationDataRef(
            path="evaluator/holdout.jsonl", sha256="b" * 64, score_policy="exact-v1"
        ),
        final_evaluation_ref=EvaluationDataRef(
            path="evaluator/final.jsonl", sha256="c" * 64, score_policy="exact-v1"
        ),
        environment_fingerprint=HASH,
        difficulty=Difficulty.EASY,
        seed=23,
        files=files or (TaskFile(path="src/app.py", sha256=HASH, role="context"),),
        provenance=TaskProvenance(
            task_fingerprint=HASH,
            manifest_fingerprint=HASH,
            source_revision="0123456789abcdef0123456789abcdef01234567",
            captured_at=NOW,
        ),
    )


def _condition(arm: ConditionArm) -> ExperimentalCondition:
    baseline = arm == ConditionArm.C
    return ExperimentalCondition(
        condition_id=f"condition-{arm.value.lower()}",
        arm=arm,
        label=f"Condition {arm.value}",
        matched_pair_key="pair-23",
        budget=_budget(),
        agent=AgentConfiguration(
            configuration_id=f"agent-{arm.value.lower()}",
            display_name=f"Agent {arm.value}",
            agent_kind="deterministic_baseline" if baseline else "model_agent",
            model_name=None if baseline else "test-model",
            system_prompt_fingerprint=None if baseline else HASH,
            implementation_fingerprint=HASH if baseline else None,
            settings={} if baseline else {"reasoning_effort": "medium"},
        ),
    )


def test_agent_payload_omits_evaluator_refs_and_expected_outputs() -> None:
    visible = TaskFile(path="src/app.py", sha256=HASH, role="context")
    hidden = TaskFile.model_construct(
        path="private/expected.json", sha256="d" * 64, role="expected_output"
    )
    task = _task(files=(visible, hidden))

    payload = agent_visible_payload(task)
    serialized = json.dumps(payload)

    payload_files = cast(list[dict[str, object]], payload["files"])
    assert [item["path"] for item in payload_files] == ["src/app.py"]
    assert "expected_output" not in serialized
    assert "private/expected.json" not in serialized
    assert "optimization_dataset_ref" not in payload
    assert "independent_holdout_ref" not in payload
    assert "final_evaluation_ref" not in payload
    assert "evaluator/holdout.jsonl" not in serialized
    assert "exact-v1" not in serialized


def test_condition_guard_requires_matched_pair_model_and_settings() -> None:
    conditions = (
        _condition(ConditionArm.A),
        _condition(ConditionArm.B),
        _condition(ConditionArm.C),
    )
    validate_conditions(conditions)

    with pytest.raises(ValueError, match="same matched-pair configuration"):
        validate_conditions(
            (
                conditions[0],
                conditions[1].model_copy(update={"matched_pair_key": "other-pair"}),
                conditions[2],
            )
        )
    with pytest.raises(ValueError, match="same model identifier"):
        validate_conditions(
            (
                conditions[0],
                conditions[1].model_copy(
                    update={
                        "agent": conditions[1].agent.model_copy(
                            update={"model_name": "other-model"}
                        )
                    }
                ),
                conditions[2],
            )
        )
    with pytest.raises(ValueError, match="same agent settings"):
        validate_conditions(
            (
                conditions[0],
                conditions[1].model_copy(
                    update={
                        "agent": conditions[1].agent.model_copy(
                            update={"settings": {"temperature": 0.2}}
                        )
                    }
                ),
                conditions[2],
            )
        )
    with pytest.raises(ValueError, match="same trial budget"):
        validate_conditions(
            (
                conditions[0],
                conditions[1].model_copy(
                    update={"budget": _budget().model_copy(update={"max_trials": 2})}
                ),
                conditions[2],
            )
        )
    with pytest.raises(ValueError, match="exactly one condition"):
        validate_conditions((conditions[0], conditions[0], conditions[2]))


def test_condition_guard_accepts_ab_only_and_optional_c_with_separate_budget() -> None:
    condition_a = _condition(ConditionArm.A)
    condition_b = _condition(ConditionArm.B)
    condition_c = _condition(ConditionArm.C).model_copy(
        update={"budget": _budget().model_copy(update={"max_trials": 1})}
    )

    validate_conditions((condition_a, condition_b))
    validate_conditions((condition_a, condition_b, condition_c))


def test_condition_guard_rejects_missing_or_duplicate_agent_arms() -> None:
    condition_a = _condition(ConditionArm.A)
    condition_b = _condition(ConditionArm.B)
    condition_c = _condition(ConditionArm.C)

    for invalid in (
        (condition_a,),
        (condition_b,),
        (condition_a, condition_c),
        (condition_b, condition_c),
        (condition_a, condition_b, condition_a),
        (condition_a, condition_b, condition_c, condition_c),
    ):
        with pytest.raises(ValueError, match="exactly one condition"):
            validate_conditions(invalid)


def test_condition_guard_rejects_non_agent_a_or_b_and_nonbaseline_c() -> None:
    condition_a = _condition(ConditionArm.A)
    condition_b = _condition(ConditionArm.B)
    condition_c = _condition(ConditionArm.C)

    with pytest.raises(ValueError, match="A and B must be model agents"):
        validate_conditions(
            (
                condition_a.model_copy(
                    update={
                        "agent": condition_a.agent.model_copy(
                            update={
                                "agent_kind": "deterministic_baseline",
                                "model_name": None,
                            }
                        )
                    }
                ),
                condition_b,
            )
        )
    with pytest.raises(ValueError, match="C must use a deterministic baseline"):
        validate_conditions(
            (
                condition_a,
                condition_b,
                condition_c.model_copy(
                    update={
                        "agent": condition_c.agent.model_copy(
                            update={"agent_kind": "model_agent", "model_name": "x"}
                        )
                    }
                ),
            )
        )


def test_trial_prompts_are_identical_and_neutral_for_marginal_discovery() -> None:
    task = _task()
    prompt_a = trial_prompt(task, ConditionArm.A)
    prompt_b = trial_prompt(task, ConditionArm.B)

    assert task.prompt in prompt_a and task.prompt in prompt_b
    assert prompt_a == prompt_b
    assert "Marginal" not in prompt_a
    assert "Marginal" not in prompt_b
    with pytest.raises(ValueError, match="does not launch"):
        trial_prompt(task, ConditionArm.C)


def test_task_order_is_deterministic_and_counterbalances_a_b() -> None:
    task = _task()
    first = task_order(task, seed=81)
    assert task_order(task, seed=81) == first

    orders = {
        task_order(
            task.model_copy(
                update={"task_id": uuid5(NAMESPACE_URL, f"counterbalance-{index}")}
            ),
            seed=81,
        )
        for index in range(40)
    }
    a_before_b = any(
        order.index(ConditionArm.A) < order.index(ConditionArm.B) for order in orders
    )
    b_before_a = any(
        order.index(ConditionArm.B) < order.index(ConditionArm.A) for order in orders
    )
    assert a_before_b and b_before_a
    assert all(set(order) == set(ConditionArm) for order in orders)


def test_task_order_returns_only_active_arms_and_rejects_invalid_sets() -> None:
    task = _task()
    active_arms = (ConditionArm.A, ConditionArm.B)

    ab_order = task_order(task, seed=81, active_arms=active_arms)
    assert set(ab_order) == set(active_arms)
    assert len(ab_order) == 2
    assert task_order(task, seed=81, active_arms=active_arms) == ab_order
    assert set(
        task_order(
            task,
            seed=81,
            active_arms=(ConditionArm.A, ConditionArm.B, ConditionArm.C),
        )
    ) == set(ConditionArm)

    for invalid_arms in (
        (ConditionArm.A,),
        (ConditionArm.B, ConditionArm.C),
        (ConditionArm.A, ConditionArm.A, ConditionArm.B),
    ):
        with pytest.raises(ValueError, match="requires unique A and B arms"):
            task_order(task, seed=81, active_arms=invalid_arms)


def test_provenance_hash_helpers_are_stable_and_validate_git_calls(
    tmp_path: Path,
) -> None:
    assert canonical_fingerprint({"b": 2, "a": 1}) == canonical_fingerprint(
        {"a": 1, "b": 2}
    )
    source = tmp_path / "payload.bin"
    source.write_bytes(b"small fixture")
    assert file_sha256(source) == hashlib.sha256(b"small fixture").hexdigest()

    result = subprocess.CompletedProcess(
        args=["git"], returncode=0, stdout="a" * 40 + "\n", stderr=""
    )
    with patch(
        "marginal_evaluation.provenance.subprocess.run", return_value=result
    ) as run:
        assert repository_revision(tmp_path) == "a" * 40
    assert run.call_args.args[0] == ["git", "-C", str(tmp_path), "rev-parse", "HEAD"]
    assert "shell" not in run.call_args.kwargs
    assert run.call_args.kwargs["check"] is True
    with (
        patch(
            "marginal_evaluation.provenance.subprocess.run",
            side_effect=OSError("unavailable"),
        ),
        pytest.raises(RuntimeError, match="unable to record repository revision"),
    ):
        repository_revision(tmp_path)

    fingerprint, details = environment_fingerprint()
    assert fingerprint == canonical_fingerprint(details)
    assert {
        "implementation",
        "python_version",
        "platform",
        "machine",
        "processor",
    } <= details.keys()


def test_workspace_copies_only_declared_inputs_and_skips_expected_output(
    tmp_path: Path,
) -> None:
    source = tmp_path / "source"
    (source / "src").mkdir(parents=True)
    (source / "src" / "app.py").write_bytes(TASK_CODE.encode("utf-8"))
    hidden = source / "private" / "expected.json"
    hidden.parent.mkdir()
    hidden.write_text('{"expected": true}', encoding="utf-8")
    optimization = source / "evaluator" / "optimization.jsonl"
    optimization.parent.mkdir()
    optimization.write_bytes(OPTIMIZATION_DATA)
    files = (
        TaskFile(
            path="src/app.py",
            sha256=hashlib.sha256(TASK_CODE.encode()).hexdigest(),
            role="context",
        ),
        TaskFile.model_construct(
            path="private/expected.json",
            sha256=hashlib.sha256(hidden.read_bytes()).hexdigest(),
            role="expected_output",
        ),
    )

    with TrialWorkspace.prepare(_task(files=files), source) as workspace:
        assert (workspace.path / "src" / "app.py").read_text(
            encoding="utf-8"
        ) == TASK_CODE
        assert (workspace.path / "TASK.md").is_file()
        assert not (workspace.path / "private" / "expected.json").exists()
        assert (
            workspace.path / "datasets" / "optimization.json"
        ).read_bytes() == OPTIMIZATION_DATA
        assert workspace.artifact_hashes() == {
            "src/app.py": hashlib.sha256(TASK_CODE.encode()).hexdigest()
        }


def test_workspace_rejects_bad_hash_and_escaping_paths(tmp_path: Path) -> None:
    source = tmp_path / "source"
    source.mkdir()
    outside = tmp_path / "outside.py"
    outside.write_text("secret", encoding="utf-8")
    with pytest.raises(ValidationError):
        TaskFile(path="../outside.py", sha256=HASH)

    source_file = source / "src" / "app.py"
    source_file.parent.mkdir()
    source_file.write_text(TASK_CODE, encoding="utf-8")
    with pytest.raises(ValueError, match="fingerprint mismatch"):
        TrialWorkspace.prepare(_task(), source)

    escaping = TaskFile.model_construct(
        path="../outside.py", sha256=hashlib.sha256(b"secret").hexdigest(), role="input"
    )
    with pytest.raises(ValueError, match="escapes its source root"):
        TrialWorkspace.prepare(_task(files=(escaping,)), source)


def test_codex_command_uses_workspace_write_and_mcp_only_when_explicit(
    tmp_path: Path,
) -> None:
    agent = AgentConfiguration(
        configuration_id="codex-test",
        display_name="Codex test",
        agent_kind="model_agent",
        model_name="test-model",
        system_prompt_fingerprint=HASH,
    )
    arm_a = command_for(
        agent,
        tmp_path,
        executable="codex",
        reasoning_effort="medium",
        marginal_mcp=None,
        permission_profile="marginal_m10_testprofile",
    )
    arm_b = command_for(
        agent,
        tmp_path,
        executable="codex",
        reasoning_effort="medium",
        marginal_mcp={
            "name": "marginal",
            "command": "marginal-mcp",
            "args": ["serve"],
            "disabled_tools": ["validate"],
        },
        permission_profile="marginal_m10_testprofile",
    )

    assert "--sandbox" not in arm_a
    assert "--ignore-user-config" in arm_a
    assert "--profile" in arm_a
    assert "marginal_m10_testprofile" in arm_a
    if __import__("os").name == "nt":
        assert 'windows.sandbox="mxc"' in arm_a
    else:
        assert 'windows.sandbox="mxc"' not in arm_a
    assert "mcp_servers.marginal.enabled=true" not in arm_a
    assert "--sandbox" not in arm_b
    assert arm_b.count("mcp_servers.marginal.enabled=true") == 1
    assert 'mcp_servers.marginal.command="marginal-mcp"' in arm_b
    assert 'mcp_servers.marginal.args=["serve"]' in arm_b
    conditions = (
        _condition(ConditionArm.A),
        _condition(ConditionArm.B),
        _condition(ConditionArm.C),
    )
    with pytest.raises(ValueError, match="must not receive"):
        command_for_condition(
            conditions[0],
            tmp_path,
            executable="codex",
            reasoning_effort="medium",
            marginal_mcp=None,
            skill_installed=True,
            permission_profile="marginal_m10_testprofile",
        )
    with pytest.raises(ValueError, match="requires the explicit"):
        command_for_condition(
            conditions[1],
            tmp_path,
            executable="codex",
            reasoning_effort="medium",
            marginal_mcp=None,
            skill_installed=False,
            permission_profile="marginal_m10_testprofile",
        )


def test_linux_codex_commands_do_not_set_windows_sandbox_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("marginal_evaluation.codex.os.name", "posix")
    agent = AgentConfiguration(
        configuration_id="codex-linux",
        display_name="Codex Linux",
        agent_kind="model_agent",
        model_name="test-model",
        system_prompt_fingerprint=HASH,
    )
    command = command_for(
        agent,
        tmp_path,
        executable="codex",
        reasoning_effort="medium",
        marginal_mcp=None,
        permission_profile="marginal_m14_linux-test",
    )
    assert command[:4] == ["codex", "--profile", "marginal_m14_linux-test", "exec"]
    assert all("windows.sandbox" not in argument for argument in command)

    condition_b = _condition(ConditionArm.B)
    treatment = command_for_condition(
        condition_b,
        tmp_path,
        executable="codex",
        reasoning_effort="medium",
        marginal_mcp={
            "name": "marginal",
            "command": "marginal-mcp",
            "args": ["serve"],
            "disabled_tools": ["validate"],
        },
        skill_installed=False,
        permission_profile="marginal_m14_linux-test",
    )
    assert "mcp_servers.marginal.enabled=true" in treatment
    assert 'mcp_servers.marginal.disabled_tools=["validate"]' in treatment
    with pytest.raises(ValueError, match="without a discovery prompt"):
        command_for_condition(
            condition_b,
            tmp_path,
            executable="codex",
            reasoning_effort="medium",
            marginal_mcp={
                "name": "marginal",
                "command": "marginal-mcp",
                "args": ["serve"],
            },
            skill_installed=True,
            permission_profile="marginal_m14_linux-test",
            platform="posix",
        )


def test_m14_treatment_rejects_mcp_validation_tool_exposure(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="disable holdout validation"):
        command_for_condition(
            _condition(ConditionArm.B),
            tmp_path,
            executable="codex",
            reasoning_effort="medium",
            marginal_mcp={
                "name": "marginal",
                "command": "marginal-mcp",
                "args": ["serve"],
            },
            skill_installed=False,
            permission_profile="marginal_m14_no-validation",
            platform="posix",
        )


def test_codex_jsonl_redacts_secrets_and_sums_usage() -> None:
    payload = b"\n".join(
        [
            json.dumps(
                {"type": "message", "text": "api_key=topsecret sk-12345678901234567890"}
            ).encode(),
            json.dumps(
                {
                    "type": "turn.completed",
                    "usage": {"input_tokens": 12, "output_tokens": 4},
                }
            ).encode(),
            json.dumps(
                {
                    "type": "turn.completed",
                    "usage": {"input_tokens": 3, "output_tokens": 2},
                }
            ).encode(),
            json.dumps({"type": "message", "access_token": "never-show"}).encode(),
        ]
    )
    events, input_tokens, output_tokens = parse_codex_jsonl(payload)

    serialized = json.dumps(events)
    assert "topsecret" not in serialized
    assert "sk-12345678901234567890" not in serialized
    assert "never-show" not in serialized
    assert "[REDACTED]" in serialized
    assert (input_tokens, output_tokens) == (15, 6)


def test_codex_jsonl_rejects_malformed_and_oversized_traces() -> None:
    with pytest.raises(ValueError, match="malformed JSONL"):
        parse_codex_jsonl(b'{"type":\n')
    with pytest.raises(TypeError, match="must be an object"):
        parse_codex_jsonl(b"[]\n")
    with pytest.raises(ValueError, match="20 MB retention limit"):
        parse_codex_jsonl(b" " * (20_000_000 + 1))


def test_codex_runner_uses_bounded_jsonl_and_redacts_stderr(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class FakeStdin:
        def __init__(self) -> None:
            self.payload = bytearray()
            self.closed = False

        def write(self, payload: bytes) -> int:
            self.payload.extend(payload)
            return len(payload)

        def close(self) -> None:
            self.closed = True

    usage_line = (
        json.dumps(
            {
                "type": "turn.completed",
                "usage": {"input_tokens": 10, "output_tokens": 4},
            }
        ).encode()
        + b"\n"
    )

    class FakeProcess:
        def __init__(self) -> None:
            self.stdin = FakeStdin()
            self.stdout = io.BytesIO(usage_line)
            self.stderr = io.BytesIO(b"api_key=private-value")
            self.returncode = 0
            self.pid = 1

        def poll(self) -> int:
            return 0

        def wait(self) -> int:
            return 0

    fake_process = FakeProcess()
    monkeypatch.setenv("OPENAI_API_KEY", "must-not-be-inherited")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "codex-home"))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    with patch(
        "marginal_evaluation.codex.subprocess.Popen", return_value=fake_process
    ) as mocked:
        result = run_codex(
            _condition(ConditionArm.A),
            workspace,
            "Run the declared task.",
            _budget().model_copy(update={"max_tokens_per_trial": 10}),
            permission_profile="marginal_m10_testprofile",
        )

    assert fake_process.stdin.closed
    assert bytes(fake_process.stdin.payload) == b"Run the declared task."
    assert result.input_tokens == 10
    assert result.output_tokens == 4
    assert result.token_budget_exceeded
    assert "private-value" not in result.stderr
    environment = mocked.call_args.kwargs["env"]
    assert "OPENAI_API_KEY" not in environment
    assert environment["CODEX_HOME"] == str(tmp_path / "codex-home")
