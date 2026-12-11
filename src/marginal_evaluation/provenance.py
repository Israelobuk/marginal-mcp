"""Reproducibility fingerprints for evaluation inputs and environments."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
from pathlib import Path
from typing import Any


def canonical_fingerprint(value: Any) -> str:
    payload = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def repository_revision(path: Path) -> str:
    """Read the Git commit without invoking a shell or accepting user commands."""
    try:
        result = subprocess.run(
            ["git", "-C", os.fspath(path), "rev-parse", "HEAD"],
            check=True,
            capture_output=True,
            text=True,
            timeout=5,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("unable to record repository revision") from exc
    revision = result.stdout.strip()
    if len(revision) != 40 or any(
        char not in "0123456789abcdef" for char in revision.lower()
    ):
        raise RuntimeError("git returned an invalid repository revision")
    return revision.lower()


def environment_fingerprint() -> tuple[str, dict[str, str]]:
    details = {
        "implementation": platform.python_implementation(),
        "python_version": platform.python_version(),
        "platform": platform.platform(),
        "machine": platform.machine(),
        "processor": platform.processor() or "unavailable",
    }
    return canonical_fingerprint(details), details
