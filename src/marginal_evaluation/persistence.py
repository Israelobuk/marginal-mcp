"""Append-only trial evidence persistence with integrity fingerprints."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import TYPE_CHECKING, Any

from marginal_evaluation.provenance import canonical_fingerprint

if TYPE_CHECKING:
    from marginal_evaluation.harness import TrialExecution

_MAX_RECORD_BYTES = 20_000_000
_SENSITIVE_KEY = re.compile(
    r"api[_-]?key|access[_-]?token|refresh[_-]?token|secret|password|authorization|cookie|credential",
    re.IGNORECASE,
)
_SENSITIVE_ASSIGNMENT = re.compile(
    r"(?i)(api[_-]?key|access[_-]?token|refresh[_-]?token|secret|password|authorization|cookie)\s*[:=]\s*([^\s,;]+)"
)
_SENSITIVE_VALUE = re.compile(
    r"\b(?:sk-[A-Za-z0-9_-]{16,}|gh[pousr]_[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})\b|\bBearer\s+[A-Za-z0-9._~+/-]{16,}=*",
    re.IGNORECASE,
)


class TrialJournal:
    """Single-writer append-only JSONL journal for all trial outcomes."""

    def __init__(self, path: str | Path):
        self.path = Path(os.path.abspath(path))
        current = Path(self.path.anchor)
        for part in self.path.parts[1:-1]:
            current = current / part
            if _is_link(current):
                raise ValueError(
                    "trial journal path must not traverse symlinks or junctions"
                )
        self.path.parent.mkdir(parents=True, exist_ok=True)
        if _is_link(self.path.parent) or _is_link(self.path):
            raise ValueError(
                "trial journal path must not contain symlinks or junctions"
            )
        self._known_ids = self._existing_ids()

    def _existing_ids(self) -> set[str]:
        identifiers: set[str] = set()
        if not self.path.exists():
            return identifiers
        if not self.path.is_file():
            raise ValueError("trial journal must be a regular file")
        with self.path.open("rb") as stream:
            for line_number, line in enumerate(stream, start=1):
                if len(line) > _MAX_RECORD_BYTES:
                    raise ValueError(f"trial journal record {line_number} is oversized")
                record = json.loads(line)
                fingerprint = record.pop("record_fingerprint", None)
                if (
                    not isinstance(fingerprint, str)
                    or canonical_fingerprint(record) != fingerprint
                ):
                    raise ValueError(
                        f"trial journal record {line_number} failed integrity validation"
                    )
                trial_id = record.get("trial_id")
                if not isinstance(trial_id, str) or trial_id in identifiers:
                    raise ValueError(
                        "trial journal contains a missing or duplicate trial id"
                    )
                identifiers.add(trial_id)
        return identifiers

    def append(
        self,
        execution: TrialExecution,
        *,
        trace_events: tuple[dict[str, object], ...] = (),
        artifacts: dict[str, str] | None = None,
        provenance: dict[str, Any] | None = None,
    ) -> str:
        trial_id = str(execution.plan.trial_id)
        if trial_id in self._known_ids:
            raise ValueError(
                "trial evidence is append-only and trial ids cannot be reused"
            )
        record: dict[str, Any] = {
            "trial_id": trial_id,
            "task_id": str(execution.plan.task_id),
            "condition_id": execution.plan.condition_id,
            "arm": execution.plan.arm.value,
            "seed": execution.plan.seed,
            "pair_key": execution.plan.pair_key,
            "order_index": execution.plan.order_index,
            "status": execution.status.value,
            "started_at": execution.started_at.isoformat(),
            "duration_seconds": execution.duration_seconds,
            "input_tokens": execution.input_tokens,
            "output_tokens": execution.output_tokens,
            "cost_usd": execution.cost_usd,
            "input_tokens_unavailable_reason": execution.input_tokens_unavailable_reason,
            "output_tokens_unavailable_reason": execution.output_tokens_unavailable_reason,
            "cost_unavailable_reason": execution.cost_unavailable_reason,
            "failure_reason": execution.failure_reason,
            "trace_events": trace_events,
            "artifacts": artifacts or {},
            "provenance": provenance or {},
        }
        record = _redact(record)
        record_fingerprint = canonical_fingerprint(record)
        record["record_fingerprint"] = record_fingerprint
        payload = json.dumps(
            record, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")
        if len(payload) > _MAX_RECORD_BYTES:
            raise ValueError("trial evidence exceeds the 20 MB record limit")
        with self.path.open("ab") as stream:
            stream.write(payload + b"\n")
            stream.flush()
            os.fsync(stream.fileno())
        self._known_ids.add(trial_id)
        return record_fingerprint

    def records(self) -> tuple[dict[str, Any], ...]:
        if not self.path.exists():
            return ()
        with self.path.open("r", encoding="utf-8") as stream:
            records = tuple(json.loads(line) for line in stream if line.strip())
        for record in records:
            fingerprint = record.pop("record_fingerprint", None)
            if fingerprint is not None and canonical_fingerprint(record) != fingerprint:
                raise ValueError("trial record fingerprint mismatch")
        return records


def _is_link(path: Path) -> bool:
    is_junction = getattr(path, "is_junction", None)
    return path.is_symlink() or bool(is_junction and is_junction())


def _redact(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: "[REDACTED]" if _SENSITIVE_KEY.search(key) else _redact(item)
            for key, item in value.items()
        }
    if isinstance(value, (tuple, list)):
        return [_redact(item) for item in value]
    if isinstance(value, str):
        value = _SENSITIVE_ASSIGNMENT.sub(r"\1=[REDACTED]", value)
        return _SENSITIVE_VALUE.sub("[REDACTED]", value)
    return value
