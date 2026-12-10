"""Compare Optuna TPE, seeded random and exhaustive search at equal budgets.

This is a deterministic simulation, not a candidate-runtime benchmark. Search
targets and held-out targets are independently generated. The finite lattice is
small enough that exhaustive search is a true reference under the same budget.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import statistics
import time
from collections.abc import Sequence
from typing import Any

from marginal.optimization.adaptive import (
    AdaptiveSearch,
    CandidateMetadata,
    CategoricalParameter,
    SearchSpace,
    enumerate_configurations,
    random_configuration,
)

POLICIES = ("optuna_tpe", "seeded_random", "exhaustive")


def _make_space(grid_size: int) -> tuple[SearchSpace, tuple[int, ...]]:
    low = -(grid_size // 2)
    choices = tuple(range(low, low + grid_size))
    return SearchSpace(
        (
            CategoricalParameter("x", choices),
            CategoricalParameter("y", choices),
        )
    ), choices


def _make_targets(seed: int, count: int) -> tuple[tuple[float, float], ...]:
    rng = random.Random(seed)
    return tuple((rng.gauss(1.1, 0.55), rng.gauss(1.8, 0.55)) for _ in range(count))


def _loss(config: dict[str, Any], targets: Sequence[tuple[float, float]]) -> float:
    x, y = float(config["x"]), float(config["y"])
    return statistics.fmean(
        (x - target_x) ** 2 + (y - target_y) ** 2 for target_x, target_y in targets
    )


def _violation(config: dict[str, Any]) -> float:
    return max(0.0, 1.0 - float(config["x"]) - float(config["y"]))


def _synthetic_cost_seconds(config: dict[str, Any]) -> float:
    """Declared deterministic cost model; not wall-clock measurement."""
    x, y = float(config["x"]), float(config["y"])
    return 0.001 + 0.0002 * (abs(x + 1) + 0.8 * abs(y))


def _score_search(
    configs: Sequence[dict[str, Any]], search_targets: Sequence[tuple[float, float]]
) -> list[dict[str, Any]]:
    return [
        {
            "parameters": config,
            "search_loss": _loss(config, search_targets),
            "constraint_violation": _violation(config),
            "synthetic_cost_seconds": _synthetic_cost_seconds(config),
        }
        for config in configs
    ]


def _select(records: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    feasible = [record for record in records if record["constraint_violation"] <= 0]
    if not feasible:
        return None
    return min(
        feasible,
        key=lambda record: (
            record["search_loss"],
            record["synthetic_cost_seconds"],
            record["parameters"]["x"],
            record["parameters"]["y"],
        ),
    )


def _adaptive_search(
    space: SearchSpace,
    budget: int,
    seed: int,
    search_targets: Sequence[tuple[float, float]],
    policy: str,
    replicate: int,
) -> list[dict[str, Any]]:
    import optuna

    optuna.logging.set_verbosity(optuna.logging.WARNING)
    optimizer = AdaptiveSearch(space, seed=seed)
    records: list[dict[str, Any]] = []
    for index in range(budget):
        proposal = optimizer.propose(remaining_trials=budget - index)
        if proposal is None:
            raise RuntimeError(optimizer.last_stop_reason or "TPE returned no proposal")
        config = dict(proposal.parameters)
        loss = _loss(config, search_targets)
        violation = _violation(config)
        cost = _synthetic_cost_seconds(config)
        digest = hashlib.sha256(
            json.dumps(config, sort_keys=True, separators=(",", ":")).encode()
        ).hexdigest()
        optimizer.observe(
            proposal,
            objective_value=loss,
            evaluation_cost_seconds=cost,
            correctness_passed=True,
            constraint_violations=(violation,),
            candidate=CandidateMetadata(
                candidate_id=f"{policy}-{replicate}-{index}",
                content_hash=digest,
                experiment_id=f"{policy}-{replicate}-trial-{index}",
            ),
        )
        records.append(
            {
                "parameters": config,
                "search_loss": loss,
                "constraint_violation": violation,
                "synthetic_cost_seconds": cost,
            }
        )
    return records


def _random_search(
    space: SearchSpace,
    budget: int,
    seed: int,
    search_targets: Sequence[tuple[float, float]],
) -> list[dict[str, Any]]:
    configs = [
        random_configuration(space, seed=seed + index * 104_729)
        for index in range(budget)
    ]
    return _score_search(configs, search_targets)


def _test_evaluation(
    selected: dict[str, Any] | None,
    configs: Sequence[dict[str, Any]],
    test_targets: Sequence[tuple[float, float]],
) -> tuple[float | None, float, float | None]:
    feasible = [config for config in configs if _violation(config) <= 0]
    oracle_loss = min(_loss(config, test_targets) for config in feasible)
    if selected is None:
        return None, oracle_loss, None
    test_loss = _loss(selected["parameters"], test_targets)
    return test_loss, oracle_loss, max(0.0, test_loss - oracle_loss)


def run_benchmark(
    *,
    replicates: int = 8,
    grid_size: int = 8,
    samples_per_split: int = 64,
    seed: int = 20261210,
    search_budget: int | None = None,
) -> dict[str, Any]:
    """Run matched-budget trials and independent held-out evaluations."""
    if isinstance(replicates, bool) or replicates <= 0:
        raise ValueError("replicates must be positive")
    if isinstance(grid_size, bool) or grid_size < 2:
        raise ValueError("grid size must be at least two")
    if isinstance(samples_per_split, bool) or samples_per_split <= 0:
        raise ValueError("samples per split must be positive")
    space, choices = _make_space(grid_size)
    all_configs = enumerate_configurations(space, limit=grid_size * grid_size)
    budget = search_budget if search_budget is not None else len(all_configs)
    if budget != len(all_configs):
        raise ValueError(
            "search budget must equal the grid size for matched exhaustive comparison"
        )
    exhaustive_configs = all_configs

    report: dict[str, Any] = {
        "workload": {
            "name": "constrained-quadratic-v1",
            "kind": "deterministic synthetic simulation",
            "parameters": {"x": list(choices), "y": list(choices)},
            "feasibility": "x + y >= 1",
            "search_objective": "mean squared distance to search-split targets; minimize",
            "search_cost": "0.001 + 0.0002 * (abs(x + 1) + 0.8 * abs(y)) synthetic seconds model",
            "search_and_test_splits": "independent seeded target samples",
            "test_oracle": "best feasible config on held-out split, computed post-search for regret only",
            "heldout_evaluations_per_policy_run": "selected configuration plus all grid points for a post-search oracle; excluded from matched search budget",
        },
        "seed": seed,
        "replicates": replicates,
        "samples_per_split": samples_per_split,
        "search_budget": budget,
        "policies": {},
    }

    for policy in POLICIES:
        runs: list[dict[str, Any]] = []
        wall_times: list[float] = []
        for replicate in range(replicates):
            search_seed = seed + replicate * 100_003 + 101
            test_seed = seed + replicate * 100_003 + 50_011
            if search_seed == test_seed:
                raise AssertionError("search and test seeds must be independent")
            search_targets = _make_targets(search_seed, samples_per_split)
            start = time.perf_counter()
            if policy == "optuna_tpe":
                trials = _adaptive_search(
                    space,
                    budget,
                    search_seed,
                    search_targets,
                    policy,
                    replicate,
                )
            elif policy == "seeded_random":
                trials = _random_search(space, budget, search_seed, search_targets)
            else:
                trials = _score_search(exhaustive_configs, search_targets)
            wall_times.append(time.perf_counter() - start)
            selected = _select(trials)
            test_targets = _make_targets(test_seed, samples_per_split)
            test_loss, oracle_loss, regret = _test_evaluation(
                selected, exhaustive_configs, test_targets
            )
            runs.append(
                {
                    "replicate": replicate,
                    "search_seed": search_seed,
                    "test_seed": test_seed,
                    "trial_count": len(trials),
                    "unique_configurations": len(
                        {tuple(sorted(trial["parameters"].items())) for trial in trials}
                    ),
                    "feasible_search_trials": sum(
                        trial["constraint_violation"] <= 0 for trial in trials
                    ),
                    "synthetic_search_cost_seconds": round(
                        math.fsum(trial["synthetic_cost_seconds"] for trial in trials),
                        9,
                    ),
                    "search_best_feasible_loss": (
                        None if selected is None else selected["search_loss"]
                    ),
                    "selected_parameters": (
                        None if selected is None else selected["parameters"]
                    ),
                    "selected_is_empirical": selected is not None,
                    "heldout_test_loss": test_loss,
                    "heldout_oracle_loss": oracle_loss,
                    "test_regret": regret,
                    "heldout_feasible": (
                        False
                        if selected is None
                        else _violation(selected["parameters"]) <= 0
                    ),
                }
            )
        regrets = [run["test_regret"] for run in runs if run["test_regret"] is not None]
        costs = [run["synthetic_search_cost_seconds"] for run in runs]
        report["policies"][policy] = {
            "runs": runs,
            "trial_count_min": min(run["trial_count"] for run in runs),
            "trial_count_max": max(run["trial_count"] for run in runs),
            "synthetic_search_cost_seconds_median": statistics.median(costs),
            "heldout_test_regret_median": (
                None if not regrets else statistics.median(regrets)
            ),
            "heldout_test_regret_range": None
            if not regrets
            else [min(regrets), max(regrets)],
            "control_plane_wall_seconds_median": statistics.median(wall_times),
        }
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replicates", type=int, default=8)
    parser.add_argument("--grid-size", type=int, default=8)
    parser.add_argument("--samples-per-split", type=int, default=64)
    parser.add_argument("--seed", type=int, default=20261210)
    parser.add_argument("--search-budget", type=int)
    args = parser.parse_args()
    print(
        json.dumps(
            run_benchmark(
                replicates=args.replicates,
                grid_size=args.grid_size,
                samples_per_split=args.samples_per_split,
                seed=args.seed,
                search_budget=args.search_budget,
            ),
            indent=2,
            sort_keys=True,
        )
    )


if __name__ == "__main__":
    main()
