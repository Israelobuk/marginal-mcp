"""Public error identifiers shared by domain services and transport adapters."""

from enum import StrEnum


class ErrorCode(StrEnum):
    INVALID_ARGUMENT = "INVALID_ARGUMENT"
    NOT_FOUND = "NOT_FOUND"
    NOT_APPROVED = "NOT_APPROVED"
    ARTIFACT_CHANGED = "ARTIFACT_CHANGED"
    BUDGET_EXHAUSTED = "BUDGET_EXHAUSTED"
    INCOMPATIBLE_EVIDENCE = "INCOMPATIBLE_EVIDENCE"
    EXECUTION_FAILED = "EXECUTION_FAILED"
    TOOLCHAIN_UNAVAILABLE = "TOOLCHAIN_UNAVAILABLE"
    BUILD_FAILED = "BUILD_FAILED"
    BUILD_TIMEOUT = "BUILD_TIMEOUT"
    TIMEOUT = "TIMEOUT"
    CANCELLED = "CANCELLED"
    UNSUPPORTED_PLATFORM = "UNSUPPORTED_PLATFORM"
    STORAGE_ERROR = "STORAGE_ERROR"


class DomainError(Exception):
    """A domain failure with a bounded caller-safe explanation."""

    def __init__(self, code: ErrorCode, message: str) -> None:
        super().__init__(message)
        self.code = code
