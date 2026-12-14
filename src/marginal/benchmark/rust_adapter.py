"""Host-approved Rust shared-library build using Marginal's native ABI worker."""

from __future__ import annotations

import hashlib
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from marginal.benchmark.c_adapter import (
    CAdapter,
    _hash_file,
    _run_bounded,
    _safe_relative,
    _sha256,
)
from marginal.core.approval import ApprovedSnapshot
from marginal.errors import DomainError, ErrorCode

_ALLOWED_FLAGS = {"--edition=2021", "-Copt-level=2", "-Cpanic=abort"}


class RustAdapter(CAdapter):
    """Compile approved Rust into the shared protocol-v1 native ABI worker.

    Worker lifecycle, bounded JSON framing, invocation, resource samples and
    experiment accounting are inherited from the existing native adapter.
    """

    def __init__(
        self,
        snapshot: ApprovedSnapshot,
        build: dict[str, Any],
        deadline: float,
        cancelled: Any,
    ) -> None:
        super().__init__(snapshot, build, deadline, cancelled)

    def _compile(self) -> Path:
        assert self._root is not None
        if sys.platform != "linux":
            raise DomainError(
                ErrorCode.UNSUPPORTED_PLATFORM,
                "The initial Rust adapter is supported on Linux only",
            )
        build = self._build
        compiler_id = build.get("compiler")
        expected_path = build.get("compiler_path")
        expected_version = build.get("compiler_version")
        expected_hash = build.get("compiler_sha256")
        architecture = build.get("target_architecture")
        target_triple = build.get("target_triple")
        operating_system = build.get("operating_system")
        source = build.get("source")
        flags = build.get("flags")
        if (
            compiler_id != "rustc"
            or not isinstance(expected_path, str)
            or not Path(expected_path).is_absolute()
            or not isinstance(expected_version, str)
            or not expected_version.strip()
            or not isinstance(expected_hash, str)
            or len(expected_hash) != 64
            or any(char not in "0123456789abcdef" for char in expected_hash)
            or architecture != os.uname().machine
            or not isinstance(target_triple, str)
            or not target_triple
            or operating_system != sys.platform
            or not isinstance(source, str)
            or not isinstance(flags, list)
            or any(
                not isinstance(flag, str) or flag not in _ALLOWED_FLAGS
                for flag in flags
            )
            or len(set(flags)) != len(flags)
            or set(flags) != _ALLOWED_FLAGS
        ):
            raise DomainError(
                ErrorCode.NOT_APPROVED, "Approved Rust build configuration is invalid"
            )
        relative = _safe_relative(source)
        if source not in self._snapshot.artifacts:
            raise DomainError(
                ErrorCode.NOT_APPROVED, "Approved Rust source is not in the snapshot"
            )
        try:
            compiler_path = Path(expected_path).resolve(strict=True)
        except OSError as exc:
            raise DomainError(
                ErrorCode.TOOLCHAIN_UNAVAILABLE,
                "Approved Rust compiler executable is unavailable",
            ) from exc
        if (
            str(compiler_path) != expected_path
            or compiler_path.name != "rustc"
            or not compiler_path.is_file()
            or not os.access(compiler_path, os.X_OK)
        ):
            raise DomainError(
                ErrorCode.NOT_APPROVED,
                "Approved Rust compiler path is not the canonical rustc executable",
            )
        compiler_hash = _hash_file(compiler_path)
        if compiler_hash != expected_hash:
            raise DomainError(
                ErrorCode.NOT_APPROVED,
                "Installed Rust compiler fingerprint differs from the approved build",
            )
        version_status, version_out, version_err = _run_bounded(
            [str(compiler_path), "--version"],
            self._root,
            min(self._deadline, time.monotonic() + 5.0),
            self._cancelled,
        )
        version_output = (version_out + version_err).decode("utf-8", errors="replace")
        actual_version = version_output.splitlines()[0] if version_output else ""
        if version_status != 0 or actual_version != expected_version:
            raise DomainError(
                ErrorCode.NOT_APPROVED,
                "Installed Rust compiler identity differs from the approved version",
            )
        host_status, host_out, host_err = _run_bounded(
            [str(compiler_path), "-vV"],
            self._root,
            min(self._deadline, time.monotonic() + 5.0),
            self._cancelled,
        )
        host_output = (host_out + host_err).decode("utf-8", errors="replace")
        host_triple = next(
            (
                line.removeprefix("host: ")
                for line in host_output.splitlines()
                if line.startswith("host: ")
            ),
            None,
        )
        if host_status != 0 or host_triple != target_triple:
            raise DomainError(
                ErrorCode.NOT_APPROVED,
                "Installed Rust compiler target differs from the approved target",
            )

        source_path = self._root.joinpath(*relative.parts)
        source_path.parent.mkdir(parents=True, exist_ok=True)
        source_bytes = self._snapshot.artifacts[source]
        source_path.write_bytes(source_bytes)
        for relative_name, content in self._snapshot.dependency_artifacts.items():
            dependency_path = _safe_relative(relative_name)
            target = self._root.joinpath(*dependency_path.parts)
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content)
        library_path = self._root / "candidate.so"
        command = [
            str(compiler_path),
            *flags,
            f"--target={target_triple}",
            "--crate-type=cdylib",
            str(source_path),
            "-o",
            str(library_path),
        ]
        started = time.monotonic()
        try:
            status, _stdout, _stderr = _run_bounded(
                command, self._root, self._deadline, self._cancelled
            )
        finally:
            self.build_seconds = time.monotonic() - started
        if status != 0 or not library_path.is_file():
            raise DomainError(
                ErrorCode.BUILD_FAILED,
                f"Approved Rust source did not compile (compiler exit status {status})",
            )
        config = {
            "compiler": compiler_id,
            "compiler_path": str(compiler_path),
            "compiler_version": actual_version,
            "compiler_sha256": compiler_hash,
            "target_triple": target_triple,
            "flags": flags,
            "crate_type": "cdylib",
            "source": source,
            "source_sha256": _sha256(source_bytes),
            "dependency_sha256": self._snapshot.dependency_hash,
            "dependency_files": {
                name: _sha256(content)
                for name, content in self._snapshot.dependency_artifacts.items()
            },
            "target_architecture": architecture,
            "operating_system": operating_system,
        }
        artifact_hash = _hash_file(library_path)
        self.build_provenance = {
            **config,
            "configuration_sha256": hashlib.sha256(
                json.dumps(config, sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest(),
            "build_seconds": self.build_seconds,
            "artifact": "candidate.so",
            "artifact_sha256": artifact_hash,
        }
        if _hash_file(library_path) != artifact_hash:
            raise DomainError(
                ErrorCode.ARTIFACT_CHANGED, "Built Rust artifact changed before use"
            )
        return library_path
