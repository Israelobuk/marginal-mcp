"""Fresh, declared-input-only workspace preparation for one trial."""

from __future__ import annotations

import hashlib
import os
import shutil
import tempfile
from pathlib import Path
from types import TracebackType
from typing import Final, Self, cast

from marginal_evaluation.v1 import EvaluationDataRef, EvaluationTask, TaskFile

_MAX_ARTIFACT_BYTES: Final = 100_000_000


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_link(path: Path) -> bool:
    is_junction = getattr(path, "is_junction", None)
    return path.is_symlink() or bool(is_junction and is_junction())


def _reject_link_components(root: Path, relative_path: str) -> Path:
    current = root
    for part in relative_path.split("/"):
        current = current / part
        if _is_link(current):
            raise ValueError("task input path must not traverse symlinks or junctions")
    return current


def _source_file(root: Path, file: TaskFile) -> Path:
    candidate = _reject_link_components(root, file.path)
    resolved = candidate.resolve(strict=True)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError("task input escapes its source root") from exc
    if not resolved.is_file():
        raise ValueError("task inputs must be regular, non-symlink files")
    if _sha256(resolved) != file.sha256:
        raise ValueError(f"task input fingerprint mismatch: {file.path}")
    return resolved


def _source_dataset(root: Path, reference: EvaluationDataRef) -> Path:
    candidate = _reject_link_components(root, reference.path)
    resolved = candidate.resolve(strict=True)
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise ValueError("optimization dataset escapes its evaluator root") from exc
    if not resolved.is_file():
        raise ValueError("optimization dataset must be a regular, non-symlink file")
    if resolved.stat().st_size > 10_000_000:
        raise ValueError("optimization dataset exceeds the 10 MB staging limit")
    if _sha256(resolved) != reference.sha256:
        raise ValueError("optimization dataset fingerprint mismatch")
    return resolved


class TrialWorkspace:
    """Context-managed fresh workspace containing only input and context files."""

    def __init__(self, path: Path, task: EvaluationTask):
        self.path = path
        self.task = task

    @classmethod
    def prepare(
        cls, task: EvaluationTask, source_root: Path, *, parent: Path | None = None
    ) -> TrialWorkspace:
        if _is_link(source_root) or (parent is not None and _is_link(parent)):
            raise ValueError("task source and workspace parent must not be symlinks")
        root = source_root.resolve(strict=True)
        if not root.is_dir():
            raise ValueError("task source root must be a directory")
        destination = Path(
            tempfile.mkdtemp(prefix="marginal-trial-", dir=parent)
        ).resolve(strict=True)
        try:
            for entry in task.files:
                if cast(str, entry.role) == "expected_output":
                    continue
                source = _source_file(root, entry)
                target = destination.joinpath(*entry.path.split("/"))
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(source, target)
            optimization_source = _source_dataset(root, task.optimization_dataset_ref)
            optimization_target = destination / "datasets" / "optimization.json"
            optimization_target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(optimization_source, optimization_target)
            implementation = destination.joinpath(
                *task.permitted_modifications[0].split("/")
            )
            implementation.parent.mkdir(parents=True, exist_ok=True)
            if implementation.exists():
                existing = implementation.read_text(encoding="utf-8")
                if existing != task.initial_implementation:
                    raise ValueError(
                        "declared initial implementation does not match the staged source file"
                    )
            else:
                implementation.write_text(task.initial_implementation, encoding="utf-8")
            task_instructions = (
                task.prompt
                + "\nOptimization examples are available in datasets/optimization.json. "
                + "Use only these declared examples while tuning; independent holdout and final evaluation data are not provided.\n"
            )
            (destination / "TASK.md").write_text(task_instructions, encoding="utf-8")
            return cls(destination, task)
        except BaseException:
            shutil.rmtree(destination, ignore_errors=True)
            raise

    def close(self) -> None:
        shutil.rmtree(self.path, ignore_errors=False)

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        traceback: TracebackType | None,
    ) -> None:
        self.close()

    def artifact_hashes(self) -> dict[str, str]:
        artifacts: dict[str, str] = {}
        allowed_paths = self.task.permitted_modifications
        for path in sorted(self.path.rglob("*")):
            if _is_link(path):
                raise ValueError("trial workspace contains an unexpected symlink")
            relative = path.relative_to(self.path).as_posix()
            is_permitted = any(
                relative == allowed or relative.startswith(allowed.rstrip("/") + "/")
                for allowed in allowed_paths
            )
            if path.is_file() and is_permitted:
                artifacts[relative] = _sha256(path)
        return artifacts

    def install_skill(self, source: Path, *, expected_sha256: str) -> Path:
        """Install the reviewed Marginal skill for Condition B only."""
        resolved = source.resolve(strict=True)
        if _is_link(source) or not resolved.is_file():
            raise ValueError("skill source must be a regular, non-symlink file")
        digest = _sha256(resolved)
        if digest != expected_sha256.lower().removeprefix("sha256:"):
            raise ValueError("skill fingerprint mismatch")
        target = self.path / ".agents" / "skills" / "marginal" / "SKILL.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(resolved, target)
        return target

    def preserve_candidate(self, destination: Path) -> dict[str, str]:
        """Copy only declared editable paths into durable, hash-addressed evidence."""
        destination_abs = Path(os.path.abspath(destination))
        output = destination_abs
        try:
            output.relative_to(self.path)
        except ValueError:
            pass
        else:
            raise ValueError(
                "candidate evidence must be stored outside the trial workspace"
            )
        if _is_link(destination_abs):
            raise ValueError("artifact destination must not be a symlink")
        current = Path(destination_abs.anchor)
        for part in destination_abs.parts[1:]:
            current = current / part
            if current.exists() and _is_link(current):
                raise ValueError("artifact destination must not traverse symlinks")
        output.mkdir(parents=True, exist_ok=True)
        written: dict[str, str] = {}
        total = 0
        for allowed in self.task.permitted_modifications:
            source = self.path.joinpath(*allowed.split("/"))
            if _is_link(source):
                raise ValueError("candidate artifact path must not be a symlink")
            if not source.exists():
                continue
            entries = (
                (source,) if source.is_file() else tuple(sorted(source.rglob("*")))
            )
            for entry in entries:
                if _is_link(entry):
                    raise ValueError("candidate artifact tree contains a symlink")
                if not entry.is_file():
                    continue
                size = entry.stat().st_size
                total += size
                if total > _MAX_ARTIFACT_BYTES:
                    raise ValueError(
                        "candidate artifacts exceed the 100 MB retention limit"
                    )
                relative = entry.relative_to(self.path)
                target = output.joinpath(*relative.parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(entry, target)
                written[relative.as_posix()] = _sha256(target)
        return written
