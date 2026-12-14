"""Small immutable, transport-neutral discovery result types."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID


@dataclass(frozen=True, slots=True)
class DiscoveryPage[T]:
    """One bounded page and its opaque continuation cursor."""

    items: tuple[T, ...]
    next_cursor: str | None
    page_limit: int


@dataclass(frozen=True, slots=True)
class WorkloadSummary:
    workload_id: str
    manifest_hash: str
    metrics: tuple[tuple[str, str], ...]
    splits: tuple[str, ...]
    description: str | None = None
    protocol_version: int = 1
    warmups: int | None = None
    repetitions: int | None = None
    max_repetitions: int | None = None
    seed: int | None = None
    objectives: Any = ()
    objectives_declared: bool = False
    constraints: Any = ()
    input_schema: Any | None = None
    output_schema: Any | None = None
    resource_limits: Any = None
    approved_candidate_count: int = 0
    execution_adapters: tuple[str, ...] = ()
    toolchains: tuple[tuple[str, str, str, str | None], ...] = ()
    evaluation_method: str = "unknown"
    compatibility_status: str = "no_compatible_history"
    approval_status: str = "approved"
    metadata_truncated: bool = False


@dataclass(frozen=True, slots=True)
class WorkloadDescription:
    workload: WorkloadSummary


@dataclass(frozen=True, slots=True)
class ApprovedCandidate:
    implementation_ref: str
    description: str | None
    supported_configurations: tuple[tuple[str, tuple[Any, ...]], ...]
    approval_status: str
    artifact_fingerprint: str
    language: str = "python"
    metadata_truncated: bool = False


@dataclass(frozen=True, slots=True)
class CandidateSummary:
    implementation_ref: str
    description: str | None
    supported_configurations: tuple[tuple[str, tuple[Any, ...]], ...]
    approval_status: str
    compatible_history_available: bool
    candidate_ids: tuple[UUID, ...] = ()
    session_ids: tuple[UUID, ...] = ()
    languages: tuple[str, ...] = ()
    content_hashes: tuple[str, ...] = ()
    artifact_fingerprint: str = ""
    candidate_count: int = 0
    session_count: int = 0
    content_hash_count: int = 0
    metadata_truncated: bool = False


@dataclass(frozen=True, slots=True)
class CompatibleHistory:
    workload_id: UUID
    split: str
    seed: int
    environment_fingerprint: str
    candidate_ids: tuple[UUID, ...]
    experiment_ids: tuple[UUID, ...]
    candidate_count: int = 0
    experiment_count: int = 0
    ids_truncated: bool = False
