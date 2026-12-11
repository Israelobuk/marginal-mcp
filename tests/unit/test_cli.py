from __future__ import annotations

import builtins
import hashlib
import json
import tomllib
from pathlib import Path

from marginal.__main__ import main
from marginal.commands import doctor


def _draft(root: Path) -> Path:
    (root / "candidate.py").write_text(
        "def execute(value): return value\n", encoding="utf-8"
    )
    (root / "inputs.json").write_text(
        '[{"id":"one","input":1,"expected":1}]\n', encoding="utf-8"
    )
    draft = {
        "protocol_version": 1,
        "workload_id": "cli-test-v1",
        "description": "CLI acceptance workload",
        "candidates": {"candidate": ["candidate.py"]},
        "entrypoints": {"candidate": "candidate.py"},
        "data": [{"path": "inputs.json"}],
        "configurations": {},
        "splits": {"optimization": "inputs.json"},
        "warmups": 0,
        "repetitions": 1,
        "max_repetitions": 10,
        "seed": 1,
        "evaluator": {"type": "exact"},
        "metrics": {"function_latency_ms": "ms"},
    }
    spec = root / "draft.json"
    spec.write_text(json.dumps(draft), encoding="utf-8")
    return spec


def test_init_does_not_overwrite_project_configuration(tmp_path: Path, capsys) -> None:
    assert main(["init", "--project-root", str(tmp_path)]) == 0
    config = tmp_path / ".marginal" / "config.toml"
    original = config.read_text(encoding="utf-8")
    assert 'workspace_roots = [".."]' in original
    assert (tmp_path / ".marginal" / "workloads").is_dir()

    assert main(["init", "--project-root", str(tmp_path)]) == 1
    assert config.read_text(encoding="utf-8") == original
    assert "already exists" in capsys.readouterr().out


def test_doctor_accepts_a_fresh_project_without_approved_workloads(
    tmp_path: Path,
) -> None:
    assert main(["init", "--project-root", str(tmp_path)]) == 0
    messages, exit_code = doctor(tmp_path / ".marginal" / "config.toml")

    assert exit_code == 0
    assert any(
        "no approved workloads configured yet" in message for message in messages
    )
    assert any("optional check skipped" in message for message in messages)


def test_prepare_and_explicit_approval_pin_exact_hash(
    tmp_path: Path, monkeypatch, capsys
) -> None:
    spec = _draft(tmp_path)
    assert main(["init", "--project-root", str(tmp_path)]) == 0
    prepared_path = tmp_path / "cli-test-v1.manifest.json"
    assert (
        main(
            [
                "prepare",
                str(spec),
                "--project-root",
                str(tmp_path),
            ]
        )
        == 0
    )
    prepared = json.loads(prepared_path.read_text(encoding="utf-8"))
    assert prepared["candidates"]["candidate"][0]["sha256"]
    prepare_output = capsys.readouterr().out
    assert "No code was executed" in prepare_output
    assert "Execution adapter: python" in prepare_output
    assert "Maximum repetitions: 10" in prepare_output

    answer = "APPROVE cli-test-v1"
    monkeypatch.setattr(builtins, "input", lambda _prompt: answer)
    config = tmp_path / ".marginal" / "config.toml"
    assert main(["approve", str(prepared_path), "--config", str(config)]) == 0
    approval_output = capsys.readouterr().out
    assert "Host execution backend: python" in approval_output
    assert "candidate Python runs as the current user" in approval_output
    approved = config.read_text(encoding="utf-8")
    pinned = tomllib.loads(approved)["approved_manifests"][0]
    assert pinned["path"] == str(prepared_path.resolve())
    assert pinned["sha256"] == hashlib.sha256(prepared_path.read_bytes()).hexdigest()

    workloads = main(["workloads", "--config", str(config)])
    assert workloads == 0
    output = capsys.readouterr().out
    assert '"workload_id": "cli-test-v1"' in output
    assert '"approval_status": "approved"' in output


def test_approve_requires_exact_confirmation(tmp_path: Path, monkeypatch) -> None:
    spec = _draft(tmp_path)
    assert main(["init", "--project-root", str(tmp_path)]) == 0
    assert main(["prepare", str(spec), "--project-root", str(tmp_path)]) == 0
    monkeypatch.setattr(builtins, "input", lambda _prompt: "yes")
    config = tmp_path / ".marginal" / "config.toml"
    assert (
        main(
            [
                "approve",
                str(tmp_path / "cli-test-v1.manifest.json"),
                "--config",
                str(config),
            ]
        )
        == 1
    )
    assert "approved_manifests" not in config.read_text(encoding="utf-8")


def test_approve_rejects_manifest_adapter_outside_host_policy(tmp_path: Path) -> None:
    spec = _draft(tmp_path)
    assert main(["init", "--project-root", str(tmp_path)]) == 0
    assert main(["prepare", str(spec), "--project-root", str(tmp_path)]) == 0
    config = tmp_path / ".marginal" / "config.toml"
    config.write_text(
        'workspace_roots = [".."]\n'
        'database_path = "history.duckdb"\n\n'
        '[execution]\nbackend = "docker"\n\n'
        "[execution.docker]\n"
        f'image = "python:3@sha256:{"0" * 64}"\n',
        encoding="utf-8",
    )

    assert (
        main(
            [
                "approve",
                str(tmp_path / "cli-test-v1.manifest.json"),
                "--config",
                str(config),
            ]
        )
        == 1
    )
    assert "approved_manifests" not in config.read_text(encoding="utf-8")
