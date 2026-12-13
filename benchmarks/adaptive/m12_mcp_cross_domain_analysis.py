"""Summarize the retained actual-MCP cross-domain policy study."""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, cast


def _read(path: Path) -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(path.read_text(encoding="utf-8")))


def _main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--study", type=Path, required=True)
    parser.add_argument("--readback", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    study = _read(args.study)
    readback = _read(args.readback)
    by_session = {str(row["session_id"]): row for row in readback["sessions"]}
    summaries: list[dict[str, Any]] = []
    policy_groups: dict[tuple[str, str, int], list[dict[str, Any]]] = defaultdict(list)
    runs_by_condition: dict[tuple[str, int, int, str], dict[str, Any]] = {}
    signal_counts: Counter[tuple[str, str]] = Counter()

    for run in study["runs"]:
        session_id = str(run["session_id"])
        fresh = by_session[session_id]
        recommendation = run["optimizer_recommendation"]
        arm_by_id = {
            candidate_id: next(
                (
                    {
                        "implementation_ref": key.split("[", 1)[0],
                        "configuration": key.split("[", 1)[1][:-1],
                    }
                    for key, value in run["candidate_ids"].items()
                    if value == candidate_id
                ),
                {"implementation_ref": "unknown", "configuration": "{}"},
            )
            for candidate_id in run["candidate_ids"].values()
        }
        frontier = [arm_by_id[item] for item in recommendation.get("frontier", [])]
        selected_id = recommendation.get("selected_candidate_id")
        selected = arm_by_id.get(selected_id) if isinstance(selected_id, str) else None
        row = {
            "session_id": session_id,
            "workload_id": run["workload_id"],
            "policy": run["policy"],
            "budget": run["budget"],
            "seed": run["seed"],
            "candidate_arm_count": run["candidate_arm_count"],
            "distinct_candidates_tested": len(
                {item["candidate_id"] for item in run["experiments"]}
            ),
            "experiment_count": run["experiment_count"],
            "charged_execution_seconds_including_holdout": run[
                "charged_execution_seconds"
            ],
            "selected_candidate": selected,
            "optimizer_status": recommendation.get("status"),
            "frontier": frontier,
            "infeasible_count": len(recommendation.get("infeasible", [])),
            "indeterminate_count": len(recommendation.get("indeterminate", [])),
            "correctness_outcomes": [
                {
                    "implementation_ref": item["implementation_ref"],
                    "correctness": item["correctness"],
                    "execution_status": item.get("execution_status"),
                }
                for item in run["experiments"]
            ],
            "holdout_status": run["holdout_validation"].get("validation_status"),
            "holdout_correctness": run["holdout_validation"].get("correctness"),
            "holdout_metrics": run["holdout_validation"].get("metrics", []),
            "persisted_experiment_ids_verified": fresh[
                "persisted_experiment_ids_verified"
            ],
            "baseline_paired_comparison": fresh["comparison"],
        }
        summaries.append(row)
        policy_groups[(row["workload_id"], row["policy"], row["budget"])].append(row)
        runs_by_condition[
            (
                row["workload_id"],
                int(row["budget"]),
                int(row["seed"]),
                str(row["policy"]),
            )
        ] = run
        comparison = fresh["comparison"]
        if comparison is not None:
            for effect in comparison["metrics"]:
                interval = effect["interval"]
                if effect["metric"] == "function_latency_ms":
                    direction = (
                        "faster"
                        if interval["upper"] < 0
                        else "slower"
                        if interval["lower"] > 0
                        else "inconclusive"
                    )
                    signal_counts[(row["workload_id"], direction)] += 1
                if effect["metric"] == "function_throughput_per_second":
                    direction = (
                        "higher_throughput"
                        if interval["lower"] > 0
                        else "lower_throughput"
                        if interval["upper"] < 0
                        else "throughput_inconclusive"
                    )
                    signal_counts[(row["workload_id"], direction)] += 1

    grouped: list[dict[str, Any]] = []
    for (workload_id, policy, budget), rows in sorted(policy_groups.items()):
        costs = [
            float(row["charged_execution_seconds_including_holdout"]) for row in rows
        ]
        grouped.append(
            {
                "workload_id": workload_id,
                "policy": policy,
                "budget": budget,
                "seed_count": len(rows),
                "seed_values": [row["seed"] for row in rows],
                "mean_charged_execution_seconds_including_holdout": sum(costs)
                / len(costs),
                "seed_cost_range_seconds": [min(costs), max(costs)],
                "mean_experiment_count": sum(
                    int(row["experiment_count"]) for row in rows
                )
                / len(rows),
                "selected_implementations": [
                    row["selected_candidate"]["implementation_ref"]
                    if row["selected_candidate"]
                    else None
                    for row in rows
                ],
                "holdout_confirmations": sum(
                    row["holdout_status"] == "confirmed"
                    and row["holdout_correctness"] == "passed"
                    for row in rows
                ),
                "frontier_sizes": [len(row["frontier"]) for row in rows],
                "indeterminate_counts": [row["indeterminate_count"] for row in rows],
            }
        )

    report = {
        "study_complete": study.get("complete"),
        "approved_workload_count": len(study["verified_approvals"]),
        "session_count": len(summaries),
        "fresh_mcp_readback_count": readback["readback_count"],
        "all_persisted_experiment_ids_verified": readback[
            "all_experiment_ids_verified"
        ],
        "fresh_pairwise_comparison_count": readback["comparison_count"],
        "failed_or_incomplete_setup_attempts": study["failed_or_incomplete_attempts"],
        "policy_seed_count": len(study["policy_seeds"]),
        "policy_seed_note": study["input_seed_note"],
        "measurement_note": "Per-session paired MCP comparisons carry seeded 95% block-bootstrap intervals over the workload's repeated cases. Policy-level differences have only two policy seeds; no generalizable policy confidence interval is claimed.",
        "resource_note": "CPU and peak RSS are sampled process-tree measurements; only the host runtime deadline is enforced. Database function latency includes initialization/loading, optional index creation, and query work; database process latency also includes protocol overhead.",
        "signal_counts": [
            {"workload_id": key[0], "signal": key[1], "count": count}
            for key, count in sorted(signal_counts.items())
        ],
        "policy_summaries": grouped,
        "paired_budget_deltas_vs_fixed_order": [
            {
                "workload_id": workload_id,
                "budget": budget,
                "policy": policy,
                "seed_deltas": [
                    {
                        "seed": seed,
                        "charged_execution_seconds_delta_including_holdout": float(
                            runs_by_condition[(workload_id, budget, seed, policy)][
                                "charged_execution_seconds"
                            ]
                        )
                        - float(
                            runs_by_condition[
                                (workload_id, budget, seed, "fixed_order")
                            ]["charged_execution_seconds"]
                        ),
                        "benchmark_experiment_count_delta": int(
                            runs_by_condition[(workload_id, budget, seed, policy)][
                                "experiment_count"
                            ]
                        )
                        - int(
                            runs_by_condition[
                                (workload_id, budget, seed, "fixed_order")
                            ]["experiment_count"]
                        ),
                    }
                    for seed in study["policy_seeds"]
                    if (workload_id, budget, seed, policy) in runs_by_condition
                    and (workload_id, budget, seed, "fixed_order") in runs_by_condition
                ],
            }
            for workload_id in study["verified_approvals"]
            for budget in sorted(
                {
                    int(run["budget"])
                    for run in study["runs"]
                    if run["workload_id"] == workload_id
                }
            )
            for policy in ("adaptive_full_coverage", "adaptive_budgeted_subset")
        ],
        "sessions": summaries,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8"
    )
    markdown = [
        "# M12 Actual MCP Cross-Domain Policy Study",
        "",
        f"Completed sessions: **{len(summaries)}** across **{len(study['verified_approvals'])}** host-approved workloads. Fresh MCP readbacks: **{readback['readback_count']}**; persisted experiment ID sets verified: **{readback['all_experiment_ids_verified']}**. Pairwise comparisons: **{readback['comparison_count']}**.",
        "",
        "Two optimizer seeds were used per policy and budget, while each host-pinned workload retained its approved input seed. Policy-level ranges are descriptive only; two seeds do not support a reliable policy-level confidence interval. Within-session candidate effects use the MCP paired 95% seeded block-bootstrap interval over repeated workload cases.",
        "",
        "CPU and peak RSS are sampled process-tree observations; only the host runtime deadline is enforced. Database timing combines initialization/loading, optional index creation, and query execution for function latency; process latency includes protocol overhead.",
        "",
        "The failed sorting session setup (`values/s` supplied instead of the approved `items/s`) was rejected before candidate execution, retained in the evidence, corrected from the pinned manifest, and resumed.",
        "",
        "| Workload | Policy | Trial budget | Mean experiments | Mean charged seconds incl. holdout | Selected implementations (two seeds) | Holdouts confirmed | Frontier sizes |",
        "|---|---|---:|---:|---:|---|---:|---|",
    ]
    for item in grouped:
        markdown.append(
            f"| {item['workload_id']} | {item['policy']} | {item['budget']} | {item['mean_experiment_count']:.1f} | {item['mean_charged_execution_seconds_including_holdout']:.3f} | {', '.join(item['selected_implementations'])} | {item['holdout_confirmations']}/{item['seed_count']} | {', '.join(str(value) for value in item['frontier_sizes'])} |"
        )
    markdown.extend(
        [
            "",
            "Paired charged-execution and trial-count deltas versus fixed order (by matching workload, budget and policy seed; descriptive n=2, no policy-level CI):",
            "",
            "| Workload | Policy | Budget | Charged-second deltas by seed | Experiment-count deltas by seed |",
            "|---|---|---:|---|---|",
        ]
    )
    for item in report["paired_budget_deltas_vs_fixed_order"]:
        seconds = ", ".join(
            f"{row['charged_execution_seconds_delta_including_holdout']:+.3f}"
            for row in item["seed_deltas"]
        )
        trials = ", ".join(
            f"{row['benchmark_experiment_count_delta']:+d}"
            for row in item["seed_deltas"]
        )
        markdown.append(
            f"| {item['workload_id']} | {item['policy']} | {item['budget']} | {seconds} | {trials} |"
        )
    markdown.extend(
        [
            "",
            "Candidate-level paired comparison effects and 95% intervals, complete frontiers, feasibility classifications, quality metrics, and persisted IDs are in the companion JSON. Unmeasured arms remain indeterminate; one-pass budgeted subsets do not claim evidence about them. No baseline-relative policy benefit should be inferred from the two-seed study alone.",
            "",
        ]
    )
    args.output.with_suffix(".md").write_text("\n".join(markdown), encoding="utf-8")


if __name__ == "__main__":
    _main()
