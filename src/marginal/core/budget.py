"""Thread-safe, single-flight experiment budget accounting."""

from __future__ import annotations

import math
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal, cast
from uuid import uuid4

from marginal.errors import DomainError, ErrorCode

TerminalStatus = Literal["completed", "failed", "timeout", "cancelled"]
_TERMINAL_STATUSES = {"completed", "failed", "timeout", "cancelled"}


@dataclass(frozen=True)
class Reservation:
    reservation_id: str
    request_id: str
    allowance_seconds: float
    deadline: float = field(compare=False)
    request_fingerprint: str | None = None


@dataclass(frozen=True)
class BudgetEntry:
    reservation_id: str
    request_id: str
    allowance_seconds: float
    status: TerminalStatus | Literal["running"]
    charged_seconds: float
    request_fingerprint: str | None = None


class BudgetLedger:
    """Account trials and cumulative execution time before work is launched.

    One reservation may be active at a time. Snapshots contain only relative
    charge data; a reservation left active at recovery is charged its full
    allowance because a monotonic clock value cannot be compared across runs.
    """

    def __init__(
        self,
        *,
        max_trials: int,
        max_runtime_seconds: float,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if (
            isinstance(max_trials, bool)
            or not isinstance(max_trials, int)
            or max_trials <= 0
        ):
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT, "max_trials must be a positive integer"
            )
        self._validate_seconds(max_runtime_seconds, "max_runtime_seconds")
        self.max_trials = max_trials
        self.max_runtime_seconds = float(max_runtime_seconds)
        self._clock = clock
        self._lock = threading.RLock()
        self._by_request: dict[str, BudgetEntry] = {}
        self._active: str | None = None
        self._started_at: float | None = None

    @staticmethod
    def _validate_seconds(value: float, name: str) -> None:
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or value <= 0
        ):
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT, f"{name} must be a finite positive number"
            )

    @staticmethod
    def _as_reservation(entry: BudgetEntry, deadline: float) -> Reservation:
        return Reservation(
            entry.reservation_id,
            entry.request_id,
            entry.allowance_seconds,
            deadline,
            entry.request_fingerprint,
        )

    def reserve(
        self,
        request_id: str,
        *,
        max_runtime_seconds: float,
        request_fingerprint: str | None = None,
    ) -> Reservation:
        """Atomically claim one trial and its maximum runtime allowance."""
        if not isinstance(request_id, str) or not request_id.strip():
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT, "request_id must be a non-empty string"
            )
        if request_fingerprint is not None and (
            not isinstance(request_fingerprint, str) or not request_fingerprint.strip()
        ):
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT,
                "request_fingerprint must be a non-empty string when supplied",
            )
        self._validate_seconds(max_runtime_seconds, "max_runtime_seconds")
        allowance = float(max_runtime_seconds)
        with self._lock:
            existing = self._by_request.get(request_id)
            if existing is not None:
                if (
                    existing.allowance_seconds != allowance
                    or existing.request_fingerprint != request_fingerprint
                ):
                    raise DomainError(
                        ErrorCode.INVALID_ARGUMENT,
                        "request_id was already used with different request parameters",
                    )
                deadline = (
                    self._started_at + existing.allowance_seconds
                    if self._active == existing.reservation_id
                    and self._started_at is not None
                    else 0.0
                )
                return self._as_reservation(existing, deadline)
            if self._active is not None:
                raise DomainError(
                    ErrorCode.BUDGET_EXHAUSTED, "another trial is currently reserved"
                )
            used_trials = len(self._by_request)
            charged = sum(entry.charged_seconds for entry in self._by_request.values())
            if (
                used_trials >= self.max_trials
                or charged + allowance > self.max_runtime_seconds
            ):
                raise DomainError(
                    ErrorCode.BUDGET_EXHAUSTED, "trial or runtime budget is exhausted"
                )
            reservation_id = str(uuid4())
            entry = BudgetEntry(
                reservation_id,
                request_id,
                allowance,
                "running",
                0.0,
                request_fingerprint,
            )
            started_at = self._clock()
            self._by_request[request_id] = entry
            self._active = reservation_id
            self._started_at = started_at
            return self._as_reservation(entry, started_at + allowance)

    def check_deadline(self, reservation_id: str) -> bool:
        """Return whether the active reservation's monotonic deadline elapsed."""
        with self._lock:
            entry = self._find_by_reservation(reservation_id)
            if (
                entry.status != "running"
                or self._active != reservation_id
                or self._started_at is None
            ):
                raise DomainError(
                    ErrorCode.INVALID_ARGUMENT, "reservation is not active"
                )
            return self._clock() >= self._started_at + entry.allowance_seconds

    def settle(self, reservation_id: str, *, status: str) -> BudgetEntry:
        """Close a reservation; failed and cancelled attempts remain charged."""
        if status not in _TERMINAL_STATUSES:
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT,
                "status must be completed, failed, timeout, or cancelled",
            )
        with self._lock:
            entry = self._find_by_reservation(reservation_id)
            if entry.status != "running":
                if entry.status == status:
                    return entry
                raise DomainError(
                    ErrorCode.INVALID_ARGUMENT,
                    "reservation was already settled with a different status",
                )
            if self._active != entry.reservation_id or self._started_at is None:
                raise DomainError(
                    ErrorCode.INVALID_ARGUMENT, "reservation is not active"
                )
            charge = max(0.0, self._clock() - self._started_at)
            final_status = (
                "timeout"
                if status == "completed" and charge >= entry.allowance_seconds
                else status
            )
            settled = BudgetEntry(
                entry.reservation_id,
                entry.request_id,
                entry.allowance_seconds,
                cast(TerminalStatus, final_status),
                charge,
                entry.request_fingerprint,
            )
            self._by_request[entry.request_id] = settled
            self._active = None
            self._started_at = None
            return settled

    def get_entry(self, reservation_id: str) -> BudgetEntry:
        """Read an entry using its reservation ID."""
        with self._lock:
            return self._find_by_reservation(reservation_id)

    def get_entry_by_request(self, request_id: str) -> BudgetEntry:
        """Read an entry using its idempotency request ID."""
        with self._lock:
            return self._find_by_request(request_id)

    def _find_by_request(self, request_id: str) -> BudgetEntry:
        entry = self._by_request.get(request_id)
        if entry is None:
            raise DomainError(ErrorCode.NOT_FOUND, "budget request was not found")
        return entry

    def _find_by_reservation(self, reservation_id: str) -> BudgetEntry:
        for candidate in self._by_request.values():
            if candidate.reservation_id == reservation_id:
                return candidate
        raise DomainError(ErrorCode.NOT_FOUND, "budget reservation was not found")

    def snapshot(self) -> dict[str, object]:
        """Return a JSON-compatible persistence snapshot."""
        with self._lock:
            entries = [
                {
                    "reservation_id": e.reservation_id,
                    "request_id": e.request_id,
                    "allowance_seconds": e.allowance_seconds,
                    "status": e.status,
                    "charged_seconds": e.charged_seconds,
                    "request_fingerprint": e.request_fingerprint,
                }
                for e in self._by_request.values()
            ]
            return {
                "version": 1,
                "max_trials": self.max_trials,
                "max_runtime_seconds": self.max_runtime_seconds,
                "used_trials": len(self._by_request),
                "charged_seconds": sum(
                    e.charged_seconds for e in self._by_request.values()
                ),
                "active_reservation_id": self._active,
                "entries": entries,
            }

    @classmethod
    def from_snapshot(
        cls, snapshot: dict[str, object], *, clock: Callable[[], float] = time.monotonic
    ) -> BudgetLedger:
        """Restore a snapshot, conservatively failing and charging active work."""
        try:
            if snapshot.get("version") != 1:
                raise ValueError("unsupported snapshot version")
            ledger = cls(
                max_trials=snapshot["max_trials"],  # type: ignore[arg-type]
                max_runtime_seconds=snapshot["max_runtime_seconds"],  # type: ignore[arg-type]
                clock=clock,
            )
            entries = snapshot["entries"]
            if not isinstance(entries, list):
                raise TypeError("entries must be a list")
            raw_used = len(entries)
            raw_charged = 0.0
            running_ids: list[str] = []
            reservation_ids: set[str] = set()
            for raw in entries:
                if not isinstance(raw, dict):
                    raise TypeError("entry must be an object")
                raw_charged += float(cast(float, raw["charged_seconds"]))
                raw_reservation_id = raw.get("reservation_id")
                if (
                    not isinstance(raw_reservation_id, str)
                    or raw_reservation_id in reservation_ids
                ):
                    raise ValueError("invalid or duplicate reservation id")
                reservation_ids.add(raw_reservation_id)
                if raw["status"] == "running":
                    running_ids.append(str(raw["reservation_id"]))
            if snapshot.get("used_trials") != raw_used or not math.isclose(
                float(cast(float, snapshot["charged_seconds"])),
                raw_charged,
                rel_tol=1e-12,
                abs_tol=1e-12,
            ):
                raise ValueError("snapshot accounting totals do not match entries")
            active_id = snapshot.get("active_reservation_id")
            if (running_ids[0] if len(running_ids) == 1 else None) != active_id or len(
                running_ids
            ) > 1:
                raise ValueError("active reservation does not match running entries")
            for item in entries:
                if not isinstance(item, dict):
                    raise TypeError("entry must be an object")
                status = item["status"]
                allowance = float(cast(float, item["allowance_seconds"]))
                cls._validate_seconds(allowance, "allowance_seconds")
                charged = float(cast(float, item["charged_seconds"]))
                fingerprint = item.get("request_fingerprint")
                if fingerprint is not None and (
                    not isinstance(fingerprint, str) or not fingerprint.strip()
                ):
                    raise ValueError("invalid request fingerprint")
                if status == "running":
                    if charged != 0:
                        raise ValueError(
                            "running reservation cannot have a settled charge"
                        )
                    status, charged = "failed", allowance
                if (
                    status not in _TERMINAL_STATUSES
                    or not math.isfinite(charged)
                    or charged < 0
                ):
                    raise ValueError("invalid budget entry")
                request_id = item["request_id"]
                reservation_id = item["reservation_id"]
                if (
                    not isinstance(request_id, str)
                    or not isinstance(reservation_id, str)
                    or request_id in ledger._by_request
                ):
                    raise ValueError("invalid or duplicate request id")
                ledger._by_request[request_id] = BudgetEntry(
                    reservation_id,
                    request_id,
                    allowance,
                    cast(TerminalStatus, status),
                    charged,
                    fingerprint,
                )
            if len(ledger._by_request) > ledger.max_trials:
                raise ValueError("snapshot exceeds configured trial limit")
            return ledger
        except (KeyError, TypeError, ValueError) as exc:
            raise DomainError(
                ErrorCode.INVALID_ARGUMENT, f"invalid budget snapshot: {exc}"
            ) from exc
