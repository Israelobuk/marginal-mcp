"""Typed execution adapter contract and normalized invocation result."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol, Self


@dataclass(frozen=True, slots=True)
class InvocationResult:
    output: Any
    function_latency_ns: int
    process_latency_ns: int
    cpu_seconds: float | None
    peak_rss_bytes: int | None


class Adapter(Protocol):
    def __enter__(self) -> Self: ...

    def __exit__(self, exc_type: object, exc: object, traceback: object) -> None: ...

    def invoke(self, input_value: Any) -> InvocationResult: ...
