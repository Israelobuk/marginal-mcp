"""Read-only discovery of host-approved workloads and persisted evidence."""

from marginal.discovery.service import DiscoveryService
from marginal.discovery.types import (
    ApprovedCandidate,
    CandidateSummary,
    CompatibleHistory,
    DiscoveryPage,
    WorkloadDescription,
    WorkloadSummary,
)

__all__ = [
    "ApprovedCandidate",
    "CandidateSummary",
    "CompatibleHistory",
    "DiscoveryPage",
    "DiscoveryService",
    "WorkloadDescription",
    "WorkloadSummary",
]
