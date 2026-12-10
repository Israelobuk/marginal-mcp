"""Pure optimization helpers for constraint checking and trade-off analysis."""

from marginal.optimization.constraints import (
    ConstraintAssessment,
    ConstraintStatus,
    classify_constraints,
)
from marginal.optimization.marginal import MarginalDelta, marginal_delta
from marginal.optimization.pareto import (
    ExcludedCandidate,
    ParetoResult,
    pareto_frontier,
)

__all__ = [
    "ConstraintAssessment",
    "ConstraintStatus",
    "ExcludedCandidate",
    "MarginalDelta",
    "ParetoResult",
    "classify_constraints",
    "marginal_delta",
    "pareto_frontier",
]
