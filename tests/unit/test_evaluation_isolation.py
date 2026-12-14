from __future__ import annotations

import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest

from marginal_evaluation.isolation import (
    TemporaryPermissionProfile,
    _clean_environment,
    evaluation_protected_paths,
    temporary_m10_permission_profile,
    verify_mxc_deny_read,
)


def test_mxc_environment_preserves_required_windows_system_drive(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("SystemDrive", "C:")
    monkeypatch.setenv("SECRET_TOKEN", "must-not-be-forwarded")

    environment = _clean_environment()

    assert environment["SystemDrive"] == "C:"
    assert "SECRET_TOKEN" not in environment


def test_temporary_profile_is_deny_root_network_off_and_removed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    codex_home = tmp_path / "codex-home"
    codex_home.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(codex_home))

    with temporary_m10_permission_profile("marginal_m10_abc123") as profile:
        contents = profile.path.read_text(encoding="utf-8")
        assert profile.path.parent == codex_home
        assert profile.sha256
        assert 'default_permissions = "marginal_m10_abc123"' in contents
        assert '":root" = "deny"' in contents
        assert '":minimal" = "read"' in contents
        assert '":tmpdir" = "deny"' in contents
        assert '":slash_tmp" = "deny"' in contents
        assert '"." = "write"' in contents
        assert "enabled = false" in contents
        assert "api_key" not in contents

    assert not profile.path.exists()


def test_linux_trial_profile_uses_codex_bubblewrap_without_mxc(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    codex_home = tmp_path / "codex-home"
    codex_home.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(codex_home))

    with temporary_m10_permission_profile(
        "marginal_m14_abc123", platform="posix"
    ) as profile:
        contents = profile.path.read_text(encoding="utf-8")
        assert "use_legacy_landlock = false" in contents
        assert "prefer_mxc" not in contents
        assert '":root" = "deny"' in contents
        assert '":minimal" = "read"' in contents
        assert '"." = "write"' in contents
        assert "enabled = false" in contents


def test_profile_refuses_existing_path_without_overwriting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    codex_home = tmp_path / "codex-home"
    codex_home.mkdir()
    monkeypatch.setenv("CODEX_HOME", str(codex_home))
    profile_path = codex_home / "marginal_m10_duplicate.config.toml"
    profile_path.write_text("user data", encoding="utf-8")

    with (
        pytest.raises(FileExistsError),
        temporary_m10_permission_profile("marginal_m10_duplicate"),
    ):
        pytest.fail("existing profile must not be opened")

    assert profile_path.read_text(encoding="utf-8") == "user data"


def test_evaluation_protected_paths_cover_holdouts_final_and_scorer() -> None:
    repository_root = Path(__file__).resolve().parents[2]

    protected = evaluation_protected_paths(repository_root)
    names = {path.as_posix() for path in protected}

    assert any(path.endswith("/src/marginal_evaluation/scoring.py") for path in names)
    assert any(
        path.endswith("/evaluation/tasks/evaluation-manifest.json") for path in names
    )
    assert sum("/holdout/" in path for path in names) >= 6
    assert sum("/final_evaluation/" in path for path in names) >= 6


def test_mxc_canary_runs_from_trial_workspace_and_checks_all_targets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("marginal_evaluation.isolation._HOST_OS_NAME", "nt")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "empty-codex-home"))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    protected = tmp_path / "repository" / "holdout.json"
    protected.parent.mkdir()
    protected.write_text("canary fixture", encoding="utf-8")
    profile = TemporaryPermissionProfile(
        name="marginal_m10_test", path=tmp_path / "profile.config.toml", sha256="abc123"
    )
    completed = subprocess.CompletedProcess(
        args=[],
        returncode=0,
        stdout=(
            f"MARGINAL_M10_CWD={workspace.resolve()}\nMARGINAL_M10_CANARY_DENIED\n"
        ),
        stderr="",
    )
    version = subprocess.CompletedProcess(
        args=[], returncode=0, stdout="codex-cli 0.177.3\n", stderr=""
    )
    with patch(
        "marginal_evaluation.isolation.subprocess.run",
        side_effect=(version, completed),
    ) as run:
        evidence = verify_mxc_deny_read(
            "codex",
            profile,
            workspace,
            (protected,),
        )

    command = run.call_args_list[1].args[0]
    assert command[command.index("-C") + 1] == str(workspace.resolve())
    assert command.index("-C") > command.index("sandbox")
    assert command[-4:-1] == ["cmd.exe", "/d", "/c"]
    assert command[-1].endswith(".cmd")
    assert evidence["backend"] == "mxc"
    assert evidence["codex_cli_version"] == "0.177.3"
    assert evidence["protected_path_count"] == 2
    assert evidence["canary"] == "denied"
    assert not tuple(workspace.glob(".marginal-m10-canary-*.cmd"))


def test_mxc_canary_fails_closed_if_any_protected_path_is_readable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("marginal_evaluation.isolation._HOST_OS_NAME", "nt")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "empty-codex-home"))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    protected = tmp_path / "repository" / "scoring.py"
    protected.parent.mkdir()
    protected.write_text("scorer", encoding="utf-8")
    profile = TemporaryPermissionProfile(
        name="marginal_m10_test", path=tmp_path / "profile.config.toml", sha256="abc123"
    )
    version = subprocess.CompletedProcess(
        args=[], returncode=0, stdout="codex-cli 0.177.3\n", stderr=""
    )
    readable = subprocess.CompletedProcess(
        args=[],
        returncode=17,
        stdout=(
            f"MARGINAL_M10_CWD={workspace.resolve()}\nMARGINAL_M10_CANARY_READABLE\n"
        ),
        stderr="",
    )
    with (
        patch(
            "marginal_evaluation.isolation.subprocess.run",
            side_effect=(version, readable),
        ),
        pytest.raises(PermissionError, match="canary failed closed"),
    ):
        verify_mxc_deny_read("codex", profile, workspace, (protected,))


def test_mxc_canary_rejects_unsupported_cli_before_sandbox_launch(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("marginal_evaluation.isolation._HOST_OS_NAME", "nt")
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "empty-codex-home"))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    protected = tmp_path / "repository" / "holdout.json"
    protected.parent.mkdir()
    protected.write_text("fixture", encoding="utf-8")
    profile = TemporaryPermissionProfile(
        name="marginal_m10_test", path=tmp_path / "profile.config.toml", sha256="abc123"
    )
    old_version = subprocess.CompletedProcess(
        args=[], returncode=0, stdout="codex-cli 0.157.1\n", stderr=""
    )
    with (
        patch(
            "marginal_evaluation.isolation.subprocess.run", return_value=old_version
        ) as run,
        pytest.raises(PermissionError, match="0.162.0 or newer"),
    ):
        verify_mxc_deny_read("codex", profile, workspace, (protected,))

    run.assert_called_once()


def test_linux_canary_uses_codex_sandbox_and_requires_read_denial(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "empty-codex-home"))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    protected = tmp_path / "repository" / "holdout.json"
    protected.parent.mkdir()
    protected.write_text("fixture", encoding="utf-8")
    profile = TemporaryPermissionProfile(
        name="marginal_m14_test", path=tmp_path / "profile.config.toml", sha256="abc123"
    )
    version = subprocess.CompletedProcess(
        args=[], returncode=0, stdout="codex-cli 0.177.4\n", stderr=""
    )
    denied = subprocess.CompletedProcess(
        args=[],
        returncode=0,
        stdout=(
            f"MARGINAL_M10_CWD={workspace.resolve()}\nMARGINAL_M10_CANARY_DENIED\n"
        ),
        stderr="",
    )
    with patch(
        "marginal_evaluation.isolation.subprocess.run",
        side_effect=(version, denied),
    ) as run:
        evidence = verify_mxc_deny_read(
            "codex", profile, workspace, (protected,), platform="posix"
        )

    command = run.call_args_list[1].args[0]
    assert 'windows.sandbox="mxc"' not in command
    assert command[command.index("sandbox") + 1] == "--include-managed-config"
    assert str(protected.resolve()) in command
    assert "python3" in command
    assert not Path(command[-1]).exists()
    assert not (workspace / ".marginal-m10-write-canary").exists()
    assert evidence["backend"] == "codex-linux-bubblewrap-seccomp"
    assert evidence["canary"] == "denied"


def test_linux_canary_fails_closed_when_read_is_not_denied(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("CODEX_HOME", str(tmp_path / "empty-codex-home"))
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    protected = tmp_path / "holdout.json"
    protected.write_text("fixture", encoding="utf-8")
    profile = TemporaryPermissionProfile(
        name="marginal_m14_test", path=tmp_path / "profile.config.toml", sha256="abc123"
    )
    version = subprocess.CompletedProcess(
        args=[], returncode=0, stdout="codex-cli 0.177.4\n", stderr=""
    )
    readable = subprocess.CompletedProcess(
        args=[],
        returncode=0,
        stdout=f"MARGINAL_M10_CWD={workspace.resolve()}\nMARGINAL_M10_CANARY_READABLE\n",
        stderr="",
    )
    with (
        patch(
            "marginal_evaluation.isolation.subprocess.run",
            side_effect=(version, readable),
        ),
        pytest.raises(PermissionError, match="canary failed closed"),
    ):
        verify_mxc_deny_read(
            "codex", profile, workspace, (protected,), platform="posix"
        )
