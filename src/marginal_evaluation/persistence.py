"""Append-only trial evidence persistence with integrity fingerprints."""

from __future__ import annotations

import contextlib
import hashlib
import json
import math
import os
import re
import threading
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any

from marginal_evaluation.provenance import canonical_fingerprint

if TYPE_CHECKING:
    from marginal_evaluation.harness import TrialExecution

_MAX_RECORD_BYTES = 20_000_000
_RESERVATION_MAX_BYTES = 100_000
_LOCK_GUARD = threading.Lock()
_LOCAL_LOCKS: dict[str, threading.RLock] = {}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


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
        self.reservation_path = self.path.with_name(
            self.path.name + ".reservations.jsonl"
        )
        self.stop_path = self.path.with_name(self.path.name + ".stops.jsonl")
        self.lock_path = self.path.with_name(self.path.name + ".lock")
        if (
            _is_link(self.reservation_path)
            or _is_link(self.stop_path)
            or _is_link(self.lock_path)
        ):
            raise ValueError(
                "reservation, stop ledger, and lock must not be symlinks or junctions"
            )
        self._lock_key = os.path.normcase(os.fspath(self.lock_path))
        with _LOCK_GUARD:
            self._local_lock = _LOCAL_LOCKS.setdefault(
                self._lock_key, threading.RLock()
            )

    @contextlib.contextmanager
    def _exclusive_lock(self) -> Iterator[None]:
        """Serialize quota reservations across threads and processes."""
        with self._local_lock:
            self.lock_path.parent.mkdir(parents=True, exist_ok=True)
            with self.lock_path.open("a+b") as lock_stream:
                if os.name == "nt":
                    import msvcrt

                    lock_stream.seek(0)
                    if lock_stream.read(1) == b"":
                        lock_stream.seek(0)
                        lock_stream.write(b"0")
                        lock_stream.flush()
                    lock_stream.seek(0)
                    msvcrt.locking(lock_stream.fileno(), msvcrt.LK_LOCK, 1)
                    try:
                        yield
                    finally:
                        lock_stream.seek(0)
                        msvcrt.locking(lock_stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(  # type: ignore[attr-defined]
                        lock_stream.fileno(),
                        fcntl.LOCK_EX,  # type: ignore[attr-defined]
                    )
                    try:
                        yield
                    finally:
                        fcntl.flock(  # type: ignore[attr-defined]
                            lock_stream.fileno(),
                            fcntl.LOCK_UN,  # type: ignore[attr-defined]
                        )

    def _reservation_records(self) -> list[dict[str, Any]]:
        if not self.reservation_path.exists():
            return []
        rows: list[dict[str, Any]] = []
        with self.reservation_path.open("rb") as stream:
            for line_number, line in enumerate(stream, start=1):
                if len(line) > _RESERVATION_MAX_BYTES:
                    raise ValueError(f"reservation record {line_number} is oversized")
                try:
                    row = json.loads(line)
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise ValueError(
                        f"reservation record {line_number} is malformed"
                    ) from exc
                fingerprint = row.pop("record_fingerprint", None)
                if (
                    not isinstance(fingerprint, str)
                    or canonical_fingerprint(row) != fingerprint
                ):
                    raise ValueError(
                        f"reservation record {line_number} failed integrity validation"
                    )
                rows.append(row)
        return rows

    def reservation_records(self) -> tuple[dict[str, Any], ...]:
        """Return verified durable reservations for audit and recovery."""
        if _is_link(self.reservation_path):
            raise ValueError("reservation ledger must not be a symlink or junction")
        with self._exclusive_lock():
            return tuple(self._reservation_records())

    def _stop_records(self) -> list[dict[str, Any]]:
        if not self.stop_path.exists():
            return []
        rows: list[dict[str, Any]] = []
        with self.stop_path.open("rb") as stream:
            for line_number, line in enumerate(stream, start=1):
                if len(line) > _RESERVATION_MAX_BYTES:
                    raise ValueError(f"stop record {line_number} is oversized")
                try:
                    row = json.loads(line)
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise ValueError(f"stop record {line_number} is malformed") from exc
                fingerprint = row.pop("record_fingerprint", None)
                if (
                    not isinstance(fingerprint, str)
                    or canonical_fingerprint(row) != fingerprint
                ):
                    raise ValueError(
                        f"stop record {line_number} failed integrity validation"
                    )
                rows.append(row)
        return rows

    def stop_authorization(self, authorization_fingerprint: str, reason: str) -> None:
        """Persist an irreversible terminal stop for an authorization."""
        if reason not in {"subscription_quota_exhausted", "detected_model_reroute"}:
            raise ValueError("unsupported terminal pilot stop reason")
        if _is_link(self.stop_path) or _is_link(self.lock_path):
            raise PermissionError("stop ledger or lock path is unsafe")
        with self._exclusive_lock():
            prior = self._stop_records()
            existing = [
                row
                for row in prior
                if row.get("authorization_fingerprint") == authorization_fingerprint
            ]
            if existing:
                if any(row.get("reason") != reason for row in existing):
                    raise PermissionError(
                        "authorization already has a different stop reason"
                    )
                return
            record = {
                "authorization_fingerprint": authorization_fingerprint,
                "reason": reason,
                "stopped_at": datetime.now(UTC).isoformat(),
            }
            record["record_fingerprint"] = canonical_fingerprint(record)
            payload = json.dumps(record, sort_keys=True, separators=(",", ":")).encode(
                "utf-8"
            )
            if len(payload) > _RESERVATION_MAX_BYTES:
                raise ValueError("terminal stop record exceeds the record limit")
            with self.stop_path.open("ab") as stream:
                stream.write(payload + b"\n")
                stream.flush()
                os.fsync(stream.fileno())

    def reserve_trial(
        self,
        *,
        trial_id: object,
        task_id: object,
        condition_id: str,
        arm: str,
        manifest_fingerprint: str,
        authorization_fingerprint: str,
        approved_trial_count: int,
        approved_max_cost_usd: float,
        billing_mode: str,
        execution_billing_boundary: str,
        resolved_model_version: str | None,
        evaluation_mode: str = "confirmatory_model",
        reserved_cost_usd: float,
        reserved_runtime_seconds: float,
        approved_max_trial_runtime_seconds: float,
        approved_max_total_trial_runtime_seconds: float,
        approved_max_wall_clock_seconds: float,
        task_max_trials: int,
        task_max_total_tokens: int,
        task_max_cost_usd: float,
        condition_max_trials: int,
        condition_max_total_tokens: int,
        condition_max_cost_usd: float,
        reserved_tokens: int,
    ) -> None:
        """Atomically reserve a serialized trial within durable host limits."""
        if (
            not isinstance(execution_billing_boundary, str)
            or not execution_billing_boundary.strip()
        ):
            raise PermissionError("trial reservation has no billing boundary")
        if evaluation_mode not in {"exploratory_client", "confirmatory_model"}:
            raise PermissionError("trial reservation has an unknown evaluation mode")
        if evaluation_mode == "confirmatory_model" and (
            not isinstance(resolved_model_version, str)
            or not resolved_model_version.strip()
        ):
            raise PermissionError(
                "confirmatory trial reservation has no resolved model version"
            )
        if (
            evaluation_mode == "exploratory_client"
            and resolved_model_version is not None
        ):
            raise PermissionError(
                "exploratory reservation cannot assert served model identity"
            )
        if billing_mode not in {"paid_api", "existing_subscription"}:
            raise PermissionError("trial reservation has an unknown billing mode")
        if billing_mode == "existing_subscription":
            if approved_max_cost_usd != 0 or reserved_cost_usd != 0:
                raise PermissionError(
                    "subscription-only reservations must have zero additional spend"
                )
            boundary = execution_billing_boundary.casefold()
            if any(
                exclusion not in boundary
                for exclusion in (
                    "subscription",
                    "no paid api",
                    "no purchased credits",
                    "no automatic billing",
                )
            ):
                raise PermissionError(
                    "subscription-only boundary must exclude paid API, credits, and billing"
                )
        elif reserved_cost_usd <= 0 or approved_max_cost_usd <= 0:
            raise PermissionError(
                "paid API trial reservations require positive cost headroom"
            )
        if any(
            not math.isfinite(value)
            for value in (approved_max_cost_usd, reserved_cost_usd)
        ):
            raise PermissionError("trial reservation cost limits must be finite")
        runtime_limits = (
            reserved_runtime_seconds,
            approved_max_trial_runtime_seconds,
            approved_max_total_trial_runtime_seconds,
            approved_max_wall_clock_seconds,
        )
        if any(not math.isfinite(value) or value <= 0 for value in runtime_limits):
            raise PermissionError("trial reservation runtime limits must be positive")
        if reserved_runtime_seconds > approved_max_trial_runtime_seconds:
            raise PermissionError(
                "reserved runtime exceeds the per-trial authorization"
            )
        if (
            _is_link(self.reservation_path)
            or _is_link(self.stop_path)
            or _is_link(self.lock_path)
        ):
            raise PermissionError("reservation ledger or lock path is unsafe")
        if (
            min(
                approved_trial_count,
                task_max_trials,
                condition_max_trials,
                reserved_tokens,
            )
            <= 0
        ):
            raise PermissionError("trial reservation limits must be positive")
        reserved_at_epoch = datetime.now(UTC).timestamp()
        if not math.isfinite(reserved_at_epoch):
            raise PermissionError("trial reservation timestamp is invalid")
        reservation = {
            "trial_id": str(trial_id),
            "task_id": str(task_id),
            "condition_id": condition_id,
            "arm": arm,
            "manifest_fingerprint": manifest_fingerprint,
            "authorization_fingerprint": authorization_fingerprint,
            "billing_mode": billing_mode,
            "execution_billing_boundary": execution_billing_boundary,
            "resolved_model_version": resolved_model_version,
            "evaluation_mode": evaluation_mode,
            "reserved_cost_usd": reserved_cost_usd,
            "reserved_runtime_seconds": reserved_runtime_seconds,
            "reserved_tokens": reserved_tokens,
            "approved_max_trial_runtime_seconds": approved_max_trial_runtime_seconds,
            "approved_max_total_trial_runtime_seconds": approved_max_total_trial_runtime_seconds,
            "approved_max_wall_clock_seconds": approved_max_wall_clock_seconds,
            "reserved_at_epoch": reserved_at_epoch,
        }
        with self._exclusive_lock():
            prior = self._reservation_records()
            if any(row.get("trial_id") == reservation["trial_id"] for row in prior):
                raise PermissionError("trial already has a durable reservation")
            scoped = [
                row
                for row in prior
                if row.get("authorization_fingerprint") == authorization_fingerprint
            ]
            stops = self._stop_records()
            durable_stop = next(
                (
                    row.get("reason")
                    for row in stops
                    if row.get("authorization_fingerprint") == authorization_fingerprint
                ),
                None,
            )
            if durable_stop is None:
                durable_stop = next(
                    (
                        row.get("terminal_stop_reason")
                        for row in self.records()
                        if row.get("auth_fingerprint") == authorization_fingerprint
                        and row.get("terminal_stop_reason")
                    ),
                    None,
                )
            if durable_stop is not None:
                raise PermissionError(
                    f"authorization is terminally stopped: {durable_stop}"
                )
            if any(
                row.get("manifest_fingerprint") != manifest_fingerprint
                for row in scoped
            ):
                raise PermissionError(
                    "reservation ledger manifest does not match authorization"
                )
            completed_ids = self._existing_ids()
            if any(row.get("trial_id") not in completed_ids for row in prior):
                raise PermissionError(
                    "an earlier reserved trial is incomplete; refusing to start another"
                )
            if len(scoped) >= approved_trial_count:
                raise PermissionError("reserved trials exceed host authorization")
            if (
                sum(float(row["reserved_cost_usd"]) for row in scoped)
                + reserved_cost_usd
                > approved_max_cost_usd
            ):
                raise PermissionError("reserved cost exceeds host authorization")
            if (
                sum(float(row["reserved_runtime_seconds"]) for row in scoped)
                + reserved_runtime_seconds
                > approved_max_total_trial_runtime_seconds
            ):
                raise PermissionError(
                    "reserved runtime exceeds the cumulative host authorization"
                )
            prior_epochs = [float(row["reserved_at_epoch"]) for row in scoped]
            if any(not math.isfinite(epoch) for epoch in prior_epochs):
                raise PermissionError("pilot reservation timestamp is invalid")
            if prior_epochs and reserved_at_epoch < max(prior_epochs):
                raise PermissionError("wall clock moved backwards during the pilot")
            pilot_start = min(prior_epochs, default=reserved_at_epoch)
            if (
                reserved_at_epoch - pilot_start + reserved_runtime_seconds
                > approved_max_wall_clock_seconds
            ):
                raise PermissionError("pilot wall-clock authorization is exhausted")
            same_task = [
                row
                for row in scoped
                if row.get("task_id") == str(task_id) and row.get("arm") == arm
            ]
            same_condition = [
                row for row in scoped if row.get("condition_id") == condition_id
            ]
            if len(same_task) >= task_max_trials:
                raise PermissionError("task trial count exceeds its configured budget")
            if len(same_condition) >= condition_max_trials:
                raise PermissionError(
                    "condition trial count exceeds its aggregate budget"
                )
            if (
                sum(int(row["reserved_tokens"]) for row in same_task) + reserved_tokens
                > task_max_total_tokens
            ):
                raise PermissionError(
                    "task token reservations exceed its aggregate budget"
                )
            if (
                sum(int(row["reserved_tokens"]) for row in same_condition)
                + reserved_tokens
                > condition_max_total_tokens
            ):
                raise PermissionError(
                    "condition token reservations exceed its aggregate budget"
                )
            if (
                sum(float(row["reserved_cost_usd"]) for row in same_task)
                + reserved_cost_usd
                > task_max_cost_usd
            ):
                raise PermissionError(
                    "task cost reservations exceed its aggregate budget"
                )
            if (
                sum(float(row["reserved_cost_usd"]) for row in same_condition)
                + reserved_cost_usd
                > condition_max_cost_usd
            ):
                raise PermissionError(
                    "condition cost reservations exceed its aggregate budget"
                )
            record = dict(reservation)
            record["record_fingerprint"] = canonical_fingerprint(reservation)
            payload = json.dumps(record, sort_keys=True, separators=(",", ":")).encode(
                "utf-8"
            )
            if len(payload) > _RESERVATION_MAX_BYTES:
                raise ValueError("trial reservation exceeds the record limit")
            with self.reservation_path.open("ab") as stream:
                stream.write(payload + b"\n")
                stream.flush()
                os.fsync(stream.fileno())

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
        artifact_root: str | Path | None = None,
        authorization_fingerprint: str | None = None,
        terminal_stop_reason: str | None = None,
    ) -> str:
        trial_id = str(execution.plan.trial_id)
        if terminal_stop_reason is not None:
            if terminal_stop_reason not in {
                "subscription_quota_exhausted",
                "detected_model_reroute",
            }:
                raise ValueError("unsupported terminal pilot stop reason")
            if not authorization_fingerprint:
                raise ValueError(
                    "terminal stop evidence requires an authorization fingerprint"
                )
        if trial_id in self._known_ids:
            raise ValueError(
                "trial evidence is append-only and trial ids cannot be reused"
            )
        artifact_root_value: str | None = None
        if artifact_root is not None:
            root = Path(artifact_root).absolute()
            if _is_link(root):
                raise ValueError("artifact root must not be a symlink or junction")
            root = root.resolve(strict=True)
            if not root.is_dir():
                raise ValueError("artifact root must be a directory")
            for relative_path, expected_hash in (artifacts or {}).items():
                if (
                    not relative_path
                    or "\\" in relative_path
                    or "\x00" in relative_path
                ):
                    raise ValueError("artifact paths must be relative POSIX paths")
                parts = relative_path.split("/")
                if any(part in ("", ".", "..") for part in parts):
                    raise ValueError("artifact paths must not traverse directories")
                target = root.joinpath(*parts)
                current = root
                for part in parts:
                    current = current / part
                    if _is_link(current):
                        raise ValueError("artifact evidence must not traverse symlinks")
                if not target.is_file() or _sha256(target) != expected_hash:
                    raise ValueError("artifact evidence is missing or its hash changed")
            artifact_root_value = str(root)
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
            "artifact_root": artifact_root_value,
            "provenance": provenance or {},
            "auth_fingerprint": authorization_fingerprint,
            "terminal_stop_reason": terminal_stop_reason,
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
