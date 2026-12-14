"""Read-only, bounded discovery over pinned manifests and repository history."""

from __future__ import annotations

import base64
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
from collections import defaultdict
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from marginal.config import MarginalConfig, PinnedManifest
from marginal.discovery.types import (
    ApprovedCandidate,
    CandidateSummary,
    CompatibleHistory,
    DiscoveryPage,
    WorkloadDescription,
    WorkloadSummary,
)
from marginal.errors import DomainError, ErrorCode
from marginal.schemas import CorrectnessStatus, ExperimentStatus
from marginal.storage.repository import Repository

_MAX_MANIFEST_BYTES = 64 * 1024 * 1024
_MAX_CURSOR_LENGTH = 256
_MAX_OFFSET = 1_000_000
_MAX_PAGE_SIZE = 100
_MAX_PUBLIC_METADATA_BYTES = 32 * 1024
_MAX_PUBLIC_COLLECTION = 100
_MAX_HISTORY_IDS = 100
_MAX_METADATA_DEPTH = 12
_SAFE_REF = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")


class DiscoveryService:
    """Discover host-pinned workload metadata and compatible stored evidence.

    This service never resolves or returns candidate/data artifact names, and does
    not call the approval or execution path. A manifest is read only after its
    configured root and exact pinned digest have been checked.
    """

    def __init__(self, config: MarginalConfig, repository: Repository) -> None:
        self._config = config
        self._repository = repository

    def list_workloads(
        self, *, cursor: str | None = None, limit: int = 50
    ) -> DiscoveryPage[WorkloadSummary]:
        _validate_limit(limit)
        pins = sorted(self._config.approved_manifests, key=lambda pin: pin.id)
        offset = _decode_cursor(cursor, "workloads", "")
        page_pins = pins[offset : offset + limit]
        workloads = {
            item.manifest_ref: item for item in self._repository.list_workloads()
        }
        summaries: list[WorkloadSummary] = []
        for pin in page_pins:
            manifest = _read_manifest(self._config, pin)
            workload = workloads.get(pin.id)
            compatible = bool(
                workload
                and _history_records(
                    workload, self._repository, set(manifest["candidates"])
                )
            )
            summaries.append(
                _read_summary(self._config, pin, has_compatible_history=compatible)
            )
        next_offset = offset + len(summaries)
        return DiscoveryPage(
            items=tuple(summaries),
            next_cursor=(
                _encode_cursor("workloads", "", next_offset)
                if next_offset < len(pins)
                else None
            ),
            page_limit=limit,
        )

    def describe_workload(self, workload_ref: str) -> WorkloadDescription:
        """Return the pinned protocol contract without manifest artifact paths."""
        if not isinstance(workload_ref, str) or not workload_ref:
            _invalid("Workload reference is invalid.")
        pin = next(
            (
                item
                for item in self._config.approved_manifests
                if item.id == workload_ref
            ),
            None,
        )
        if pin is None:
            raise DomainError(ErrorCode.NOT_FOUND, "Approved workload was not found.")
        manifest = _read_manifest(self._config, pin)
        workload = next(
            (
                item
                for item in self._repository.list_workloads()
                if item.manifest_ref == pin.id
            ),
            None,
        )
        compatible = bool(
            workload
            and _history_records(
                workload, self._repository, set(manifest["candidates"])
            )
        )
        return WorkloadDescription(
            workload=_read_summary(self._config, pin, has_compatible_history=compatible)
        )

    def list_candidates(
        self,
        workload_ref: str,
        *,
        cursor: str | None = None,
        limit: int = 50,
    ) -> DiscoveryPage[CandidateSummary]:
        _validate_limit(limit)
        if not isinstance(workload_ref, str) or not workload_ref:
            _invalid("Workload reference is invalid.")
        offset = _decode_cursor(cursor, "candidates", workload_ref)
        pin = next(
            (
                item
                for item in self._config.approved_manifests
                if item.id == workload_ref
            ),
            None,
        )
        if pin is None:
            raise DomainError(ErrorCode.NOT_FOUND, "Approved workload was not found.")
        manifest = _read_manifest(self._config, pin)
        refs = tuple(manifest["candidates"])
        page_refs = refs[offset : offset + limit]
        approved = _candidate_catalog(manifest, page_refs)
        approved_by_ref = {item.implementation_ref: item for item in approved}
        workload = next(
            (
                item
                for item in self._repository.list_workloads()
                if item.manifest_ref == workload_ref
            ),
            None,
        )
        history_groups = (
            _history_records(workload, self._repository, set(refs))
            if workload is not None
            else ()
        )
        history_candidate_ids = {
            candidate_id
            for group in history_groups
            for candidate_id in group.candidate_ids
        }
        session_ids = {
            session.id
            for session in self._repository.list_sessions()
            if workload is not None and session.workload_id == workload.id
        }
        persisted = [
            item
            for session_id in session_ids
            for item in self._repository.list_candidates(session_id)
            if item.implementation_ref in approved_by_ref
        ]
        candidates = []
        for catalog_item in approved:
            ref = catalog_item.implementation_ref
            registered = [item for item in persisted if item.implementation_ref == ref]
            all_candidate_ids = tuple(sorted({item.id for item in registered}, key=str))
            all_session_ids = tuple(
                sorted({item.session_id for item in registered}, key=str)
            )
            all_hashes = tuple(sorted({item.content_hash for item in registered}))
            candidate_ids = all_candidate_ids[:_MAX_PUBLIC_COLLECTION]
            registered_session_ids = all_session_ids[:_MAX_PUBLIC_COLLECTION]
            content_hashes = all_hashes[:_MAX_PUBLIC_COLLECTION]
            candidates.append(
                CandidateSummary(
                    implementation_ref=ref,
                    description=catalog_item.description,
                    supported_configurations=catalog_item.supported_configurations,
                    approval_status="approved",
                    compatible_history_available=any(
                        candidate_id in history_candidate_ids
                        for candidate_id in all_candidate_ids
                    ),
                    candidate_ids=candidate_ids,
                    session_ids=registered_session_ids,
                    languages=tuple(
                        sorted(
                            {catalog_item.language}
                            | {item.language for item in registered}
                        )[:_MAX_PUBLIC_COLLECTION]
                    ),
                    content_hashes=content_hashes,
                    artifact_fingerprint=catalog_item.artifact_fingerprint,
                    candidate_count=len(all_candidate_ids),
                    session_count=len(all_session_ids),
                    content_hash_count=len(all_hashes),
                    metadata_truncated=(
                        catalog_item.metadata_truncated
                        or any(
                            len(items) > _MAX_PUBLIC_COLLECTION
                            for items in (
                                all_candidate_ids,
                                all_session_ids,
                                all_hashes,
                            )
                        )
                    ),
                )
            )
        next_offset = offset + len(candidates)
        return DiscoveryPage(
            items=tuple(candidates),
            next_cursor=(
                _encode_cursor("candidates", workload_ref, next_offset)
                if next_offset < len(refs)
                else None
            ),
            page_limit=limit,
        )

    def list_compatible_history(
        self,
        workload_ref: str,
        *,
        cursor: str | None = None,
        limit: int = 50,
    ) -> DiscoveryPage[CompatibleHistory]:
        """List compatibility groups with completed benchmark evidence from >=2 candidates."""
        _validate_limit(limit)
        if not isinstance(workload_ref, str) or not workload_ref:
            _invalid("Workload reference is invalid.")
        offset = _decode_cursor(cursor, "history", workload_ref)
        workload = next(
            (
                item
                for item in self._repository.list_workloads()
                if item.manifest_ref == workload_ref
            ),
            None,
        )
        if workload is None or not any(
            pin.id == workload_ref for pin in self._config.approved_manifests
        ):
            raise DomainError(ErrorCode.NOT_FOUND, "Approved workload was not found.")
        manifest = _read_manifest(
            self._config,
            next(
                pin for pin in self._config.approved_manifests if pin.id == workload_ref
            ),
        )
        return _page(
            _history_records(workload, self._repository, set(manifest["candidates"])),
            offset,
            limit,
            "history",
            workload_ref,
        )


def _candidate_catalog(
    manifest: dict[str, Any], refs: Sequence[str]
) -> tuple[ApprovedCandidate, ...]:
    configurations = manifest.get("configurations", {})
    if not isinstance(configurations, dict):
        raise DomainError(
            ErrorCode.INVALID_ARGUMENT, "Pinned workload manifest is invalid."
        )
    metadata = manifest.get("candidate_metadata", {})
    if not isinstance(metadata, dict):
        metadata = {}
    output: list[ApprovedCandidate] = []
    for ref in refs:
        config_budget = [_MAX_PUBLIC_METADATA_BYTES, False]
        metadata_entry = metadata.get(ref, {})
        raw_description = (
            metadata_entry.get("description")
            if isinstance(metadata_entry, dict)
            else None
        )
        description = _safe_description(raw_description)
        if isinstance(raw_description, str) and len(raw_description) > 500:
            config_budget[1] = True
        raw_options = configurations.get(ref, {})
        if not isinstance(raw_options, dict):
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT,
                "Pinned workload configuration metadata is invalid.",
            )
        options: list[tuple[str, tuple[Any, ...]]] = []
        for index, (name, choices) in enumerate(sorted(raw_options.items())):
            if index >= _MAX_PUBLIC_COLLECTION:
                config_budget[1] = True
                break
            if (
                not isinstance(name, str)
                or not _SAFE_REF.fullmatch(name)
                or not isinstance(choices, list)
            ):
                raise DomainError(
                    ErrorCode.INVALID_ARGUMENT,
                    "Pinned workload configuration metadata is invalid.",
                )
            safe_choices: list[Any] = []
            for choice_index, value in enumerate(choices):
                if choice_index >= _MAX_PUBLIC_COLLECTION:
                    config_budget[1] = True
                    break
                safe = _bounded_safe_metadata(value, config_budget)
                if safe is not _OMIT:
                    safe_choices.append(safe)
            options.append((name, tuple(safe_choices)))
        output.append(
            ApprovedCandidate(
                implementation_ref=ref,
                description=description,
                supported_configurations=tuple(options),
                approval_status="approved",
                artifact_fingerprint=_candidate_artifact_fingerprint(
                    manifest["candidates"][ref]
                ),
                language=_candidate_language(manifest, ref),
                metadata_truncated=bool(config_budget[1]),
            )
        )
    return tuple(output)


def _read_summary(
    config: MarginalConfig,
    pin: PinnedManifest,
    *,
    has_compatible_history: bool = False,
) -> WorkloadSummary:
    manifest = _read_manifest(config, pin)
    candidates = manifest["candidates"]
    metrics = manifest["metrics"]
    splits = manifest["splits"]
    metadata_budget = [_MAX_PUBLIC_METADATA_BYTES, False]
    raw_description = manifest.get("description")
    description = _safe_description(raw_description)
    if isinstance(raw_description, str) and len(raw_description) > 500:
        metadata_budget[1] = True
    objectives_declared = "objectives" in manifest
    objectives = (
        _bounded_safe_metadata(manifest["objectives"], metadata_budget)
        if objectives_declared
        else _OMIT
    )
    constraints = _bounded_safe_metadata(
        manifest.get("constraints", []), metadata_budget
    )
    input_schema = _bounded_safe_metadata(manifest.get("input_schema"), metadata_budget)
    output_schema = _bounded_safe_metadata(
        manifest.get("output_schema"), metadata_budget
    )
    resource_limits = _bounded_safe_metadata(
        manifest.get("resource_limits", {}), metadata_budget
    )
    metric_values = []
    for name, unit in sorted(metrics.items())[:_MAX_PUBLIC_COLLECTION]:
        safe_unit = _safe_description(unit)
        if safe_unit is None:
            metadata_budget[1] = True
            continue
        metric_values.append((name, safe_unit))
    split_values = tuple(sorted(splits)[:_MAX_PUBLIC_COLLECTION])
    if len(metrics) > _MAX_PUBLIC_COLLECTION or len(splits) > _MAX_PUBLIC_COLLECTION:
        metadata_budget[1] = True
    return WorkloadSummary(
        workload_id=pin.id,
        manifest_hash=pin.sha256,
        metrics=tuple(metric_values),
        splits=split_values,
        description=description,
        protocol_version=1,
        warmups=_safe_nonnegative_int(manifest.get("warmups")),
        repetitions=_safe_positive_int(manifest.get("repetitions")),
        max_repetitions=_safe_positive_int(manifest.get("max_repetitions")),
        seed=_safe_nonnegative_int(manifest.get("seed")),
        objectives=None if objectives is _OMIT else objectives,
        objectives_declared=objectives_declared,
        constraints=None if constraints is _OMIT else constraints,
        input_schema=None if input_schema is _OMIT else input_schema,
        output_schema=None if output_schema is _OMIT else output_schema,
        resource_limits=None if resource_limits is _OMIT else resource_limits,
        approved_candidate_count=len(candidates),
        execution_adapters=_execution_adapters(manifest),
        toolchains=_toolchain_metadata(manifest),
        evaluation_method=_safe_identifier(
            manifest.get("evaluator", {}).get("type")
            if isinstance(manifest.get("evaluator"), dict)
            else None
        ),
        compatibility_status=(
            "compatible_history_available"
            if has_compatible_history
            else "no_compatible_history"
        ),
        metadata_truncated=bool(metadata_budget[1]),
    )


def _history_records(
    workload: Any,
    repository: Repository,
    approved_refs: set[str] | None = None,
) -> tuple[CompatibleHistory, ...]:
    groups: dict[tuple[str, int, str], list[Any]] = defaultdict(list)
    session_ids = {
        session.id
        for session in repository.list_sessions()
        if session.workload_id == workload.id
    }
    allowed_candidate_ids = {
        candidate.id
        for session_id in session_ids
        for candidate in repository.list_candidates(session_id)
        if approved_refs is None or candidate.implementation_ref in approved_refs
    }
    for experiment in repository.list_experiments():
        if (
            experiment.workload_id != workload.id
            or experiment.candidate_id not in allowed_candidate_ids
            or experiment.phase != "benchmark"
            or experiment.status is not ExperimentStatus.COMPLETED
        ):
            continue
        try:
            result = repository.get_result(experiment.id)
        except DomainError as exc:
            if exc.code is ErrorCode.NOT_FOUND:
                continue
            raise
        if result.correctness is not CorrectnessStatus.PASSED:
            continue
        environment = json.dumps(
            experiment.environment.model_dump(mode="json"),
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        env_fingerprint = hashlib.sha256(environment.encode("utf-8")).hexdigest()
        groups[(experiment.split, experiment.seed, env_fingerprint)].append(experiment)
    records: list[CompatibleHistory] = []
    for (split, seed, environment_fp), experiments in groups.items():
        all_candidate_ids = tuple(
            sorted({item.candidate_id for item in experiments}, key=str)
        )
        all_experiment_ids = tuple(sorted((item.id for item in experiments), key=str))
        if len(all_candidate_ids) < 2:
            continue
        records.append(
            CompatibleHistory(
                workload_id=workload.id,
                split=split,
                seed=seed,
                environment_fingerprint=environment_fp,
                candidate_ids=all_candidate_ids[:_MAX_HISTORY_IDS],
                experiment_ids=all_experiment_ids[:_MAX_HISTORY_IDS],
                candidate_count=len(all_candidate_ids),
                experiment_count=len(all_experiment_ids),
                ids_truncated=(
                    len(all_candidate_ids) > _MAX_HISTORY_IDS
                    or len(all_experiment_ids) > _MAX_HISTORY_IDS
                ),
            )
        )
    records.sort(
        key=lambda item: (
            item.split,
            item.seed,
            item.environment_fingerprint,
            tuple(map(str, item.candidate_ids)),
        )
    )
    return tuple(records)


def _read_manifest(config: MarginalConfig, pin: PinnedManifest) -> dict[str, Any]:
    try:
        path = pin.path.resolve(strict=True)
        if not _contained(path, config.workspace_roots):
            raise DomainError(ErrorCode.NOT_APPROVED, "Pinned workload is unavailable.")
        with path.open("rb") as stream:
            info = os.fstat(stream.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_size > _MAX_MANIFEST_BYTES:
                raise DomainError(
                    ErrorCode.NOT_APPROVED, "Pinned workload is unavailable."
                )
            content = stream.read(_MAX_MANIFEST_BYTES + 1)
    except DomainError:
        raise
    except OSError as exc:
        raise DomainError(
            ErrorCode.ARTIFACT_CHANGED, "Pinned workload is unavailable."
        ) from exc
    if len(content) > _MAX_MANIFEST_BYTES:
        raise DomainError(ErrorCode.NOT_APPROVED, "Pinned workload is unavailable.")
    if hashlib.sha256(content).hexdigest() != pin.sha256:
        raise DomainError(
            ErrorCode.ARTIFACT_CHANGED, "Pinned workload content changed."
        )
    try:
        manifest = json.loads(
            content,
            object_pairs_hook=_unique_object,
            parse_constant=lambda _value: (_ for _ in ()).throw(
                ValueError("invalid JSON number")
            ),
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise DomainError(
            ErrorCode.INVALID_ARGUMENT, "Pinned workload manifest is invalid."
        ) from exc
    if (
        not isinstance(manifest, dict)
        or not _SAFE_REF.fullmatch(pin.id)
        or manifest.get("protocol_version") != 1
        or manifest.get("workload_id") != pin.id
        or not isinstance(manifest.get("candidates"), dict)
        or not isinstance(manifest.get("metrics"), dict)
        or not isinstance(manifest.get("splits"), dict)
    ):
        raise DomainError(
            ErrorCode.INVALID_ARGUMENT, "Pinned workload manifest is invalid."
        )
    candidates = manifest["candidates"]
    metrics = manifest["metrics"]
    splits = manifest["splits"]
    if (
        any(
            not isinstance(ref, str) or not _SAFE_REF.fullmatch(ref)
            for ref in candidates
        )
        or any(
            not isinstance(name, str)
            or not _SAFE_REF.fullmatch(name)
            or not isinstance(unit, str)
            or not unit.strip()
            for name, unit in metrics.items()
        )
        or any(
            not isinstance(name, str)
            or not _SAFE_REF.fullmatch(name)
            or not isinstance(value, str)
            or not value
            for name, value in splits.items()
        )
    ):
        raise DomainError(
            ErrorCode.INVALID_ARGUMENT, "Pinned workload manifest metadata is invalid."
        )
    return manifest


_OMIT = object()


def _safe_description(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    if (
        "/" in value
        or "\\" in value
        or re.search(r"\b[A-Za-z]:", value)
        or re.search(r"(?:^|\s)[^\s]+\.[A-Za-z0-9]{1,8}(?:$|\s)", value)
    ):
        return None
    return value.strip()[:500]


def _candidate_artifact_fingerprint(value: Any) -> str:
    references = value if isinstance(value, list) else [value]
    if not references:
        raise DomainError(
            ErrorCode.INVALID_ARGUMENT, "Pinned candidate artifact metadata is invalid."
        )
    checked: list[tuple[str, str]] = []
    for reference in references:
        if (
            not isinstance(reference, dict)
            or not isinstance(reference.get("path"), str)
            or not reference["path"]
            or "\x00" in reference["path"]
            or reference["path"].startswith(("/", "\\"))
            or re.match(r"^[A-Za-z]:", reference["path"])
            or ".." in reference["path"].replace("\\", "/").split("/")
            or not isinstance(reference.get("sha256"), str)
            or not re.fullmatch(r"[0-9a-f]{64}", reference["sha256"])
        ):
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT,
                "Pinned candidate artifact metadata is invalid.",
            )
        checked.append((reference["path"], reference["sha256"]))
    if len({path for path, _ in checked}) != len(checked):
        raise DomainError(
            ErrorCode.INVALID_ARGUMENT, "Pinned candidate artifact metadata is invalid."
        )
    # The fingerprint commits to the artifact paths and their pinned digests,
    # without returning any path. Actual bytes are re-verified at approval time.
    canonical = json.dumps(sorted(checked), separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _safe_identifier(value: Any) -> str:
    return value if isinstance(value, str) and _SAFE_REF.fullmatch(value) else "unknown"


def _safe_adapters(value: Any) -> tuple[str, ...]:
    values = (
        [value] if isinstance(value, str) else value if isinstance(value, list) else []
    )
    return tuple(
        sorted(
            {
                item
                for item in values
                if item
                in {
                    "python",
                    "docker",
                    "c-native",
                    "rust-native",
                    "cpp-native",
                    "java-native",
                }
            }
        )
    )


def _candidate_language(manifest: dict[str, Any], ref: str) -> str:
    execution = manifest.get("execution", {})
    spec = execution.get(ref, {}) if isinstance(execution, dict) else {}
    language = (
        spec.get("language", manifest.get("language", "python"))
        if isinstance(spec, dict)
        else "unknown"
    )
    return language if language in {"python", "c", "rust", "cpp", "java"} else "unknown"


def _execution_adapters(manifest: dict[str, Any]) -> tuple[str, ...]:
    languages = {
        _candidate_language(manifest, ref) for ref in manifest.get("candidates", {})
    }
    values = {
        "python" if language == "python" else f"{language}-native"
        for language in languages
        if language != "unknown"
    }
    backend = manifest.get("adapter", "python")
    if backend == "docker":
        values.add("docker")
    return _safe_adapters(sorted(values))


def _toolchain_metadata(
    manifest: dict[str, Any],
) -> tuple[tuple[str, str, str, str | None], ...]:
    execution = manifest.get("execution", {})
    specs = execution if isinstance(execution, dict) else {}
    result: set[tuple[str, str, str, str | None]] = set()
    languages = {
        _candidate_language(manifest, ref) for ref in manifest.get("candidates", {})
    }
    for language in languages:
        if language == "python":
            result.add(("python", "python", "available", sys.version.split()[0]))
        elif language == "c":
            for spec in specs.values():
                if not isinstance(spec, dict) or spec.get("language") != "c":
                    continue
                compiler = spec.get("compiler")
                expected_hash = spec.get("compiler_sha256")
                expected_version = spec.get("compiler_version")
                compiler_name = (
                    compiler if compiler in {"cc", "gcc", "clang"} else "unknown"
                )
                if compiler_name == "unknown":
                    state = "invalid_approval"
                else:
                    found = shutil.which(compiler_name)
                    if found is None:
                        state = "unavailable"
                    elif (
                        not isinstance(expected_hash, str)
                        or _file_fingerprint(Path(found)) != expected_hash
                    ):
                        state = "fingerprint_mismatch"
                    elif sys.platform != "linux":
                        state = "unsupported_platform"
                    else:
                        state = "fingerprint_matches"
                version = (
                    expected_version if isinstance(expected_version, str) else None
                )
                result.add(("c", compiler_name, state, version))
        elif language == "rust":
            for spec in specs.values():
                if not isinstance(spec, dict) or spec.get("language") != "rust":
                    continue
                compiler = spec.get("compiler")
                expected_path = spec.get("compiler_path")
                expected_path_value = (
                    expected_path if isinstance(expected_path, str) else ""
                )
                expected_hash = spec.get("compiler_sha256")
                expected_version = spec.get("compiler_version")
                valid = (
                    compiler == "rustc"
                    and bool(expected_path_value)
                    and Path(expected_path_value).is_absolute()
                    and isinstance(expected_hash, str)
                    and len(expected_hash) == 64
                    and all(char in "0123456789abcdef" for char in expected_hash)
                    and isinstance(expected_version, str)
                    and bool(expected_version.strip())
                    and isinstance(spec.get("target_triple"), str)
                    and bool(spec["target_triple"])
                )
                compiler_name = compiler if compiler == "rustc" else "unknown"
                if not valid:
                    state = "invalid_approval"
                elif sys.platform != "linux":
                    state = "unsupported_platform"
                else:
                    try:
                        compiler_path = Path(expected_path_value).resolve(strict=True)
                    except OSError:
                        compiler_path = None
                    if compiler_path is None or not compiler_path.is_file():
                        state = "unavailable"
                    elif (
                        str(compiler_path) != expected_path_value
                        or compiler_path.name != "rustc"
                        or not os.access(compiler_path, os.X_OK)
                        or _file_fingerprint(compiler_path) != expected_hash
                    ):
                        state = "fingerprint_mismatch"
                    else:
                        state = "fingerprint_matches"
                version = (
                    expected_version if isinstance(expected_version, str) else None
                )
                result.add(("rust", compiler_name, state, version))
        elif language == "cpp":
            for spec in specs.values():
                if not isinstance(spec, dict) or spec.get("language") != "cpp":
                    continue
                compiler = spec.get("compiler")
                expected_path = spec.get("compiler_path")
                expected_path_value = (
                    expected_path if isinstance(expected_path, str) else ""
                )
                expected_hash = spec.get("compiler_sha256")
                expected_version = spec.get("compiler_version")
                expected_triple = spec.get("target_triple")
                valid = (
                    compiler == "g++"
                    and bool(expected_path_value)
                    and Path(expected_path_value).is_absolute()
                    and isinstance(expected_hash, str)
                    and len(expected_hash) == 64
                    and all(char in "0123456789abcdef" for char in expected_hash)
                    and isinstance(expected_version, str)
                    and bool(expected_version.strip())
                    and isinstance(expected_triple, str)
                    and bool(expected_triple)
                )
                if not valid:
                    result.add(("cpp", "unknown", "invalid_approval", expected_version))
                    continue
                if sys.platform != "linux":
                    state = "unsupported_platform"
                else:
                    try:
                        compiler_path = Path(expected_path_value).resolve(strict=True)
                    except OSError:
                        compiler_path = None
                    if compiler_path is None:
                        result.add(("cpp", "g++", "unavailable", expected_version))
                        continue
                    try:
                        version_result = subprocess.run(
                            [str(compiler_path), "--version"],
                            capture_output=True,
                            check=False,
                            timeout=5,
                            text=True,
                        )
                        target_result = subprocess.run(
                            [str(compiler_path), "-dumpmachine"],
                            capture_output=True,
                            check=False,
                            timeout=5,
                            text=True,
                        )
                    except (OSError, subprocess.TimeoutExpired):
                        state = "unavailable"
                    else:
                        actual_version = (
                            version_result.stdout or version_result.stderr
                        ).splitlines()
                        state = (
                            "fingerprint_matches"
                            if str(compiler_path) == expected_path_value
                            and compiler_path.is_file()
                            and os.access(compiler_path, os.X_OK)
                            and _file_fingerprint(compiler_path) == expected_hash
                            and version_result.returncode == 0
                            and bool(actual_version)
                            and actual_version[0] == expected_version
                            and target_result.returncode == 0
                            and target_result.stdout.strip() == expected_triple
                            else "fingerprint_mismatch"
                        )
                result.add(("cpp", "g++", state, expected_version))
    for language in languages - {"python", "c", "rust", "cpp", "unknown"}:
        result.add((language, "", "not_implemented", None))
    return tuple(sorted(result))


def _file_fingerprint(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.resolve(strict=True).open("rb") as stream:
            while chunk := stream.read(1024 * 1024):
                digest.update(chunk)
    except OSError:
        return ""
    return digest.hexdigest()


def _safe_nonnegative_int(value: Any) -> int | None:
    return (
        value
        if isinstance(value, int) and not isinstance(value, bool) and value >= 0
        else None
    )


def _safe_positive_int(value: Any) -> int | None:
    return (
        value
        if isinstance(value, int) and not isinstance(value, bool) and value > 0
        else None
    )


def _bounded_safe_metadata(value: Any, budget: list[Any], depth: int = 0) -> Any:
    if depth > _MAX_METADATA_DEPTH or budget[0] <= 0:
        budget[1] = True
        return _OMIT
    if value is None or isinstance(value, (bool, int, float)):
        try:
            size = len(json.dumps(value, allow_nan=False).encode("utf-8"))
        except (TypeError, ValueError):
            budget[1] = True
            return _OMIT
        if size > budget[0]:
            budget[1] = True
            return _OMIT
        budget[0] -= size
        return value
    if isinstance(value, str):
        if _safe_description(value) is None:
            budget[1] = True
            return _OMIT
        safe = value[:500]
        size = len(json.dumps(safe, ensure_ascii=False).encode("utf-8"))
        if size > budget[0]:
            budget[1] = True
            return _OMIT
        budget[0] -= size
        return safe
    if isinstance(value, (list, tuple)):
        if budget[0] < 2:
            budget[1] = True
            return _OMIT
        budget[0] -= 2
        output: list[Any] = []
        for index, item in enumerate(value):
            if index >= _MAX_PUBLIC_COLLECTION or budget[0] <= 0:
                budget[1] = True
                break
            safe = _bounded_safe_metadata(item, budget, depth + 1)
            if safe is not _OMIT:
                output.append(safe)
        return tuple(output)
    if isinstance(value, dict):
        if budget[0] < 2:
            budget[1] = True
            return _OMIT
        budget[0] -= 2
        output_dict: dict[str, Any] = {}
        for index, (key, item) in enumerate(
            sorted(value.items(), key=lambda pair: str(pair[0]))
        ):
            if index >= _MAX_PUBLIC_COLLECTION or budget[0] <= 0:
                budget[1] = True
                break
            if not isinstance(key, str) or not _SAFE_REF.fullmatch(key):
                budget[1] = True
                continue
            key_size = len(json.dumps(key, ensure_ascii=False).encode("utf-8"))
            if key_size > budget[0]:
                budget[1] = True
                break
            budget[0] -= key_size
            safe = _bounded_safe_metadata(item, budget, depth + 1)
            if safe is not _OMIT:
                output_dict[key] = safe
        return output_dict
    budget[1] = True
    return _OMIT


def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON key")
        result[key] = value
    return result


def _contained(path: Path, roots: tuple[Path, ...]) -> bool:
    return any(path == root or root in path.parents for root in roots)


def _validate_limit(limit: int) -> None:
    if (
        isinstance(limit, bool)
        or not isinstance(limit, int)
        or not 1 <= limit <= _MAX_PAGE_SIZE
    ):
        _invalid("Page limit must be between 1 and 100.")


def _decode_cursor(cursor: str | None, kind: str, scope: str) -> int:
    if cursor is None:
        return 0
    if not isinstance(cursor, str) or len(cursor) > _MAX_CURSOR_LENGTH:
        _invalid("Pagination cursor is invalid.")
    try:
        raw = base64.urlsafe_b64decode(
            cursor.encode("ascii") + b"=" * (-len(cursor) % 4)
        )
        value = json.loads(raw)
        if (
            not isinstance(value, dict)
            or set(value) != {"v", "k", "s", "o"}
            or value["v"] != 1
            or value["k"] != kind
            or value["s"] != scope
            or isinstance(value["o"], bool)
            or not isinstance(value["o"], int)
            or not 0 <= value["o"] <= _MAX_OFFSET
        ):
            raise ValueError
        return value["o"]
    except (UnicodeEncodeError, ValueError, TypeError, json.JSONDecodeError) as exc:
        raise DomainError(
            ErrorCode.INVALID_ARGUMENT, "Pagination cursor is invalid."
        ) from exc


def _encode_cursor(kind: str, scope: str, offset: int) -> str:
    raw = json.dumps(
        {"v": 1, "k": kind, "s": scope, "o": offset},
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _page[T](
    values: Sequence[T], offset: int, limit: int, kind: str, scope: str
) -> DiscoveryPage[T]:
    items = tuple(values[offset : offset + limit])
    next_offset = offset + len(items)
    return DiscoveryPage(
        items=items,
        next_cursor=(
            _encode_cursor(kind, scope, next_offset)
            if next_offset < len(values)
            else None
        ),
        page_limit=limit,
    )


def _invalid(message: str) -> None:
    raise DomainError(ErrorCode.INVALID_ARGUMENT, message)
