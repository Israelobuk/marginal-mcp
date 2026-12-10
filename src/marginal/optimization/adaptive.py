"""Opt-in cost-aware adaptive search over explicit finite or bounded spaces.

The policy proposes parameter configurations only. Every proposal is a prediction
and must still be evaluated by Marginal's approved benchmark path; this module
never promotes a proposal to a recommendation.
"""

from __future__ import annotations

import itertools
import math
import random
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from types import MappingProxyType
from typing import Any, Literal, cast


@dataclass(frozen=True, slots=True)
class FloatParameter:
    name: str
    low: float
    high: float
    log: bool = False
    step: float | None = None

    def __post_init__(self) -> None:
        _check_name(self.name)
        if isinstance(self.low, bool) or isinstance(self.high, bool):
            raise TypeError("float parameter bounds must be numeric")
        if not math.isfinite(self.low) or not math.isfinite(self.high):
            raise ValueError("float parameter bounds must be finite")
        if self.low >= self.high:
            raise ValueError("float parameter low must be less than high")
        if self.log and self.low <= 0:
            raise ValueError("log-scaled float parameters require positive bounds")
        if self.step is not None:
            if not math.isfinite(self.step) or self.step <= 0:
                raise ValueError("float parameter step must be finite and positive")
            if self.log:
                raise ValueError("log-scaled float parameters cannot specify a step")

    def suggest(self, trial: Any) -> float:
        return float(
            trial.suggest_float(
                self.name, self.low, self.high, log=self.log, step=self.step
            )
        )

    def values(self) -> tuple[float, ...] | None:
        if self.step is None:
            return None
        count = math.floor((self.high - self.low) / self.step)
        return tuple(self.low + index * self.step for index in range(count + 1))

    def value_count(self) -> int | None:
        if self.step is None:
            return None
        return math.floor((self.high - self.low) / self.step) + 1


@dataclass(frozen=True, slots=True)
class IntegerParameter:
    name: str
    low: int
    high: int
    step: int = 1
    log: bool = False

    def __post_init__(self) -> None:
        _check_name(self.name)
        if (
            isinstance(self.low, bool)
            or isinstance(self.high, bool)
            or not isinstance(self.low, int)
            or not isinstance(self.high, int)
        ):
            raise TypeError("integer parameter bounds must be integers")
        if self.low >= self.high:
            raise ValueError("integer parameter low must be less than high")
        if (
            isinstance(self.step, bool)
            or not isinstance(self.step, int)
            or self.step <= 0
        ):
            raise ValueError("integer parameter step must be a positive integer")
        if self.log and (self.low <= 0 or self.step != 1):
            raise ValueError(
                "log-scaled integer parameters require positive bounds and step 1"
            )

    def suggest(self, trial: Any) -> int:
        return int(
            trial.suggest_int(
                self.name, self.low, self.high, step=self.step, log=self.log
            )
        )

    def values(self) -> tuple[int, ...]:
        return tuple(range(self.low, self.high + 1, self.step))

    def value_count(self) -> int:
        return ((self.high - self.low) // self.step) + 1


@dataclass(frozen=True, slots=True)
class CategoricalParameter:
    name: str
    choices: tuple[str | int | float | bool, ...]

    def __post_init__(self) -> None:
        _check_name(self.name)
        if not self.choices:
            raise ValueError("categorical parameter requires at least one choice")
        if len(set(self.choices)) != len(self.choices):
            raise ValueError("categorical choices must be unique")
        if any(
            isinstance(item, float) and not math.isfinite(item) for item in self.choices
        ):
            raise ValueError("categorical numeric choices must be finite")

    def suggest(self, trial: Any) -> str | int | float | bool:
        return cast(
            SearchValue, trial.suggest_categorical(self.name, list(self.choices))
        )

    def values(self) -> tuple[str | int | float | bool, ...]:
        return self.choices

    def value_count(self) -> int:
        return len(self.choices)


type SearchParameter = FloatParameter | IntegerParameter | CategoricalParameter
type SearchValue = str | int | float | bool


@dataclass(frozen=True, slots=True)
class SearchSpace:
    parameters: tuple[SearchParameter, ...]

    def __post_init__(self) -> None:
        if not self.parameters:
            raise ValueError("search space must contain at least one parameter")
        if any(
            not isinstance(
                parameter, (FloatParameter, IntegerParameter, CategoricalParameter)
            )
            for parameter in self.parameters
        ):
            raise TypeError("search space entries must be typed parameter definitions")
        names = [parameter.name for parameter in self.parameters]
        if len(names) != len(set(names)):
            raise ValueError("search parameter names must be unique")

    def suggest(self, trial: Any) -> dict[str, SearchValue]:
        return {
            parameter.name: parameter.suggest(trial) for parameter in self.parameters
        }


@dataclass(frozen=True, slots=True)
class CandidateMetadata:
    """Identity binding for an observed candidate and its measured experiment."""

    candidate_id: str
    content_hash: str
    experiment_id: str

    def __post_init__(self) -> None:
        if not self.candidate_id.strip() or not self.experiment_id.strip():
            raise ValueError("candidate and experiment IDs must be non-empty")
        if not re.fullmatch(r"[0-9a-f]{64}", self.content_hash):
            raise ValueError("candidate content hash must be a lowercase SHA-256")


@dataclass(frozen=True, slots=True)
class AdaptiveProposal:
    trial_number: int
    parameters: Mapping[str, SearchValue]
    is_prediction: Literal[True] = True
    empirically_validated: Literal[False] = False


@dataclass(slots=True)
class AdaptiveSearch:
    """Optuna multi-objective TPE search over objective and measured trial cost."""

    space: SearchSpace
    seed: int = 0
    objective_direction: Literal["minimize", "maximize"] = "minimize"
    _study: Any = field(init=False, repr=False)
    _pending: dict[int, AdaptiveProposal] = field(init=False, default_factory=dict)
    _active: dict[int, Any] = field(init=False, default_factory=dict, repr=False)
    _constraint_values: dict[int, tuple[float, ...]] = field(
        init=False, default_factory=dict
    )
    _metadata: dict[int, CandidateMetadata] = field(init=False, default_factory=dict)
    _constraint_count: int | None = field(init=False, default=None)
    last_stop_reason: str = field(init=False, default="")

    def __post_init__(self) -> None:
        if isinstance(self.seed, bool) or not isinstance(self.seed, int):
            raise TypeError("adaptive search seed must be an integer")
        if self.objective_direction not in {"minimize", "maximize"}:
            raise ValueError("objective direction must be minimize or maximize")
        try:
            import optuna
        except ImportError as exc:
            raise RuntimeError(
                "AdaptiveSearch requires the optional Optuna dependency"
            ) from exc

        def constraints(trial: Any) -> tuple[float, ...]:
            stored = trial.user_attrs.get("marginal_constraint_violations", ())
            return tuple(float(value) for value in stored)

        self._study = optuna.create_study(
            directions=(self.objective_direction, "minimize"),
            sampler=optuna.samplers.TPESampler(
                seed=self.seed,
                constraints_func=constraints,
            ),
        )

    def propose(
        self,
        *,
        remaining_trials: int,
        remaining_runtime_seconds: float | None = None,
        estimated_trial_runtime_seconds: float | None = None,
    ) -> AdaptiveProposal | None:
        if (
            isinstance(remaining_trials, bool)
            or not isinstance(remaining_trials, int)
            or remaining_trials < 0
        ):
            raise ValueError("remaining trials must be a non-negative integer")
        if remaining_trials == 0:
            self._stop("Trial budget is exhausted.")
            return None
        if remaining_runtime_seconds is not None:
            if (
                isinstance(remaining_runtime_seconds, bool)
                or not math.isfinite(remaining_runtime_seconds)
                or remaining_runtime_seconds < 0
            ):
                raise ValueError("remaining runtime must be finite and non-negative")
            if estimated_trial_runtime_seconds is None:
                self._stop("A runtime estimate is required for cost-aware admission.")
                return None
            if (
                isinstance(estimated_trial_runtime_seconds, bool)
                or not math.isfinite(estimated_trial_runtime_seconds)
                or estimated_trial_runtime_seconds <= 0
            ):
                raise ValueError("estimated trial runtime must be finite and positive")
            if remaining_runtime_seconds < estimated_trial_runtime_seconds:
                self._stop("Remaining runtime cannot support one full trial.")
                return None

        trial = self._study.ask()
        proposal = AdaptiveProposal(
            trial_number=trial.number,
            parameters=MappingProxyType(self.space.suggest(trial)),
        )
        self._pending[trial.number] = proposal
        self._active[trial.number] = trial
        self.last_stop_reason = ""
        return proposal

    def observe(
        self,
        proposal: AdaptiveProposal,
        *,
        objective_value: float,
        evaluation_cost_seconds: float,
        correctness_passed: bool,
        constraint_violations: tuple[float, ...] = (),
        candidate: CandidateMetadata | None = None,
    ) -> None:
        pending = self._pending.get(proposal.trial_number)
        if pending != proposal:
            raise ValueError("proposal is not pending in this adaptive study")
        if isinstance(objective_value, bool) or not math.isfinite(objective_value):
            raise ValueError("objective value must be finite")
        if (
            isinstance(evaluation_cost_seconds, bool)
            or not math.isfinite(evaluation_cost_seconds)
            or evaluation_cost_seconds <= 0
        ):
            raise ValueError("evaluation cost must be finite and positive")
        if any(
            isinstance(value, bool) or not math.isfinite(value)
            for value in constraint_violations
        ):
            raise ValueError("constraint violations must be finite")
        if not isinstance(correctness_passed, bool):
            raise TypeError("correctness_passed must be a boolean")
        values = tuple(constraint_violations) + (0.0 if correctness_passed else 1.0,)
        if self._constraint_count is not None and len(values) != self._constraint_count:
            raise ValueError("all trials must report the same number of constraints")
        self._constraint_count = len(values)
        # Optuna's ask trial is retained internally; set attrs before telling so its
        # constrained TPE sampler sees hard-constraint status on the next proposal.
        active = self._active[proposal.trial_number]
        active.set_user_attr("marginal_constraint_violations", list(values))
        if candidate is not None:
            active.set_user_attr(
                "marginal_candidate_metadata",
                {
                    "candidate_id": candidate.candidate_id,
                    "content_hash": candidate.content_hash,
                    "experiment_id": candidate.experiment_id,
                },
            )
            self._metadata[proposal.trial_number] = candidate
        self._study.tell(
            active,
            (objective_value, evaluation_cost_seconds),
        )
        self._constraint_values[proposal.trial_number] = values
        del self._pending[proposal.trial_number]
        del self._active[proposal.trial_number]

    def seed_observation(
        self,
        *,
        parameters: Mapping[str, SearchValue],
        objective_value: float,
        evaluation_cost_seconds: float,
        correctness_passed: bool,
        constraint_violations: tuple[float, ...] = (),
        candidate: CandidateMetadata,
    ) -> int:
        """Hydrate one completed benchmark observation into a fresh study.

        Callers must supply only completed benchmark-phase evidence. Validation and
        holdout observations must remain outside the adaptive training history.
        """
        import optuna

        if set(parameters) != {parameter.name for parameter in self.space.parameters}:
            raise ValueError(
                "seed configuration fields must match the typed search space"
            )
        if not isinstance(candidate, CandidateMetadata):
            raise TypeError("seed observations require typed candidate metadata")
        normalized = {
            parameter.name: _validate_parameter_value(
                parameter, parameters[parameter.name]
            )
            for parameter in self.space.parameters
        }
        if isinstance(objective_value, bool) or not math.isfinite(objective_value):
            raise ValueError("objective value must be finite")
        if (
            isinstance(evaluation_cost_seconds, bool)
            or not math.isfinite(evaluation_cost_seconds)
            or evaluation_cost_seconds <= 0
        ):
            raise ValueError("evaluation cost must be finite and positive")
        if any(
            isinstance(value, bool) or not math.isfinite(value)
            for value in constraint_violations
        ):
            raise ValueError("constraint violations must be finite")
        if not isinstance(correctness_passed, bool):
            raise TypeError("correctness_passed must be a boolean")
        values = tuple(constraint_violations) + (0.0 if correctness_passed else 1.0,)
        if self._constraint_count is not None and len(values) != self._constraint_count:
            raise ValueError("all trials must report the same number of constraints")

        distributions = {
            parameter.name: _optuna_distribution(optuna, parameter)
            for parameter in self.space.parameters
        }
        trial = optuna.trial.create_trial(
            values=(objective_value, evaluation_cost_seconds),
            params=normalized,
            distributions=distributions,
            user_attrs={
                "marginal_constraint_violations": list(values),
                "marginal_candidate_metadata": {
                    "candidate_id": candidate.candidate_id,
                    "content_hash": candidate.content_hash,
                    "experiment_id": candidate.experiment_id,
                },
            },
        )
        self._study.add_trial(trial)
        trial_number = cast(int, self._study.trials[-1].number)
        self._constraint_count = len(values)
        self._constraint_values[trial_number] = values
        self._metadata[trial_number] = candidate
        return trial_number

    def constraint_values(self, trial_number: int) -> tuple[float, ...]:
        return self._constraint_values[trial_number]

    def candidate_metadata(self, trial_number: int) -> CandidateMetadata | None:
        return self._metadata.get(trial_number)

    def _stop(self, reason: str) -> None:
        self.last_stop_reason = reason


def enumerate_configurations(
    space: SearchSpace, *, limit: int
) -> tuple[dict[str, SearchValue], ...]:
    """Return a deterministic exhaustive baseline for a finite discrete space."""
    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise ValueError("limit must be a positive integer")
    dimensions: list[tuple[SearchValue, ...]] = []
    total = 1
    for parameter in space.parameters:
        count = parameter.value_count()
        if count is None:
            raise ValueError("exhaustive baseline requires stepped finite parameters")
        total *= count
        if total > limit:
            raise ValueError("search space exceeds the exhaustive enumeration limit")
        values = parameter.values()
        if values is None:
            raise ValueError("exhaustive baseline requires stepped finite parameters")
        dimensions.append(values)
    return tuple(
        dict(zip((item.name for item in space.parameters), values, strict=True))
        for values in itertools.product(*dimensions)
    )


def random_configuration(space: SearchSpace, *, seed: int) -> dict[str, SearchValue]:
    """Draw one reproducible random baseline configuration from the same space."""
    rng = random.Random(seed)
    config: dict[str, SearchValue] = {}
    for parameter in space.parameters:
        if isinstance(parameter, CategoricalParameter):
            value: SearchValue = rng.choice(parameter.choices)
        elif isinstance(parameter, IntegerParameter):
            value = rng.randrange(parameter.low, parameter.high + 1, parameter.step)
        else:
            if parameter.step is not None:
                count = math.floor((parameter.high - parameter.low) / parameter.step)
                value = parameter.low + rng.randrange(count + 1) * parameter.step
            elif parameter.log:
                value = math.exp(
                    rng.uniform(math.log(parameter.low), math.log(parameter.high))
                )
            else:
                value = rng.uniform(parameter.low, parameter.high)
        config[parameter.name] = value
    return config


def _check_name(name: str) -> None:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("search parameter names must be non-empty strings")


def _validate_parameter_value(parameter: SearchParameter, value: Any) -> SearchValue:
    if isinstance(parameter, CategoricalParameter):
        if not any(
            type(value) is type(choice) and value == choice
            for choice in parameter.choices
        ):
            raise ValueError(
                f"seed value for {parameter.name!r} is outside the typed search space"
            )
        return cast(SearchValue, value)
    if isinstance(parameter, IntegerParameter):
        if isinstance(value, bool) or not isinstance(value, int):
            raise TypeError(f"seed value for {parameter.name!r} must be an integer")
        if (
            not parameter.low <= value <= parameter.high
            or (value - parameter.low) % parameter.step
        ):
            raise ValueError(
                f"seed value for {parameter.name!r} is outside the typed search space"
            )
        return value
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"seed value for {parameter.name!r} must be numeric")
    number = float(value)
    if not math.isfinite(number) or not parameter.low <= number <= parameter.high:
        raise ValueError(
            f"seed value for {parameter.name!r} is outside the typed search space"
        )
    if parameter.step is not None:
        quotient = (number - parameter.low) / parameter.step
        if not math.isclose(quotient, round(quotient), rel_tol=1e-9, abs_tol=1e-9):
            raise ValueError(
                f"seed value for {parameter.name!r} is outside the typed search space"
            )
    return number


def _optuna_distribution(optuna: Any, parameter: SearchParameter) -> Any:
    if isinstance(parameter, CategoricalParameter):
        return optuna.distributions.CategoricalDistribution(list(parameter.choices))
    if isinstance(parameter, IntegerParameter):
        return optuna.distributions.IntDistribution(
            parameter.low,
            parameter.high,
            log=parameter.log,
            step=parameter.step,
        )
    return optuna.distributions.FloatDistribution(
        parameter.low,
        parameter.high,
        log=parameter.log,
        step=parameter.step,
    )
