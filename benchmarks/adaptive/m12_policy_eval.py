"""Matched-budget policy simulation for M12 repetition allocation.

This is a deterministic synthetic policy experiment. It executes no candidate
workload and makes no claims about real application performance. The measured
quantities are policy decisions, synthetic objective observations/costs, and
actual local optimizer overhead.
"""

from __future__ import annotations

import argparse
import json
import math
import random
import statistics
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from marginal.optimization.adaptive_experiment import (
    AdaptiveBudget,
    ArmEvidence,
    recommend_experiment,
)
from marginal.statistics.confidence import bootstrap_interval

POLICIES = (
    "adaptive_cost_aware",
    "exhaustive",
    "random",
    "greedy",
    "uniform",
    "cost_unaware_bo",
)


def _landscape(candidate_count: int, input_scale: float) -> list[dict[str, float]]:
    rows: list[dict[str, float]] = []
    for index in range(candidate_count):
        x = index / max(1, candidate_count - 1)
        rows.append(
            {
                "latency": input_scale * (1.0 + 20.0 * (x - 0.73) ** 2),
                "memory": 40.0 + 160.0 * x,
                "quality": 0.72 + 0.27 * math.exp(-(((x - 0.70) / 0.23) ** 2)),
                "cost": 0.01
                + input_scale
                * (0.003 + 0.018 * ((index * 7) % candidate_count) / candidate_count),
            }
        )
    return rows


def _observation(
    truth: dict[str, float],
    seed: int,
    candidate: int,
    repeat: int,
    noise_scale: float = 1.0,
) -> dict[str, float]:
    raw: dict[str, list[float]] = {"latency": [], "memory": [], "quality": []}
    for case in range(4):
        rng = random.Random(
            seed * 1_000_003 + candidate * 10_007 + repeat * 101 + case * 17
        )
        raw["latency"].append(
            max(
                1e-6,
                rng.gauss(truth["latency"], truth["latency"] * 0.12 * noise_scale),
            )
        )
        raw["memory"].append(
            max(
                1e-6,
                rng.gauss(truth["memory"], truth["memory"] * 0.08 * noise_scale),
            )
        )
        raw["quality"].append(
            min(
                1.0,
                max(
                    0.0,
                    rng.gauss(truth["quality"], 0.025 * noise_scale),
                ),
            )
        )
    result = {key: statistics.fmean(values) for key, values in raw.items()}
    for key, values in raw.items():
        result[f"{key}_se"] = statistics.stdev(values) / math.sqrt(len(values))
    result["cost"] = truth["cost"]
    return result


def _frontier(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for point in points:
        if not any(
            other[0] <= point[0]
            and other[1] <= point[1]
            and (other[0] < point[0] or other[1] < point[1])
            for other in points
        ):
            out.append(point)
    return out


def _hypervolume(
    points: list[tuple[float, float]], reference: tuple[float, float]
) -> float:
    """Exact 2D minimization hypervolume for the small finite fixture."""
    nondominated = _frontier(points)
    ordered = sorted(nondominated)
    area = 0.0
    best_y = reference[1]
    for index, (x, y) in enumerate(ordered):
        best_y = min(best_y, y)
        next_x = ordered[index + 1][0] if index + 1 < len(ordered) else reference[0]
        if next_x > x:
            area += (next_x - x) * max(0.0, reference[1] - best_y)
    return area


def _mean(observations: list[dict[str, float]], metric: str) -> float:
    return statistics.fmean(row[metric] for row in observations)


def _stderr(observations: list[dict[str, float]], metric: str) -> float:
    if len(observations) < 2:
        return observations[0][f"{metric}_se"] if observations else 0.0
    between = statistics.stdev(row[metric] for row in observations) / math.sqrt(
        len(observations)
    )
    within = math.sqrt(
        statistics.fmean(row[f"{metric}_se"] ** 2 for row in observations)
        / len(observations)
    )
    return math.sqrt(between**2 + within**2)


def _choose_by_method(
    policy: str,
    observations: list[list[dict[str, float]]],
    truth: list[dict[str, float]],
    *,
    seed: int,
    budget: int,
    input_scale: float,
) -> int | None:
    candidates = [
        index for index, rows in enumerate(observations) if len(rows) < budget
    ]
    if not candidates:
        return None
    rng = random.Random(seed + sum(len(rows) for rows in observations) * 73)
    if policy == "random":
        return rng.choice(candidates)
    if policy == "uniform":
        fewest = min(len(observations[index]) for index in candidates)
        tied = [index for index in candidates if len(observations[index]) == fewest]
        return rng.choice(tied)
    if policy == "greedy":
        return min(
            candidates,
            key=lambda index: (
                _mean(observations[index], "latency")
                if observations[index]
                else math.inf,
                index,
            ),
        )
    if policy == "cost_unaware_bo":
        # A seeded Gaussian TPE over a finite categorical arm set, minimizing
        # latency only. Its score intentionally ignores evaluation cost.
        try:
            import optuna
        except ImportError as exc:  # pragma: no cover - optional dependency guard
            raise RuntimeError(
                "M12 policy comparison requires the adaptive extra"
            ) from exc
        study = optuna.create_study(
            direction="minimize", sampler=optuna.samplers.TPESampler(seed=seed)
        )
        for index, rows in enumerate(observations):
            for repeat, row in enumerate(rows):
                study.add_trial(
                    optuna.trial.create_trial(
                        params={"candidate": index},
                        distributions={
                            "candidate": optuna.distributions.IntDistribution(
                                0, len(truth) - 1
                            )
                        },
                        value=row["latency"],
                    )
                )
        trial = study.ask()
        proposed = trial.suggest_int("candidate", 0, len(truth) - 1)
        if proposed in candidates:
            return proposed
        return rng.choice(candidates)
    if policy == "exhaustive":
        return None
    if policy != "adaptive_cost_aware":
        raise ValueError(f"unknown policy: {policy}")

    arms = tuple(
        ArmEvidence(
            candidate_id=f"arm-{index:04d}",
            baseline=index == 0,
            repetitions=len(rows),
            correctness_passed=True if rows else None,
            objective_estimate=_mean(rows, "latency") if rows else None,
            objective_standard_error=_stderr(rows, "latency") if rows else None,
            constraint_observations=(
                (("quality", _mean(rows, "quality"), _stderr(rows, "quality")),)
                if rows
                else ()
            ),
            measured_cost_seconds=tuple(row["cost"] for row in rows),
        )
        for index, rows in enumerate(observations)
    )
    decision = recommend_experiment(
        arms,
        objective_direction="minimize",
        constraint_limits=(("quality", ">=", 0.80),),
        budget=AdaptiveBudget(
            max_experiments=budget,
            max_execution_seconds=max(1.0, budget * 1.0),
            max_wallclock_seconds=3600.0,
            max_repetitions=budget,
            minimum_confidence=0.95,
            minimum_expected_improvement_per_second=0.0,
        ),
        used_experiments=sum(map(len, observations)),
        used_execution_seconds=sum(
            row["cost"] for rows in observations for row in rows
        ),
        elapsed_wallclock_seconds=0.0,
        fallback_cost_seconds=0.05 * input_scale,
        seed=seed,
    )
    if decision.candidate_id is None:
        return None
    index = int(decision.candidate_id.removeprefix("arm-"))
    return index


def _run_one(
    policy: str,
    truth: list[dict[str, float]],
    *,
    seed: int,
    budget: int,
    input_scale: float,
    noise_scale: float = 1.0,
) -> dict[str, Any]:
    observations: list[list[dict[str, float]]] = [[] for _ in truth]
    policy_seconds = 0.0
    observations[0].append(_observation(truth[0], seed, 0, 0, noise_scale))
    order: list[int] = [0]
    if policy == "exhaustive":
        order.extend(range(1, len(truth)))
    else:
        for _step in range(budget - 1):
            start = time.perf_counter()
            candidate = _choose_by_method(
                policy,
                observations,
                truth,
                seed=seed,
                budget=budget,
                input_scale=input_scale,
            )
            policy_seconds += time.perf_counter() - start
            if candidate is None:
                break
            order.append(candidate)
            observations[candidate].append(
                _observation(
                    truth[candidate],
                    seed,
                    candidate,
                    len(observations[candidate]),
                    noise_scale,
                )
            )
    for candidate in order[: len(truth)]:
        if not observations[candidate]:
            observations[candidate].append(
                _observation(truth[candidate], seed, candidate, 0, noise_scale)
            )

    measured_frontier = [
        index
        for index, rows in enumerate(observations)
        if rows and _mean(rows, "quality") >= 0.80
    ]
    estimate_points = [
        (_mean(observations[i], "latency"), _mean(observations[i], "memory"))
        for i in measured_frontier
    ]
    true_points = [
        (truth[i]["latency"], truth[i]["memory"])
        for i in range(len(truth))
        if truth[i]["quality"] >= 0.80
    ]
    reference = (
        max(item[0] for item in true_points) * 1.1,
        max(item[1] for item in true_points) * 1.1,
    )
    true_hv = _hypervolume(true_points, reference)
    true_frontier_ids = {
        index
        for index, item in enumerate(truth)
        if item["quality"] >= 0.80
        and not any(
            other["quality"] >= 0.80
            and other["latency"] <= item["latency"]
            and other["memory"] <= item["memory"]
            and (other["latency"] < item["latency"] or other["memory"] < item["memory"])
            for other in truth
        )
    }
    estimated_frontier_local = set(_frontier(estimate_points))
    estimated_candidate_ids = {
        measured_frontier[position]
        for position, point in enumerate(estimate_points)
        if point in estimated_frontier_local
    }
    holdout_ids = sorted(estimated_candidate_ids)
    holdout_rows = [
        {
            "candidate_index": index,
            **_observation(truth[index], seed + 900_001, index, 0, noise_scale),
        }
        for index in holdout_ids
    ]
    selected_true_points = [
        (truth[index]["latency"], truth[index]["memory"])
        for index in estimated_candidate_ids
        if truth[index]["quality"] >= 0.80
    ]
    selected_true_hv = _hypervolume(selected_true_points, reference)
    true_best = min(item["latency"] for item in truth if item["quality"] >= 0.80)
    first_feasible = next(
        (
            position + 1
            for position, candidate in enumerate(order)
            if truth[candidate]["quality"] >= 0.80
        ),
        None,
    )
    true_best_feasible = min(
        item["latency"] for item in truth if item["quality"] >= 0.80
    )
    high_quality = next(
        (
            position + 1
            for position, candidate in enumerate(order)
            if truth[candidate]["quality"] >= 0.95
            and truth[candidate]["latency"] <= true_best_feasible * 1.10
        ),
        None,
    )
    selected = min(
        measured_frontier,
        key=lambda index: (_mean(observations[index], "latency"), index),
        default=None,
    )
    return {
        "seed": seed,
        "candidate_count": len(truth),
        "budget": budget,
        "experiments_used": len(order),
        "distinct_candidates": len({index for index in order}),
        "synthetic_execution_seconds": sum(truth[index]["cost"] for index in order),
        "optimizer_overhead_seconds": policy_seconds,
        "time_to_first_feasible_experiments": first_feasible,
        "time_to_high_quality_experiments": high_quality,
        "measured_feasible_frontier_size": len(_frontier(estimate_points)),
        "true_feasible_frontier_size": len(_frontier(true_points)),
        "true_frontier_recovery_fraction": len(
            estimated_candidate_ids & true_frontier_ids
        )
        / max(1, len(true_frontier_ids)),
        "true_best_latency": true_best,
        "best_measured_feasible_latency": min(
            (point[0] for point in estimate_points), default=None
        ),
        "selected_candidate_index": selected,
        "selected_candidate_true_quality": (
            truth[selected]["quality"] if selected is not None else None
        ),
        "estimated_frontier_true_hypervolume": selected_true_hv,
        "hypervolume_regret": true_hv - selected_true_hv,
        "quality_violations": sum(
            _mean(rows, "quality") < 0.80 for rows in observations if rows
        ),
        "independent_holdout_validation": holdout_rows,
        "repetitions_by_candidate": [len(rows) for rows in observations],
    }


def run_experiment(
    *,
    seeds: int = 12,
    candidate_counts: tuple[int, ...] = (8, 16),
    base_seed: int = 20261212,
) -> dict[str, Any]:
    if seeds < 2 or any(count < 3 for count in candidate_counts):
        raise ValueError(
            "at least two seeds and three candidates per space are required"
        )
    try:
        import optuna
    except ImportError as exc:  # pragma: no cover - optional dependency guard
        raise RuntimeError("M12 policy comparison requires the adaptive extra") from exc
    optuna.logging.set_verbosity(optuna.logging.WARNING)
    runs: list[dict[str, Any]] = []
    for candidate_count in candidate_counts:
        for input_scale in (1.0, 4.0):
            truth = _landscape(candidate_count, input_scale)
            budgets = (candidate_count, candidate_count * 2)
            for budget in budgets:
                for seed_index in range(seeds):
                    seed = (
                        base_seed
                        + seed_index * 100_003
                        + candidate_count * 97
                        + int(input_scale * 10)
                    )
                    for policy in POLICIES:
                        result = _run_one(
                            policy,
                            truth,
                            seed=seed,
                            budget=budget,
                            input_scale=input_scale,
                        )
                        runs.append(
                            {
                                "policy": policy,
                                "input_scale": input_scale,
                                **result,
                            }
                        )
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in runs:
        key = f"n={row['candidate_count']};scale={row['input_scale']};budget={row['budget']};policy={row['policy']}"
        grouped[key].append(row)
    summaries = {
        key: {
            "replicates": len(rows),
            "experiments_mean": statistics.fmean(
                row["experiments_used"] for row in rows
            ),
            "synthetic_execution_seconds_mean": statistics.fmean(
                row["synthetic_execution_seconds"] for row in rows
            ),
            "optimizer_overhead_seconds_median": statistics.median(
                row["optimizer_overhead_seconds"] for row in rows
            ),
            "hypervolume_regret_mean": statistics.fmean(
                row["hypervolume_regret"] for row in rows
            ),
            "frontier_recovery_mean": statistics.fmean(
                row["true_frontier_recovery_fraction"] for row in rows
            ),
            "first_feasible_experiments_median": (
                statistics.median(feasible_steps)
                if (
                    feasible_steps := [
                        row["time_to_first_feasible_experiments"]
                        for row in rows
                        if row["time_to_first_feasible_experiments"] is not None
                    ]
                )
                else None
            ),
            "high_quality_experiments_median": (
                statistics.median(high_quality_steps)
                if (
                    high_quality_steps := [
                        row["time_to_high_quality_experiments"]
                        for row in rows
                        if row["time_to_high_quality_experiments"] is not None
                    ]
                )
                else None
            ),
            "quality_violations_mean": statistics.fmean(
                row["quality_violations"] for row in rows
            ),
        }
        for key, rows in grouped.items()
    }
    paired_effects: dict[str, Any] = {}
    for scenario in sorted(
        {(row["candidate_count"], row["input_scale"], row["budget"]) for row in runs}
    ):
        count, scale, budget = scenario
        by_policy = {
            policy: sorted(
                (
                    row
                    for row in runs
                    if row["candidate_count"] == count
                    and row["input_scale"] == scale
                    and row["budget"] == budget
                    and row["policy"] == policy
                ),
                key=lambda row: row["seed"],
            )
            for policy in POLICIES
        }
        base = by_policy["exhaustive"]
        for policy in POLICIES:
            if policy == "exhaustive":
                continue
            adaptive_rows = by_policy[policy]
            for metric, unit in (
                ("hypervolume_regret", "synthetic hypervolume units"),
                ("experiments_used", "experiments"),
                ("synthetic_execution_seconds", "synthetic seconds"),
                ("optimizer_overhead_seconds", "measured seconds"),
                ("true_frontier_recovery_fraction", "fraction"),
            ):
                differences = [
                    float(left[metric]) - float(right[metric])
                    for left, right in zip(adaptive_rows, base, strict=True)
                ]
                interval = bootstrap_interval(
                    differences,
                    block_ids=[str(row["seed"]) for row in adaptive_rows],
                    resamples=5000,
                    seed=base_seed + count * 97 + budget + int(scale * 10),
                )
                paired_effects[
                    f"n={count};scale={scale};budget={budget};{policy}-minus-exhaustive-{metric}"
                ] = {
                    "mean_effect": statistics.fmean(differences),
                    "ci95": [interval.lower, interval.upper],
                    "unit": unit,
                    "paired_seeds": len(differences),
                    "interpretation": "negative means a lower metric than exhaustive; for frontier recovery, negative is worse",
                }
            paired_time = [
                (
                    left["time_to_first_feasible_experiments"],
                    right["time_to_first_feasible_experiments"],
                )
                for left, right in zip(adaptive_rows, base, strict=True)
                if left["time_to_first_feasible_experiments"] is not None
                and right["time_to_first_feasible_experiments"] is not None
            ]
            time_differences = [
                float(left) - float(right) for left, right in paired_time
            ]
            time_interval = (
                bootstrap_interval(
                    time_differences,
                    block_ids=[
                        str(left["seed"])
                        for left, right in zip(adaptive_rows, base, strict=True)
                        if left["time_to_first_feasible_experiments"] is not None
                        and right["time_to_first_feasible_experiments"] is not None
                    ],
                    resamples=5000,
                    seed=base_seed + count * 97 + budget + int(scale * 10) + 1,
                )
                if time_differences
                else None
            )
            paired_effects[
                f"n={count};scale={scale};budget={budget};{policy}-minus-exhaustive-time-to-feasible"
            ] = {
                "mean_effect": statistics.fmean(time_differences)
                if time_differences
                else None,
                "ci95": [time_interval.lower, time_interval.upper]
                if time_interval
                else None,
                "unit": "experiments to first feasible",
                "paired_seeds": len(paired_time),
                "inconclusive_pairs": len(adaptive_rows) - len(paired_time),
            }
            high_quality_pairs = [
                (left, right)
                for left, right in zip(adaptive_rows, base, strict=True)
                if left["time_to_high_quality_experiments"] is not None
                and right["time_to_high_quality_experiments"] is not None
            ]
            high_quality_differences = [
                float(left["time_to_high_quality_experiments"])
                - float(right["time_to_high_quality_experiments"])
                for left, right in high_quality_pairs
            ]
            high_quality_interval = (
                bootstrap_interval(
                    high_quality_differences,
                    block_ids=[
                        str(left["seed"]) for left, _right in high_quality_pairs
                    ],
                    resamples=5000,
                    seed=base_seed + count * 97 + budget + int(scale * 10) + 2,
                )
                if high_quality_differences
                else None
            )
            paired_effects[
                f"n={count};scale={scale};budget={budget};{policy}-minus-exhaustive-time-to-high-quality"
            ] = {
                "mean_effect": (
                    statistics.fmean(high_quality_differences)
                    if high_quality_differences
                    else None
                ),
                "ci95": (
                    [high_quality_interval.lower, high_quality_interval.upper]
                    if high_quality_interval
                    else None
                ),
                "unit": "experiments to high-quality candidate",
                "paired_seeds": len(high_quality_pairs),
                "inconclusive_pairs": len(adaptive_rows) - len(high_quality_pairs),
            }
    return {
        "schema_version": 1,
        "experiment_type": "controlled synthetic adaptive-policy simulation",
        "seed_count": seeds,
        "candidate_counts": list(candidate_counts),
        "input_scales": [1.0, 4.0],
        "policies": list(POLICIES),
        "policies_note": "Every run begins with a baseline observation. The adaptive policy covers all registered arms before repeating; exhaustive stops after one observation per arm. Random, greedy, uniform, and cost-unaware TPE may repeat or omit candidates. Costs and outcomes are deterministic synthetic models. Only optimizer overhead is measured on this host.",
        "uncertainty_note": "This run reports across-seed means and medians; it is exploratory policy evidence, not a real workload benchmark or proof of generalization.",
        "summaries": summaries,
        "paired_effects": paired_effects,
        "runs": runs,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, default=12)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    report = run_experiment(seeds=args.seeds)
    encoded = json.dumps(report, indent=2, sort_keys=True) + "\n"
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(encoded, encoding="utf-8")
    else:
        print(encoded)


if __name__ == "__main__":
    main()
