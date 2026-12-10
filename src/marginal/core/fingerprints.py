"""Stable content and benchmark-compatibility fingerprints."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import sys
from collections.abc import Mapping
from collections.abc import Mapping as MappingABC
from typing import Any


def canonical_json(value: Any) -> bytes:
    """Serialize JSON-compatible values deterministically, rejecting NaN."""
    return json.dumps(
        _jsonable(value),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")


def fingerprint(value: Any) -> str:
    return hashlib.sha256(canonical_json(value)).hexdigest()


def content_fingerprint(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def compatibility_descriptor(
    *,
    candidate_hash: str,
    configuration: Mapping[str, Any],
    manifest_hash: str,
    data_hash: str,
    split_hash: str,
    environment_hash: str,
    dependency_hash: str,
    seed: int,
    input_order: list[str] | tuple[str, ...],
    measurement_scope: str,
    adapter_version: str,
    protocol_version: str,
    evaluator_version: str,
) -> dict[str, Any]:
    """Formal cache key inputs from PLAN §9; adding fields changes compatibility."""
    return {
        "candidate_hash": candidate_hash,
        "configuration": dict(configuration),
        "manifest_hash": manifest_hash,
        "data_hash": data_hash,
        "split_hash": split_hash,
        "environment_hash": environment_hash,
        "dependency_hash": dependency_hash,
        "seed": seed,
        "input_order": list(input_order),
        "measurement_scope": measurement_scope,
        "adapter_version": adapter_version,
        "protocol_version": protocol_version,
        "evaluator_version": evaluator_version,
    }


def compatibility_fingerprint(**descriptor_fields: Any) -> str:
    """Hash exactly the descriptor used to determine evidence cache compatibility."""
    return fingerprint(compatibility_descriptor(**descriptor_fields))


def environment_fingerprint(
    *, dependency_hash: str, instrumentation_version: str
) -> str:
    """Fingerprint host runtime facts without claiming identical load conditions."""
    return fingerprint(
        {
            "os": platform.platform(),
            "machine": platform.machine(),
            "processor": platform.processor(),
            "cpu_count": os.cpu_count(),
            "python": sys.version,
            "implementation": platform.python_implementation(),
            "thread_limits": {
                name: os.environ.get(name)
                for name in (
                    "OMP_NUM_THREADS",
                    "OPENBLAS_NUM_THREADS",
                    "MKL_NUM_THREADS",
                    "NUMEXPR_NUM_THREADS",
                    "VECLIB_MAXIMUM_THREADS",
                )
            },
            "dependency_hash": dependency_hash,
            "instrumentation_version": instrumentation_version,
        }
    )


def _jsonable(value: Any) -> Any:
    if isinstance(value, MappingABC):
        return {str(key): _jsonable(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    return value
