"""Codex CLI adapter for explicitly authorized, isolated research trials.

Importing this module never starts a client. The runner uses argv lists (never a
shell), fixed sandbox flags, bounded wall time and a fresh workspace per trial.
The Codex sandbox is additional defense in depth, not a complete OS sandbox.
"""

from __future__ import annotations

import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from marginal_evaluation.v1 import (
    AgentConfiguration,
    ConditionArm,
    EvaluationBudget,
    ExperimentalCondition,
)

_MAX_TRACE_BYTES = 20_000_000
_SECRET_ASSIGNMENT = re.compile(
    r"(?i)(api[_-]?key|access[_-]?token|refresh[_-]?token|secret|password|authorization|cookie)\s*[:=]\s*([^\s,;]+)"
)
_SECRET_VALUE = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})\b|\bBearer\s+[A-Za-z0-9._~+/-]{16,}=*",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class CodexRun:
    returncode: int
    timed_out: bool
    events: tuple[dict[str, object], ...]
    stdout_bytes: int
    stderr: str
    input_tokens: int | None
    output_tokens: int | None
    token_budget_exceeded: bool = False
    client_error: str | None = None
    resolved_model_version: str | None = None


def _redact(value: object) -> object:
    if isinstance(value, dict):
        clean: dict[str, object] = {}
        for key, item in value.items():
            if re.search(
                r"api[_-]?key|token|secret|password|authorization|cookie|credential",
                key,
                re.IGNORECASE,
            ):
                clean[key] = "[REDACTED]"
            else:
                clean[key] = _redact(item)
        return clean
    if isinstance(value, list):
        return [_redact(item) for item in value]
    if isinstance(value, str):
        return _SECRET_VALUE.sub(
            "[REDACTED]", _SECRET_ASSIGNMENT.sub(r"\1=[REDACTED]", value)
        )
    return value


def parse_codex_jsonl(
    payload: bytes,
) -> tuple[tuple[dict[str, object], ...], int | None, int | None]:
    """Parse bounded Codex JSONL, retaining redacted event evidence and usage."""
    if len(payload) > _MAX_TRACE_BYTES:
        raise ValueError("Codex trace exceeds the 20 MB retention limit")
    events: list[dict[str, object]] = []
    input_tokens: int | None = None
    output_tokens: int | None = None
    for line_number, line in enumerate(payload.splitlines(), start=1):
        if not line:
            continue
        try:
            event = json.loads(line)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError(
                f"Codex emitted malformed JSONL at line {line_number}"
            ) from exc
        if not isinstance(event, dict):
            raise TypeError(f"Codex event at line {line_number} must be an object")
        safe_event = _redact(event)
        assert isinstance(safe_event, dict)
        events.append(safe_event)
        if event.get("type") == "turn.completed":
            usage = event.get("usage")
            if isinstance(usage, dict):
                inp = usage.get("input_tokens")
                out = usage.get("output_tokens")
                if isinstance(inp, int) and inp >= 0:
                    input_tokens = inp if input_tokens is None else input_tokens + inp
                if isinstance(out, int) and out >= 0:
                    output_tokens = (
                        out if output_tokens is None else output_tokens + out
                    )
    return tuple(events), input_tokens, output_tokens


def resolved_model_version(events: tuple[dict[str, object], ...]) -> str | None:
    """Return one provider-reported model id from successful turn metadata.

    The requested model alias is deliberately not used as a substitute. Older
    Codex JSONL event schemas do not report the effective provider model; in that
    case callers must retain ``None`` and treat exact model provenance as
    unavailable.
    """
    reported: set[str] = set()
    for event in events:
        if event.get("type") != "turn.completed":
            continue
        for key in ("resolved_model_version", "model_version"):
            value = event.get(key)
            if isinstance(value, str) and value.strip() and len(value) <= 200:
                reported.add(value.strip())
        usage = event.get("usage")
        if isinstance(usage, dict):
            for key in ("resolved_model_version", "model_version"):
                value = usage.get(key)
                if isinstance(value, str) and value.strip() and len(value) <= 200:
                    reported.add(value.strip())
    if len(reported) == 1:
        return reported.pop()
    return None


def require_chatgpt_subscription_auth(
    executable: str = "codex", *, timeout_seconds: float = 10.0
) -> None:
    """Fail closed unless the CLI uses the existing ChatGPT subscription.

    This local status check does not contact the model endpoint. API-key
    environment variables are rejected before checking the CLI's stored login,
    and raw command output is never returned or persisted.
    """
    if timeout_seconds <= 0 or timeout_seconds > 30:
        raise ValueError("authentication status timeout must be between 0 and 30s")
    if any(name in os.environ for name in ("OPENAI_API_KEY", "CODEX_API_KEY")):
        raise PermissionError(
            "subscription-only execution forbids API-key environment variables"
        )
    environment = {"PATH": os.environ.get("PATH", "")}
    for name in (
        "CODEX_HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "SYSTEMROOT",
        "WINDIR",
        "TEMP",
        "TMP",
    ):
        value = os.environ.get(name)
        if value:
            environment[name] = value
    try:
        result = subprocess.run(
            [executable, "login", "status"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            shell=False,
            env=environment,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise PermissionError(
            "cannot verify ChatGPT subscription authentication"
        ) from exc
    status_lines = {
        line.strip().casefold()
        for stream in (result.stdout, result.stderr)
        for line in stream.splitlines()
        if line.strip()
    }
    combined_status = f"{result.stdout}\n{result.stderr}".casefold()
    if (
        result.returncode != 0
        or "logged in using chatgpt" not in status_lines
        or "logged in using api key" in combined_status
    ):
        raise PermissionError(
            "subscription-only execution requires a verified ChatGPT login"
        )


def verify_codex_client_version(executable: str, expected_version: str) -> str:
    """Verify the pinned Codex binary reports the exact reviewed client version."""
    if not expected_version.strip() or len(expected_version) > 200:
        raise ValueError("expected Codex client version is invalid")
    try:
        result = subprocess.run(
            [executable, "--version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise PermissionError("cannot verify the pinned Codex client version") from exc
    if result.returncode != 0:
        raise PermissionError("pinned Codex client version check failed")
    actual = result.stdout.strip()
    if actual != expected_version:
        raise PermissionError("Codex client version differs from the reviewed version")
    return actual


def _toml_string(value: str) -> str:
    return json.dumps(value, ensure_ascii=True)


def command_for(
    agent: AgentConfiguration,
    workspace: Path,
    *,
    executable: str,
    reasoning_effort: str,
    marginal_mcp: dict[str, object] | None,
    permission_profile: str,
    platform: str | None = None,
) -> list[str]:
    """Build a constrained CLI invocation; B receives one explicit MCP server."""
    if agent.agent_kind != "model_agent" or not agent.model_name:
        raise ValueError("Codex adapter requires a model-agent configuration")
    if reasoning_effort not in {"low", "medium", "high", "xhigh"}:
        raise ValueError("unsupported Codex reasoning effort")
    if not re.fullmatch(r"marginal_m(?:10|14)_[a-z0-9_-]{1,64}", permission_profile):
        raise ValueError(
            "evaluation requires a host-created isolated permission profile"
        )
    args = [
        executable,
        "--profile",
        permission_profile,
        "exec",
        "--json",
        "--ephemeral",
        "--ignore-user-config",
        "--cd",
        os.fspath(workspace),
        "--model",
        agent.model_name,
        "--config",
        f"model_reasoning_effort={reasoning_effort}",
    ]
    if (platform or os.name) == "nt":
        args[3:3] = ["--config", 'windows.sandbox="mxc"']
    if marginal_mcp is not None:
        name = marginal_mcp.get("name", "marginal")
        command = marginal_mcp.get("command")
        server_args = marginal_mcp.get("args")
        disabled_tools = marginal_mcp.get("disabled_tools", [])
        if (
            name != "marginal"
            or not isinstance(command, str)
            or not command
            or not isinstance(server_args, list)
            or not isinstance(disabled_tools, list)
        ):
            raise ValueError(
                "MCP adapter config must name a host-selected marginal command and args list"
            )
        if any(not isinstance(item, str) or "\x00" in item for item in server_args):
            raise ValueError("MCP server arguments must be strings")
        if any(
            not isinstance(item, str) or not item or "\x00" in item
            for item in disabled_tools
        ) or len(disabled_tools) != len(set(disabled_tools)):
            raise ValueError("MCP disabled tool names must be unique strings")
        args.extend(("--config", "mcp_servers.marginal.enabled=true"))
        args.extend(
            ("--config", f"mcp_servers.marginal.command={_toml_string(command)}")
        )
        args.extend(
            ("--config", f"mcp_servers.marginal.args={json.dumps(server_args)}")
        )
        if disabled_tools:
            args.extend(
                (
                    "--config",
                    f"mcp_servers.marginal.disabled_tools={json.dumps(disabled_tools)}",
                )
            )
    return args


def command_for_condition(
    condition: ExperimentalCondition,
    workspace: Path,
    *,
    executable: str,
    reasoning_effort: str,
    marginal_mcp: dict[str, object] | None,
    skill_installed: bool,
    permission_profile: str,
    platform: str | None = None,
) -> list[str]:
    """Enforce the A/B capability difference before creating a client process."""
    if condition.arm == ConditionArm.C:
        raise ValueError("Condition C uses its deterministic implementation, not Codex")
    if condition.arm == ConditionArm.A and (
        marginal_mcp is not None or skill_installed
    ):
        raise ValueError("Condition A must not receive Marginal MCP or its skill")
    if condition.arm == ConditionArm.B and marginal_mcp is None:
        raise ValueError("Condition B requires the explicit Marginal MCP server")
    if condition.arm == ConditionArm.B and skill_installed:
        raise ValueError(
            "Condition B must expose Marginal through MCP without a discovery prompt"
        )
    if (
        condition.arm == ConditionArm.B
        and permission_profile.startswith("marginal_m14_")
        and (marginal_mcp or {}).get("disabled_tools") != ["validate"]
    ):
        raise ValueError(
            "M14 Condition B must disable holdout validation during agent execution"
        )
    return command_for(
        condition.agent,
        workspace,
        executable=executable,
        reasoning_effort=reasoning_effort,
        marginal_mcp=marginal_mcp,
        permission_profile=permission_profile,
        platform=platform,
    )


def _terminate(process: subprocess.Popen[bytes]) -> None:
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill.exe", "/PID", str(process.pid), "/T", "/F"],
                capture_output=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            process.kill()
    else:
        try:
            kill_process_group = getattr(os, "killpg", None)
            signal_number = getattr(signal, "SIGKILL", signal.SIGTERM)
            if kill_process_group is None:
                process.terminate()
            else:
                kill_process_group(process.pid, signal_number)
        except (OSError, ProcessLookupError):
            process.kill()


def _drain_limited(
    stream: object, destination: bytearray, exceeded: threading.Event
) -> None:
    if not hasattr(stream, "read"):
        exceeded.set()
        return
    while chunk := stream.read(64 * 1024):
        remaining = _MAX_TRACE_BYTES - len(destination)
        destination.extend(chunk[: max(0, remaining)])
        if len(chunk) > remaining:
            exceeded.set()


def _send_prompt(stream: object, prompt: bytes) -> None:
    if not hasattr(stream, "write") or not hasattr(stream, "close"):
        return
    try:
        stream.write(prompt)
    except (BrokenPipeError, OSError):
        pass
    finally:
        stream.close()


def run_codex(
    condition: ExperimentalCondition,
    workspace: Path,
    prompt: str,
    budget: EvaluationBudget,
    *,
    executable: str = "codex",
    reasoning_effort: str = "medium",
    marginal_mcp: dict[str, object] | None = None,
    skill_installed: bool = False,
    permission_profile: str,
) -> CodexRun:
    """Run one already host-authorized trial; this function can incur model cost.

    The CLI has no documented hard token ceiling. Token/cost limits are checked
    against reliable usage after the process ends; wall-clock timeout is enforced
    while it runs. Callers must reserve explicit cost headroom before invocation.
    """
    if not prompt.strip() or len(prompt) > 20_000:
        raise ValueError("trial prompt must be non-empty and bounded")
    if not workspace.is_dir() or workspace.is_symlink():
        raise ValueError("Codex working directory must be a real workspace directory")
    command = command_for_condition(
        condition,
        workspace,
        executable=executable,
        reasoning_effort=reasoning_effort,
        marginal_mcp=marginal_mcp,
        skill_installed=skill_installed,
        permission_profile=permission_profile,
    )
    environment = {"PATH": os.environ.get("PATH", "")}
    for key in (
        "CODEX_HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "SYSTEMROOT",
        "WINDIR",
        "TEMP",
        "TMP",
    ):
        value = os.environ.get(key)
        if value:
            environment[key] = value
    if sys.platform == "win32":
        creationflags = subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        creationflags = 0
    process = subprocess.Popen(
        command,
        cwd=workspace,
        env=environment,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        shell=False,
        start_new_session=os.name != "nt",
        creationflags=creationflags,
    )
    if process.stdin is None or process.stdout is None or process.stderr is None:
        _terminate(process)
        raise RuntimeError("Codex process streams were not created")
    stdout_buffer = bytearray()
    stderr_buffer = bytearray()
    exceeded = threading.Event()
    readers = (
        threading.Thread(
            target=_drain_limited,
            args=(process.stdout, stdout_buffer, exceeded),
            daemon=True,
        ),
        threading.Thread(
            target=_drain_limited,
            args=(process.stderr, stderr_buffer, exceeded),
            daemon=True,
        ),
    )
    for reader in readers:
        reader.start()
    start_monotonic = time.monotonic()
    prompt_sender = threading.Thread(
        target=_send_prompt,
        args=(process.stdin, prompt.encode("utf-8")),
        daemon=True,
    )
    prompt_sender.start()
    timed_out = False
    deadline = start_monotonic + budget.max_runtime_seconds
    while process.poll() is None:
        if exceeded.is_set():
            _terminate(process)
            process.wait()
            break
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            timed_out = True
            _terminate(process)
            process.wait()
            break
        exceeded.wait(min(remaining, 0.05))
    process.wait()
    for reader in readers:
        reader.join(timeout=5)
    prompt_sender.join(timeout=1)
    if any(reader.is_alive() for reader in readers):
        _terminate(process)
        raise RuntimeError("Codex output streams did not close after process exit")
    if exceeded.is_set():
        raise ValueError("Codex trace exceeds the 20 MB retention limit")
    stdout = bytes(stdout_buffer)
    stderr = bytes(stderr_buffer)
    events, input_tokens, output_tokens = parse_codex_jsonl(stdout)
    stderr_text = _redact(stderr.decode("utf-8", errors="replace")[:20_000])
    assert isinstance(stderr_text, str)
    total_tokens = (
        None
        if input_tokens is None or output_tokens is None
        else input_tokens + output_tokens
    )
    return CodexRun(
        returncode=process.returncode if process.returncode is not None else -1,
        timed_out=timed_out,
        events=events,
        stdout_bytes=len(stdout),
        stderr=stderr_text,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        token_budget_exceeded=(
            total_tokens is not None and total_tokens > budget.max_tokens_per_trial
        ),
        resolved_model_version=resolved_model_version(events),
    )
