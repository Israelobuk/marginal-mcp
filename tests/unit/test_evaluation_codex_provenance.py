from __future__ import annotations

import subprocess
from unittest.mock import patch

import pytest

from marginal_evaluation.codex import (
    require_chatgpt_subscription_auth,
    resolved_model_version,
)


def test_resolved_model_version_uses_provider_reported_completion_metadata() -> None:
    events = (
        {"type": "thread.started", "thread_id": "thread-1", "model": "alias"},
        {
            "type": "turn.completed",
            "usage": {"input_tokens": 3, "output_tokens": 2},
            "resolved_model_version": "gpt-6-luna-2026-11-30",
        },
    )

    assert resolved_model_version(events) == "gpt-6-luna-2026-11-30"


def test_resolved_model_version_accepts_explicit_provider_version_metadata() -> None:
    events = (
        {
            "type": "turn.completed",
            "usage": {"model_version": "gpt-6-luna-2026-11-30"},
        },
    )

    assert resolved_model_version(events) == "gpt-6-luna-2026-11-30"


def test_resolved_model_version_is_unavailable_without_completed_turn_metadata() -> (
    None
):
    events = (
        {"type": "thread.started", "thread_id": "thread-1"},
        {"type": "turn.completed", "usage": {"input_tokens": 3}},
    )

    assert resolved_model_version(events) is None


def test_requested_model_alias_is_not_used_as_the_resolved_version() -> None:
    events = ({"type": "turn.completed", "model": "gpt-6-luna"},)

    assert resolved_model_version(events) is None


def test_resolved_model_version_rejects_conflicting_or_oversized_values() -> None:
    conflicting = (
        {
            "type": "turn.completed",
            "model": "gpt-6-luna-build-a",
            "usage": {"model": "gpt-6-luna-build-b"},
        },
    )
    oversized = ({"type": "turn.completed", "model_version": "x" * 201},)

    assert resolved_model_version(conflicting) is None
    assert resolved_model_version(oversized) is None


def test_subscription_auth_accepts_chatgpt_login_without_exposing_output() -> None:
    completed = subprocess.CompletedProcess(
        args=["codex", "login", "status"],
        returncode=0,
        stdout="Logged in using ChatGPT\n",
        stderr="",
    )
    with patch("marginal_evaluation.codex.subprocess.run", return_value=completed):
        require_chatgpt_subscription_auth()


def test_subscription_auth_accepts_chatgpt_status_on_stderr() -> None:
    completed = subprocess.CompletedProcess(
        args=["codex", "login", "status"],
        returncode=0,
        stdout="",
        stderr="WARNING: PATH alias unavailable\nLogged in using ChatGPT\n",
    )
    with patch("marginal_evaluation.codex.subprocess.run", return_value=completed):
        require_chatgpt_subscription_auth()


def test_subscription_auth_rejects_api_login_and_api_key_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api_login = subprocess.CompletedProcess(
        args=["codex", "login", "status"],
        returncode=0,
        stdout="Logged in using API key",
        stderr="",
    )
    with (
        patch("marginal_evaluation.codex.subprocess.run", return_value=api_login),
        pytest.raises(PermissionError, match="requires a verified ChatGPT login"),
    ):
        require_chatgpt_subscription_auth()

    monkeypatch.setenv("OPENAI_API_KEY", "redacted-test-value")
    with (
        patch("marginal_evaluation.codex.subprocess.run") as run,
        pytest.raises(PermissionError, match="forbids API-key environment"),
    ):
        require_chatgpt_subscription_auth()
    run.assert_not_called()

    monkeypatch.delenv("OPENAI_API_KEY")
    monkeypatch.setenv("CODEX_API_KEY", "")
    with (
        patch("marginal_evaluation.codex.subprocess.run") as run,
        pytest.raises(PermissionError, match="forbids API-key environment"),
    ):
        require_chatgpt_subscription_auth()
    run.assert_not_called()


def test_subscription_auth_fails_closed_when_status_cannot_be_checked() -> None:
    with (
        patch(
            "marginal_evaluation.codex.subprocess.run",
            side_effect=subprocess.TimeoutExpired("codex login status", 10),
        ),
        pytest.raises(
            PermissionError, match="cannot verify ChatGPT subscription authentication"
        ),
    ):
        require_chatgpt_subscription_auth()


def test_subscription_auth_rejects_ambiguous_status_without_leaking_output() -> None:
    completed = subprocess.CompletedProcess(
        args=["codex", "login", "status"],
        returncode=0,
        stdout="Logged in using ChatGPT\nLogged in using API key sk-test-secret",
        stderr="",
    )
    with (
        patch("marginal_evaluation.codex.subprocess.run", return_value=completed),
        pytest.raises(PermissionError) as exc_info,
    ):
        require_chatgpt_subscription_auth()

    assert "sk-test-secret" not in str(exc_info.value)
