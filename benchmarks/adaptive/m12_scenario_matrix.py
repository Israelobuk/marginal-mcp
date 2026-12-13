"""Run matched-budget synthetic M12 policy scenarios without candidate code."""

from __future__ import annotations

import argparse
import json
import random
import statistics
from collections import defaultdict
from pathlib import Path
from typing import Any

from benchmarks.adaptive.m12_policy_eval import _run_one
from marginal.statistics.confidence import bootstrap_interval

SCENARIOS = (
    "baseline_dominant",
    "superior_alternative",
    "pareto_tradeoff",
    "infeasible_trap",
)
NOISE_PROFILES = {"stable": 0.1, "noisy": 2.0}
CANDIDATE_COUNTS = {"small": 4, "medium": 16, "large": 64}
SCENARIO_POLICIES = ("adaptive_cost_aware", "exhaustive", "random", "greedy")


def _landscape(
    candidate_count: int, scenario: str, dataset_seed: int
) -> list[dict[str, float]]:
    rng = random.Random(dataset_seed)
    costs = [rng.uniform(0.5, 2.0) for _ in range(candidate_count)]
    rows: list[dict[str, float]] = []
    for index in range(candidate_count):
        x = index / max(1, candidate_count - 1)
        if scenario == "baseline_dominant":
            latency = 0.8 if index == 0 else 1.25 + 1.1 * x
            memory = 24.0 if index == 0 else 40.0 + 60.0 * x
            quality = 0.97 if index == 0 else 0.88
        elif scenario == "superior_alternative":
            center = max(1, round((candidate_count - 1) * 0.62))
            distance = abs(index - center) / max(1, candidate_count - 1)
            latency = 0.65 + 4.0 * distance**2 if index else 1.35
            memory = 34.0 + 2.0 * distance if index else 90.0
            quality = 0.96 if index else 0.84
        elif scenario == "pareto_tradeoff":
            latency = 2.5 - 1.5 * x
            memory = 24.0 + 120.0 * x
            quality = 0.94
        elif scenario == "infeasible_trap":
            latency = 0.35 + 0.02 * x if index else 1.2
            memory = 28.0 + 25.0 * x
            quality = 0.55 if index not in {0, candidate_count - 1} else 0.93
        else:
            raise ValueError(f"unknown landscape: {scenario}")
        dataset_scale = rng.uniform(0.97, 1.03)
        rows.append(
            {
                "latency": latency * dataset_scale,
                "memory": memory * rng.uniform(0.97, 1.03),
                "quality": quality,
                "cost": 0.01 * costs[index],
            }
        )
    return rows


def _run_matrix(*, seeds: int, base_seed: int) -> dict[str, Any]:
    if seeds < 2:
        raise ValueError("at least two independent scenario seeds are required")
    runs: list[dict[str, Any]] = []
    for size_name, candidate_count in CANDIDATE_COUNTS.items():
        for scenario in SCENARIOS:
            for noise_profile, noise_scale in NOISE_PROFILES.items():
                for seed_index in range(seeds):
                    seed = base_seed + seed_index * 1_000_003 + candidate_count * 97
                    truth = _landscape(candidate_count, scenario, seed)
                    for budget in (candidate_count, candidate_count * 2):
                        for policy in SCENARIO_POLICIES:
                            outcome = _run_one(
                                policy,
                                truth,
                                seed=seed,
                                budget=budget,
                                input_scale=1.0,
                                noise_scale=noise_scale,
                            )
                            runs.append(
                                {
                                    "size": size_name,
                                    "landscape": scenario,
                                    "noise_profile": noise_profile,
                                    "policy": policy,
                                    **outcome,
                                }
                            )

    grouped: dict[tuple[str, str, str, int, str], list[dict[str, Any]]] = defaultdict(
        list
    )
    for row in runs:
        grouped[
            (
                row["size"],
                row["landscape"],
                row["noise_profile"],
                int(row["budget"]),
                row["policy"],
            )
        ].append(row)
    summaries: list[dict[str, Any]] = []
    for key, rows in sorted(grouped.items()):
        summaries.append(
            {
                "size": key[0],
                "landscape": key[1],
                "noise_profile": key[2],
                "budget": key[3],
                "policy": key[4],
                "replicate_count": len(rows),
                "mean_experiments_used": statistics.fmean(
                    row["experiments_used"] for row in rows
                ),
                "mean_synthetic_execution_seconds": statistics.fmean(
                    row["synthetic_execution_seconds"] for row in rows
                ),
                "mean_hypervolume_regret": statistics.fmean(
                    row["hypervolume_regret"] for row in rows
                ),
                "mean_true_frontier_recovery": statistics.fmean(
                    row["true_frontier_recovery_fraction"] for row in rows
                ),
                "median_first_feasible_experiments": statistics.median(values)
                if (
                    values := [
                        row["time_to_first_feasible_experiments"]
                        for row in rows
                        if row["time_to_first_feasible_experiments"] is not None
                    ]
                )
                else None,
                "median_optimizer_overhead_seconds": statistics.median(
                    row["optimizer_overhead_seconds"] for row in rows
                ),
                "mean_quality_violations": statistics.fmean(
                    row["quality_violations"] for row in rows
                ),
            }
        )

    by_scenario: dict[
        tuple[str, str, str, int], dict[str, dict[int, dict[str, Any]]]
    ] = defaultdict(dict)
    for row in runs:
        scenario_key = (
            row["size"],
            row["landscape"],
            row["noise_profile"],
            int(row["budget"]),
        )
        by_scenario[scenario_key].setdefault(row["policy"], {})[int(row["seed"])] = row
    paired_effects: list[dict[str, Any]] = []
    metrics = (
        "experiments_used",
        "synthetic_execution_seconds",
        "hypervolume_regret",
        "true_frontier_recovery_fraction",
        "time_to_first_feasible_experiments",
        "optimizer_overhead_seconds",
    )
    for scenario_key, policies in sorted(by_scenario.items()):
        adaptive = policies["adaptive_cost_aware"]
        exhaustive = policies["exhaustive"]
        matched_seeds = sorted(set(adaptive).intersection(exhaustive))
        for metric in metrics:
            differences = [
                float(adaptive[seed][metric]) - float(exhaustive[seed][metric])
                for seed in matched_seeds
                if adaptive[seed][metric] is not None
                and exhaustive[seed][metric] is not None
            ]
            seed_ids = [
                seed
                for seed in matched_seeds
                if adaptive[seed][metric] is not None
                and exhaustive[seed][metric] is not None
            ]
            if not differences:
                interval: dict[str, Any] | None = None
            else:
                ci = bootstrap_interval(
                    differences,
                    confidence_level=0.95,
                    resamples=10_000,
                    seed=base_seed + len(paired_effects),
                    block_ids=seed_ids,
                )
                interval = {
                    "estimate": ci.estimate,
                    "lower": ci.lower,
                    "upper": ci.upper,
                    "confidence_level": ci.confidence_level,
                    "method": ci.method,
                    "resamples": ci.resamples,
                    "warnings": list(ci.warnings),
                }
            paired_effects.append(
                {
                    "size": scenario_key[0],
                    "landscape": scenario_key[1],
                    "noise_profile": scenario_key[2],
                    "budget": scenario_key[3],
                    "adaptive_minus_exhaustive_metric": metric,
                    "matched_seed_count": len(differences),
                    "seed_differences": differences,
                    "interval": interval,
                }
            )

    return {
        "schema_version": 1,
        "study": "synthetic M12 candidate-space and landscape matrix",
        "seeds_per_scenario": seeds,
        "independent_dataset_policy_seed_note": "Each seed generates an independently perturbed synthetic landscape and observation stream; each policy shares that seed within its matched block.",
        "candidate_counts": CANDIDATE_COUNTS,
        "scenarios": list(SCENARIOS),
        "noise_scales": NOISE_PROFILES,
        "policies": list(SCENARIO_POLICIES),
        "budget_rule": "N and 2N experiments; exhaustive baseline stops at N while other policies may use the matched cap.",
        "experiment_count": len(runs),
        "limitations": [
            "All outcomes and costs are synthetic; no approved candidate workload executes.",
            "Only the existing 2-objective synthetic minimization frontier with a quality floor is modeled.",
            "Seeded bootstrap uncertainty describes this finite scenario generator and is not real-workload evidence.",
            "Optimizer overhead is measured locally and varies by machine load.",
        ],
        "paired_effects_adaptive_minus_exhaustive": paired_effects,
        "summaries": summaries,
        "runs": runs,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seeds", type=int, default=6)
    parser.add_argument("--base-seed", type=int, default=20261213)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = _run_matrix(seeds=args.seeds, base_seed=args.base_seed)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    markdown = [
        "# M12 Synthetic Scenario Matrix",
        "",
        f"Scenarios: {len(report['summaries'])} policy/size/landscape/noise/budget groups; {report['experiment_count']} total policy runs, each matched by synthetic seed.",
        "",
        "Seeded synthetic 95% paired bootstrap intervals compare adaptive cost-aware with exhaustive. They quantify only this scenario generator. No candidate workload code ran.",
        "",
        "| Size | Arms | Landscape | Noise | Budget | Policy | Mean experiments | Mean synthetic seconds | Mean frontier recovery | Mean hypervolume regret |",
        "|---|---:|---|---|---:|---|---:|---:|---:|---:|",
    ]
    count_by_size = CANDIDATE_COUNTS
    for row in report["summaries"]:
        markdown.append(
            f"| {row['size']} | {count_by_size[row['size']]} | {row['landscape']} | {row['noise_profile']} | {row['budget']} | {row['policy']} | {row['mean_experiments_used']:.2f} | {row['mean_synthetic_execution_seconds']:.4f} | {row['mean_true_frontier_recovery']:.3f} | {row['mean_hypervolume_regret']:.5f} |"
        )
    markdown.extend(
        [
            "",
            "Paired adaptive-minus-exhaustive effects, seed differences, and intervals are in the JSON. Positive cost/regret/experiment effects favor exhaustive; positive frontier-recovery effects favor adaptive. A confidence interval crossing zero is inconclusive under this synthetic design.",
            "",
        ]
    )
    args.output.with_suffix(".md").write_text("\n".join(markdown), encoding="utf-8")


if __name__ == "__main__":
    main()
