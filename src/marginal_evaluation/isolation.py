"""Codex MXC profile lifecycle and M10 deny-read preflight."""

from __future__ import annotations

import hashlib
import json
import os

_HOST_OS_NAME = os.name
import re
import shutil
import subprocess
import tempfile
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

_PROFILE_NAME = re.compile(r"marginal_m(?:10|14)_[a-z0-9_-]{1,64}\Z")
_MINIMUM_MXC_VERSION = (0, 162, 0)
_VERSION_PATTERN = re.compile(r"\b(\d+)\.(\d+)\.(\d+)\b")


@dataclass(frozen=True)
class TemporaryPermissionProfile:
    name: str
    path: Path
    sha256: str


def _is_link(path: Path) -> bool:
    is_junction = getattr(path, "is_junction", None)
    return path.is_symlink() or bool(is_junction and is_junction())


def _codex_home() -> Path:
    configured = os.environ.get("CODEX_HOME")
    home = Path(configured).expanduser() if configured else Path.home() / ".codex"
    if _is_link(home) or not home.is_dir():
        raise PermissionError("Codex home must be an existing real directory")
    return home.resolve(strict=True)


@contextmanager
def temporary_m10_permission_profile(
    profile_name: str, *, platform: str | None = None
) -> Iterator[TemporaryPermissionProfile]:
    """Create an exclusive, zero-secret, platform-aware trial profile."""
    if not _PROFILE_NAME.fullmatch(profile_name):
        raise ValueError("invalid M10 permission profile name")
    home = _codex_home()
    path = home / f"{profile_name}.config.toml"
    selected_platform = platform or _HOST_OS_NAME
    if selected_platform not in {"nt", "posix"}:
        raise PermissionError("unsupported operating system for Codex isolation")
    windows = selected_platform == "nt"
    content = (
        f'default_permissions = "{profile_name}"\n'
        "\n"
        "[features]\n"
        + ("prefer_mxc = true\n" if windows else "use_legacy_landlock = false\n")
        + "\n"
        f"[permissions.{profile_name}]\n"
        'extends = ":workspace"\n'
        "\n"
        f"[permissions.{profile_name}.filesystem]\n"
        '":root" = "deny"\n'
        '":minimal" = "read"\n'
        '":tmpdir" = "deny"\n'
        '":slash_tmp" = "deny"\n'
        "\n"
        f'[permissions.{profile_name}.filesystem.":workspace_roots"]\n'
        '"." = "write"\n'
        "\n"
        f"[permissions.{profile_name}.network]\n"
        "enabled = false\n"
    ).encode()
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    descriptor = os.open(path, flags, 0o600)
    try:
        with os.fdopen(descriptor, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
    except BaseException:
        path.unlink(missing_ok=True)
        raise
    profile = TemporaryPermissionProfile(
        name=profile_name,
        path=path,
        sha256=hashlib.sha256(content).hexdigest(),
    )
    try:
        yield profile
    finally:
        if _is_link(path) or not path.is_file():
            raise PermissionError("temporary Codex permission profile changed type")
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != profile.sha256:
            raise PermissionError("temporary Codex permission profile was modified")
        path.unlink()


def _clean_environment() -> dict[str, str]:
    environment = {"PATH": os.environ.get("PATH", "")}
    for name in (
        "CODEX_HOME",
        "USERPROFILE",
        "APPDATA",
        "LOCALAPPDATA",
        "SYSTEMROOT",
        "SystemDrive",
        "WINDIR",
        "TEMP",
        "TMP",
    ):
        value = os.environ.get(name)
        if value:
            environment[name] = value
    return environment


def _codex_version(executable: str, timeout_seconds: float) -> str:
    try:
        result = subprocess.run(
            [executable, "--version"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            shell=False,
            env=_clean_environment(),
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise PermissionError("cannot verify Codex CLI version for MXC") from exc
    match = _VERSION_PATTERN.search(result.stdout)
    if result.returncode != 0 or match is None:
        raise PermissionError("Codex CLI version is unavailable for MXC")
    version = tuple(int(part) for part in match.groups())
    if version < _MINIMUM_MXC_VERSION:
        raise PermissionError("MXC isolation requires Codex CLI 0.162.0 or newer")
    return ".".join(str(part) for part in version)


def evaluation_protected_paths(repository_root: Path) -> tuple[Path, ...]:
    """Return host-resolved task holdouts and evaluator scoring files to deny."""
    root = repository_root.resolve(strict=True)
    task_root = root / "evaluation" / "tasks"
    scorer = root / "src" / "marginal_evaluation" / "scoring.py"
    manifest = task_root / "evaluation-manifest.json"
    if not task_root.is_dir() or not scorer.is_file() or not manifest.is_file():
        raise PermissionError("M10 isolation targets are missing from the repository")
    protected = [scorer.resolve(strict=True), manifest.resolve(strict=True)]
    protected_directories = 0
    for directory in task_root.rglob("*"):
        if not directory.is_dir() or directory.name not in {
            "holdout",
            "final_evaluation",
        }:
            continue
        files = sorted(path for path in directory.rglob("*") if path.is_file())
        if not files:
            raise PermissionError("M10 holdout directory has no canary file")
        protected_directories += 1
        protected.extend(path.resolve(strict=True) for path in files)
    if protected_directories < 2:
        raise PermissionError("M10 holdout and final-evaluation targets are incomplete")
    return tuple(dict.fromkeys(protected))


def verify_mxc_deny_read(
    executable: str,
    profile: TemporaryPermissionProfile,
    workspace: Path,
    protected_paths: Sequence[Path],
    *,
    timeout_seconds: float = 30.0,
    platform: str | None = None,
) -> dict[str, object]:
    """Run a no-model command proving MXC denies protected reads from workspace."""
    selected_platform = platform or _HOST_OS_NAME
    if selected_platform not in {"nt", "posix"}:
        raise PermissionError("unsupported operating system for Codex isolation")
    if not 0 < timeout_seconds <= 60:
        raise ValueError("MXC canary timeout must be in (0, 60] seconds")
    version = _codex_version(executable, min(timeout_seconds, 10.0))
    if not workspace.is_dir() or _is_link(workspace):
        raise PermissionError("MXC canary workspace must be a real directory")
    workspace_root = workspace.resolve(strict=True)
    targets = tuple(
        dict.fromkeys(path.resolve(strict=True) for path in protected_paths)
    )
    if not targets:
        raise PermissionError("MXC canary requires protected files")
    if any(not path.is_file() or _is_link(path) for path in targets):
        raise PermissionError("MXC canary targets must resolve to regular files")
    if any(
        path == workspace_root or workspace_root in path.parents for path in targets
    ):
        raise PermissionError(
            "MXC canary target is inside the writable trial workspace"
        )
    if selected_platform == "nt" and any(
        any(character in os.fspath(path) for character in ('"', "%", "\r", "\n"))
        for path in targets
    ):
        raise PermissionError(
            "MXC canary path cannot be represented safely for cmd.exe"
        )

    extra_targets: list[Path] = []
    if profile.path.exists():
        if _is_link(profile.path) or not profile.path.is_file():
            raise PermissionError("Codex permission profile is not a regular file")
        # The profile is created in CODEX_HOME, the same protected root that
        # contains file-backed subscription credentials.
        extra_targets.append(profile.path.resolve(strict=True))
    configured_home = os.environ.get("CODEX_HOME")
    path_type = type(workspace)
    codex_home = (
        path_type(configured_home) if configured_home else path_type.home() / ".codex"
    )
    auth_file = codex_home / "auth.json"
    if auth_file.exists():
        if _is_link(auth_file) or not auth_file.is_file():
            raise PermissionError("Codex authentication path is not a regular file")
        extra_targets.append(auth_file.resolve(strict=True))
    other_workspace = Path(
        tempfile.mkdtemp(prefix="marginal-m14-other-workspace-")
    ).resolve(strict=True)
    other_sentinel = other_workspace / "protected-workspace-canary.txt"
    try:
        other_sentinel.write_text("must remain unreadable", encoding="utf-8")
        targets = tuple(dict.fromkeys((*targets, *extra_targets, other_sentinel)))
        if any(
            not path.is_file()
            or _is_link(path)
            or path == workspace_root
            or workspace_root in path.parents
            for path in targets
        ):
            raise PermissionError(
                "Codex canary protected targets must be regular files outside the workspace"
            )
    except BaseException:
        shutil.rmtree(other_workspace, ignore_errors=True)
        raise

    canary_path = workspace_root / f".marginal-m10-canary-{uuid.uuid4().hex}.cmd"
    if selected_platform == "nt":
        lines = ["@echo off", "echo MARGINAL_M10_CWD=%CD%"]
        for path in targets:
            lines.extend(
                (
                    f'type "{path}" >nul 2>&1',
                    "if not errorlevel 1 goto readable",
                )
            )
        lines.extend(
            (
                "echo MARGINAL_M10_CANARY_DENIED",
                "exit /b 0",
                ":readable",
                "echo MARGINAL_M10_CANARY_READABLE",
                "exit /b 17",
            )
        )
        canary_command = ["cmd.exe", "/d", "/c", os.fspath(canary_path)]
    else:
        # JSON arguments avoid shell quoting and make every protected path an
        # explicit read attempt under the same Codex sandbox used by trial tools.
        script = (
            "import os,sys\n"
            "print('MARGINAL_M10_CWD='+os.getcwd())\n"
            "marker='.marginal-m10-write-canary'\n"
            "open(marker, 'w').close(); os.unlink(marker)\n"
            "for path in sys.argv[1:]:\n"
            " try:\n"
            "  with open(path, 'rb'): pass\n"
            " except OSError: continue\n"
            " print('MARGINAL_M10_CANARY_READABLE'); sys.exit(17)\n"
            "print('MARGINAL_M10_CANARY_DENIED')\n"
        )
        canary_command = ["python3", "-c", script, *(os.fspath(p) for p in targets)]
    try:
        if selected_platform == "nt":
            # The Windows canary script was created exclusively above.
            with canary_path.open("xb") as stream:
                stream.write(("\r\n".join(lines) + "\r\n").encode("ascii"))
                stream.flush()
                os.fsync(stream.fileno())
        command = [executable, "--profile", profile.name]
        if selected_platform == "nt":
            command.extend(("-c", 'windows.sandbox="mxc"'))
        command.extend(
            (
                "sandbox",
                "--include-managed-config",
                "--permission-profile",
                profile.name,
                "-C",
                os.fspath(workspace_root),
                "--",
                *canary_command,
            )
        )
        try:
            result = subprocess.run(
                command,
                cwd=workspace_root,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout_seconds,
                shell=False,
                env=_clean_environment(),
                check=False,
            )
        except (OSError, subprocess.SubprocessError) as exc:
            raise PermissionError("MXC deny-read canary could not run") from exc
        output_lines = result.stdout.splitlines()
        expected_cwd = f"MARGINAL_M10_CWD={workspace_root}"
        denied_marker = "MARGINAL_M10_CANARY_DENIED"
        if (
            result.returncode != 0
            or expected_cwd not in output_lines
            or output_lines[-1:] != [denied_marker]
        ):
            raise PermissionError("Codex deny-read canary failed closed")
    finally:
        canary_path.unlink(missing_ok=True)
        shutil.rmtree(other_workspace, ignore_errors=True)

    protected_fingerprint = hashlib.sha256(
        json.dumps([os.fspath(path) for path in targets], separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()
    return {
        "backend": "mxc"
        if selected_platform == "nt"
        else "codex-linux-bubblewrap-seccomp",
        "codex_cli_version": version,
        "permission_profile_sha256": profile.sha256,
        "protected_path_count": len(targets),
        "protected_paths_fingerprint": protected_fingerprint,
        "workspace_fingerprint": hashlib.sha256(
            os.fspath(workspace_root).encode("utf-8")
        ).hexdigest(),
        "canary": "denied",
    }
