from __future__ import annotations

import asyncio
import json
import tomllib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from marginal_evaluation.m14_pilot import (
    load_m14_config,
    randomized_pair_order,
    run_m14_pair,
    treatment_mcp_config,
    validate_candidate_after_agent,
    verify_independent_holdout,
    verify_m14_policy_environment,
)
from marginal_evaluation.v1 import EvaluationManifest

ROOT = Path(__file__).resolve().parents[2]
POLICY = ROOT / "evaluation" / "configs" / "m14-codex-pilot.toml"


def _write_config(path: Path, **updates: Any) -> Path:
    data = tomllib.loads(POLICY.read_text(encoding="utf-8"))
    data.update(updates)
    lines: list[str] = []
    for key, value in data.items():
        lines.append(f"{key} = {json.dumps(value)}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def test_m14_policy_consumes_approved_limits_and_keeps_spend_gate_closed() -> None:
    policy = load_m14_config(POLICY)
    assert policy.values["matched_pair_count"] == 1
    assert policy.values["maximum_real_agent_trials"] == 2
    assert policy.values["max_runtime_per_trial_seconds"] == 600
    assert policy.values["max_cumulative_trial_runtime_seconds"] == 1200
    assert policy.values["adaptive_arm"] is False
    assert policy.zero_spend_verified is False
    assert "subscription exhaustion behavior" in " ".join(
        verify_m14_policy_environment(policy)
    )


@pytest.mark.parametrize(
    ("key", "value"),
    [
        ("matched_pair_count", 2),
        ("maximum_real_agent_trials", 3),
        ("max_runtime_per_trial_seconds", 601),
        ("max_cumulative_trial_runtime_seconds", 1201),
        ("adaptive_arm", True),
        ("additional_spend_limit_cad", 0.01),
        ("paid_fallback_allowed", True),
        ("force_unique_winner", True),
        ("provider_enforced_zero_spend_verified", True),
    ],
)
def test_m14_policy_rejects_relaxed_or_unverified_values(
    tmp_path: Path, key: str, value: Any
) -> None:
    with pytest.raises(PermissionError):
        load_m14_config(_write_config(tmp_path / "policy.toml", **{key: value}))


def test_m14_policy_rejects_unknown_fields(tmp_path: Path) -> None:
    path = tmp_path / "policy.toml"
    data = tomllib.loads(POLICY.read_text(encoding="utf-8"))
    data["extra_trials"] = 1
    path.write_text(
        "\n".join(f"{key} = {json.dumps(value)}" for key, value in data.items()),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="keys differ"):
        load_m14_config(path)


def test_m14_refuses_paid_keys_without_exposing_values(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    policy = load_m14_config(POLICY)
    monkeypatch.setenv("OPENAI_API_KEY", "never-display-this")
    monkeypatch.delenv("CODEX_API_KEY", raising=False)
    blockers = verify_m14_policy_environment(policy)
    assert any("API key variables must be absent" in item for item in blockers)
    assert all("never-display-this" not in item for item in blockers)


def test_treatment_mcp_configuration_disables_holdout_validation() -> None:
    configuration = treatment_mcp_config("marginal", ["serve", "--config", "host.toml"])
    assert configuration["disabled_tools"] == ["validate"]


def test_randomized_arm_order_is_repeatable_and_contains_one_arm_each() -> None:
    first = randomized_pair_order(10406)
    assert first == randomized_pair_order(10406)
    assert set(first) == {"A", "B"}


def test_closed_zero_spend_gate_prevents_any_trial_callback(tmp_path: Path) -> None:
    policy = load_m14_config(POLICY)
    called: list[object] = []
    with pytest.raises(PermissionError, match="gate is closed"):
        run_m14_pair(
            policy,
            object(),  # type: ignore[arg-type]
            seed=1,
            execute_trial=called.append,
            schedule_path=tmp_path / "schedule.json",
            validate_holdout=lambda _outcomes: {},
        )
    assert called == []


def test_trusted_holdout_helper_invokes_persisted_mcp_validation() -> None:
    class Client:
        def __init__(self) -> None:
            self.calls: list[tuple[str, dict[str, str]]] = []

        async def call_tool(self, name: str, arguments: dict[str, str]) -> Any:
            self.calls.append((name, arguments))
            return SimpleNamespace(
                isError=False,
                structuredContent={
                    "experiment_id": "validation-experiment",
                    "execution_status": "completed",
                    "correctness": "passed",
                },
                content=[],
            )

    client = Client()
    evidence = asyncio.run(
        validate_candidate_after_agent(
            client,
            session_id="session-id",
            candidate_id="approved-candidate-id",
            request_id="m14-post-trial-validation",
        )
    )
    assert evidence["correctness"] == "passed"
    assert client.calls == [
        (
            "validate",
            {
                "session_id": "session-id",
                "candidate_id": "approved-candidate-id",
                "request_id": "m14-post-trial-validation",
            },
        )
    ]


def test_independent_holdout_is_hash_checked_and_not_agent_visible() -> None:
    manifest = EvaluationManifest.model_validate_json(
        (ROOT / "evaluation" / "tasks" / "evaluation-manifest.json").read_bytes()
    )
    task = next(
        item
        for item in manifest.tasks
        if item.title == "Filter and group event records"
    )
    result = verify_independent_holdout(
        task, ROOT / "evaluation" / "tasks" / "data_processing"
    )
    assert set(result) == {"optimization_sha256", "holdout_sha256", "final_sha256"}
    assert len(set(result.values())) == 3
