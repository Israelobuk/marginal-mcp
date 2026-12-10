from __future__ import annotations

import threading

import pytest

from marginal.core.budget import BudgetLedger
from marginal.errors import DomainError, ErrorCode


class Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def test_reservation_consumes_trial_slot_and_settlement_charges_elapsed_time() -> None:
    clock = Clock()
    budget = BudgetLedger(max_trials=2, max_runtime_seconds=10.0, clock=clock)

    reservation = budget.reserve("request-1", max_runtime_seconds=6.0)
    clock.advance(2.5)
    entry = budget.settle(reservation.reservation_id, status="failed")

    assert entry.status == "failed"
    assert entry.charged_seconds == pytest.approx(2.5)
    assert budget.snapshot()["used_trials"] == 1
    assert budget.snapshot()["charged_seconds"] == pytest.approx(2.5)


def test_duplicate_request_id_is_idempotent_while_running_and_after_settlement() -> (
    None
):
    clock = Clock()
    budget = BudgetLedger(max_trials=2, max_runtime_seconds=10.0, clock=clock)

    first = budget.reserve("same-request", max_runtime_seconds=4.0)
    second = budget.reserve("same-request", max_runtime_seconds=4.0)
    clock.advance(1.0)
    settled = budget.settle(first.reservation_id, status="completed")
    retry = budget.reserve("same-request", max_runtime_seconds=4.0)

    assert second == first
    assert retry == first
    assert settled.status == "completed"
    assert budget.snapshot()["used_trials"] == 1


def test_reusing_request_id_with_different_allowance_is_rejected() -> None:
    budget = BudgetLedger(max_trials=2, max_runtime_seconds=10.0, clock=Clock())
    budget.reserve("request", max_runtime_seconds=3.0)

    with pytest.raises(DomainError) as exc:
        budget.reserve("request", max_runtime_seconds=4.0)

    assert exc.value.code == ErrorCode.INVALID_ARGUMENT


def test_denies_overlapping_reservation_to_keep_execution_serial() -> None:
    budget = BudgetLedger(max_trials=2, max_runtime_seconds=10.0, clock=Clock())
    budget.reserve("first", max_runtime_seconds=4.0)

    with pytest.raises(DomainError) as exc:
        budget.reserve("second", max_runtime_seconds=4.0)

    assert exc.value.code == ErrorCode.BUDGET_EXHAUSTED


def test_denies_reservation_that_exceeds_remaining_trial_or_runtime_budget() -> None:
    budget = BudgetLedger(max_trials=1, max_runtime_seconds=3.0, clock=Clock())

    with pytest.raises(DomainError) as exc:
        budget.reserve("too-long", max_runtime_seconds=4.0)

    assert exc.value.code == ErrorCode.BUDGET_EXHAUSTED
    assert budget.snapshot()["used_trials"] == 0


def test_deadline_uses_injected_monotonic_clock_and_cancellation_is_recorded() -> None:
    clock = Clock()
    budget = BudgetLedger(max_trials=2, max_runtime_seconds=10.0, clock=clock)
    reservation = budget.reserve("request", max_runtime_seconds=2.0)
    assert budget.check_deadline(reservation.reservation_id) is False

    clock.advance(2.1)
    assert budget.check_deadline(reservation.reservation_id) is True
    cancelled = budget.settle(reservation.reservation_id, status="cancelled")
    assert cancelled.status == "cancelled"
    assert cancelled.charged_seconds == pytest.approx(2.1)


def test_recovery_conservatively_charges_interrupted_allowance_and_preserves_idempotency() -> (
    None
):
    clock = Clock()
    budget = BudgetLedger(max_trials=3, max_runtime_seconds=12.0, clock=clock)
    finished = budget.reserve("finished", max_runtime_seconds=4.0)
    clock.advance(1.0)
    budget.settle(finished.reservation_id, status="completed")
    interrupted = budget.reserve("in-flight", max_runtime_seconds=5.0)

    restored = BudgetLedger.from_snapshot(budget.snapshot(), clock=clock)

    assert restored.snapshot()["used_trials"] == 2
    assert restored.snapshot()["charged_seconds"] == pytest.approx(6.0)
    assert restored.get_entry(interrupted.reservation_id).status == "failed"
    assert restored.reserve("in-flight", max_runtime_seconds=5.0) == interrupted


def test_concurrent_reservations_allow_only_one_active_trial() -> None:
    budget = BudgetLedger(max_trials=2, max_runtime_seconds=10.0, clock=Clock())
    barrier = threading.Barrier(3)
    results: list[str] = []
    errors: list[ErrorCode] = []

    def attempt(request_id: str) -> None:
        barrier.wait()
        try:
            budget.reserve(request_id, max_runtime_seconds=4.0)
            results.append(request_id)
        except DomainError as exc:
            errors.append(exc.code)

    threads = [threading.Thread(target=attempt, args=(str(i),)) for i in range(2)]
    for thread in threads:
        thread.start()
    barrier.wait()
    for thread in threads:
        thread.join()

    assert len(results) == 1
    assert errors == [ErrorCode.BUDGET_EXHAUSTED]


def test_rejects_invalid_limits_and_status() -> None:
    with pytest.raises(DomainError) as exc:
        BudgetLedger(max_trials=0, max_runtime_seconds=10.0, clock=Clock())
    assert exc.value.code == ErrorCode.INVALID_ARGUMENT

    budget = BudgetLedger(max_trials=1, max_runtime_seconds=10.0, clock=Clock())
    reservation = budget.reserve("request", max_runtime_seconds=2.0)
    with pytest.raises(DomainError) as exc:
        budget.settle(reservation.reservation_id, status="unknown")
    assert exc.value.code == ErrorCode.INVALID_ARGUMENT


def test_request_fingerprint_distinguishes_same_id_and_duration() -> None:
    budget = BudgetLedger(max_trials=3, max_runtime_seconds=10.0, clock=Clock())
    budget.reserve(
        "same-id", max_runtime_seconds=2.0, request_fingerprint="candidate-a"
    )

    with pytest.raises(DomainError) as exc:
        budget.reserve(
            "same-id", max_runtime_seconds=2.0, request_fingerprint="candidate-b"
        )

    assert exc.value.code == ErrorCode.INVALID_ARGUMENT


def test_deadline_overrun_is_charged_and_cannot_settle_as_success() -> None:
    clock = Clock()
    budget = BudgetLedger(max_trials=1, max_runtime_seconds=10.0, clock=clock)
    reservation = budget.reserve("overrun", max_runtime_seconds=2.0)
    clock.advance(3.25)

    entry = budget.settle(reservation.reservation_id, status="completed")

    assert entry.status == "timeout"
    assert entry.charged_seconds == pytest.approx(3.25)
    assert budget.snapshot()["charged_seconds"] == pytest.approx(3.25)


def test_snapshot_rejects_tampered_derived_accounting() -> None:
    clock = Clock()
    budget = BudgetLedger(max_trials=1, max_runtime_seconds=5.0, clock=clock)
    reservation = budget.reserve("request", max_runtime_seconds=2.0)
    clock.advance(1.0)
    budget.settle(reservation.reservation_id, status="completed")
    snapshot = budget.snapshot()
    snapshot["charged_seconds"] = 4.0

    with pytest.raises(DomainError) as exc:
        BudgetLedger.from_snapshot(snapshot, clock=Clock())

    assert exc.value.code == ErrorCode.INVALID_ARGUMENT


def test_reservation_id_lookup_is_not_shadowed_by_another_request_id() -> None:
    clock = Clock()
    budget = BudgetLedger(max_trials=3, max_runtime_seconds=10.0, clock=clock)
    first = budget.reserve("first", max_runtime_seconds=2.0)
    clock.advance(0.5)
    first_entry = budget.settle(first.reservation_id, status="completed")

    second = budget.reserve(first.reservation_id, max_runtime_seconds=2.0)
    retried = budget.settle(first.reservation_id, status="completed")

    assert retried == first_entry
    assert (
        budget.get_entry_by_request(first.reservation_id).reservation_id
        == second.reservation_id
    )


def test_identical_settlement_retry_is_read_only_and_conflicting_retry_is_rejected() -> (
    None
):
    clock = Clock()
    budget = BudgetLedger(max_trials=2, max_runtime_seconds=10.0, clock=clock)
    reservation = budget.reserve("request", max_runtime_seconds=4.0)
    clock.advance(1.0)
    first = budget.settle(reservation.reservation_id, status="failed")
    clock.advance(2.0)
    retry = budget.settle(reservation.reservation_id, status="failed")

    assert retry == first
    assert retry.charged_seconds == pytest.approx(1.0)
    with pytest.raises(DomainError) as exc:
        budget.settle(reservation.reservation_id, status="completed")
    assert exc.value.code == ErrorCode.INVALID_ARGUMENT


def test_restore_rejects_duplicate_reservation_ids() -> None:
    clock = Clock()
    budget = BudgetLedger(max_trials=2, max_runtime_seconds=10.0, clock=clock)
    first = budget.reserve("first", max_runtime_seconds=2.0)
    budget.settle(first.reservation_id, status="completed")
    second = budget.reserve("second", max_runtime_seconds=2.0)
    budget.settle(second.reservation_id, status="completed")
    snapshot = budget.snapshot()
    entries = snapshot["entries"]
    assert isinstance(entries, list)
    entries[1]["reservation_id"] = first.reservation_id

    with pytest.raises(DomainError) as exc:
        BudgetLedger.from_snapshot(snapshot, clock=clock)

    assert exc.value.code == ErrorCode.INVALID_ARGUMENT
