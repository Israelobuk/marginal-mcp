"""Statistical summaries for compatible benchmark observations."""

from marginal.statistics.comparison import ComparisonResult, compare_paired
from marginal.statistics.confidence import ConfidenceInterval, bootstrap_interval
from marginal.statistics.distributions import DistributionSummary, summarize

__all__ = [
    "ComparisonResult",
    "ConfidenceInterval",
    "DistributionSummary",
    "bootstrap_interval",
    "compare_paired",
    "summarize",
]
