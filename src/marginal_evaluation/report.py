"""Render a reproducible Markdown report from validated evaluation evidence."""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

from marginal_evaluation.provenance import canonical_fingerprint
from marginal_evaluation.v1 import ConditionArm, EvaluationReport, MetricValue

_MAX_REPORT_BYTES = 20_000_000


def _contains_link(path: Path) -> bool:
    absolute = Path(os.path.abspath(path))
    current = Path(absolute.anchor)
    for part in absolute.parts[1:]:
        current = current / part
        is_junction = getattr(current, "is_junction", None)
        if current.is_symlink() or bool(is_junction and is_junction()):
            return True
    return False


def _verify_fingerprint(report: EvaluationReport) -> None:
    payload = report.model_dump(mode="json")
    fingerprint = payload.pop("report_fingerprint")
    if canonical_fingerprint(payload) != fingerprint:
        raise ValueError("evaluation report fingerprint does not match its contents")


def load_report(path: str | Path) -> EvaluationReport:
    """Load and validate a bounded JSON report before rendering it."""
    source = Path(path)
    if _contains_link(source) or not source.is_file():
        raise ValueError("report input must be a regular, non-symlink file")
    with source.open("rb") as stream:
        payload = stream.read(_MAX_REPORT_BYTES + 1)
    if len(payload) > _MAX_REPORT_BYTES:
        raise ValueError("report input exceeds the 20 MB limit")
    report = EvaluationReport.model_validate_json(payload)
    _verify_fingerprint(report)
    return report


def _metric(value: MetricValue) -> str:
    if value.value is None:
        return f"Unavailable: {_escape(value.unavailable_reason or 'unspecified')}"
    return f"{value.value:.6g}"


def _escape(value: str) -> str:
    return value.replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def _usage_total(
    total: str,
    known_count: int,
    missing_count: int,
    trial_count: int,
) -> str:
    if trial_count == 0:
        return "not applicable"
    if known_count == 0:
        label = "trial" if missing_count == 1 else "trials"
        return f"Unavailable ({missing_count} {label})"
    subtotal = f"Known subtotal {total}"
    return subtotal + (f"; {missing_count} unavailable" if missing_count else "")


def render_markdown(report: EvaluationReport) -> str:
    """Render all retained arm outcomes and task-paired comparisons.

    The function does not infer missing values, merge timing samples across
    tasks, or label observations as real-agent results. It emits exactly the
    validated data in the report contract and explicit unavailable counts.
    """
    _verify_fingerprint(report)
    trials_by_arm = {
        arm: [
            trial
            for result in report.results
            if result.arm == arm
            for trial in result.trials
        ]
        for arm in ConditionArm
    }
    results_by_arm = {
        arm: [result for result in report.results if result.arm == arm]
        for arm in ConditionArm
    }
    status = "NOT RUN" if not report.results else "RECORDED DATA; REVIEW REQUIRED"
    lines = [
        "# M10 evaluation report",
        "",
        f"**Evidence status: {status}.** This renderer does not verify client authenticity,",
        "trace retention, holdout isolation, or pilot authorization. Automated fixtures",
        "must not be presented as real agent trials.",
        "",
        f"- Report ID: `{report.report_id}`",
        f"- Manifest fingerprint: `{report.manifest_fingerprint}`",
        f"- Report fingerprint: `{report.report_fingerprint}`",
        f"- Generated at: `{report.generated_at.isoformat()}`",
        f"- Task manifests: {len(report.task_fingerprints)}",
        f"- Evaluation results: {len(report.results)}",
        f"- Paired task comparisons: {len(report.comparisons)}",
        "",
        "## Conditions",
        "",
        "| Arm | Label | Agent kind | Model or implementation fingerprint |",
        "|---|---|---|---|",
    ]
    for condition in report.conditions:
        identity = (
            condition.agent.model_name
            if condition.agent.agent_kind == "model_agent"
            else condition.agent.implementation_fingerprint
        ) or "Unavailable"
        lines.append(
            f"| {condition.arm.value} | {_escape(condition.label)} | "
            f"{condition.agent.agent_kind} | `{_escape(identity)}` |"
        )
    lines.extend(
        [
            "",
            "## Trial outcomes and overhead",
            "",
            "| Arm | Trials | Completed | Failed | Timed out | Cancelled | Scored passes | Wall time (s) | Input tokens | Output tokens | Cost (USD) |",
            "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
        ]
    )
    for arm in ConditionArm:
        trials = trials_by_arm[arm]
        scores = [score for result in results_by_arm[arm] for score in result.scores]
        statuses = {
            name: sum(t.status.value == name for t in trials)
            for name in ("completed", "failed", "timed_out", "cancelled")
        }
        input_known = sum(t.input_tokens or 0 for t in trials)
        output_known = sum(t.output_tokens or 0 for t in trials)
        cost_known = sum(t.cost_usd or 0.0 for t in trials)
        input_count = sum(t.input_tokens is not None for t in trials)
        output_count = sum(t.output_tokens is not None for t in trials)
        cost_count = sum(t.cost_usd is not None for t in trials)
        input_missing = sum(t.input_tokens is None for t in trials)
        output_missing = sum(t.output_tokens is None for t in trials)
        cost_missing = sum(t.cost_usd is None for t in trials)
        input_text = _usage_total(
            str(input_known), input_count, input_missing, len(trials)
        )
        output_text = _usage_total(
            str(output_known), output_count, output_missing, len(trials)
        )
        cost_text = _usage_total(
            f"{cost_known:.6g}", cost_count, cost_missing, len(trials)
        )
        lines.append(
            "| {arm} | {total} | {completed} | {failed} | {timed_out} | {cancelled} | "
            "{passes}/{scored} | {wall} | {input_tokens} | {output_tokens} | {cost} |".format(
                arm=arm.value,
                total=len(trials),
                completed=statuses["completed"],
                failed=statuses["failed"],
                timed_out=statuses["timed_out"],
                cancelled=statuses["cancelled"],
                passes=sum(score.passed for score in scores),
                scored=len(scores),
                wall=(
                    f"{sum(trial.duration_seconds for trial in trials):.6g}"
                    if trials
                    else "not applicable"
                ),
                input_tokens=input_text,
                output_tokens=output_text,
                cost=cost_text,
            )
        )
    lines.extend(
        [
            "",
            "Overhead totals are descriptive sums of recorded trials. Missing token or",
            "billing telemetry is counted as unavailable, never substituted with zero.",
            "",
        ]
    )

    if not report.comparisons:
        lines.extend(
            ["## Paired comparisons", "", "No paired comparisons are recorded.", ""]
        )
    else:
        lines.extend(
            [
                "## Paired comparisons",
                "",
                "Each row uses the independent, task-level summary already stored in the",
                "validated report. Repeated timings within a task are not treated here as",
                "independent tasks. Comparisons are not pooled across tasks by this renderer.",
                "",
                "| Task | n | Metric | Unit | A mean | A median | A SD | B mean | B median | B SD | B−A | Relative B vs A | Effect size |",
                "|---|---:|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        task_titles = {
            item.task_id: str(item.task_id) for item in report.task_fingerprints
        }
        for comparison in sorted(
            report.comparisons, key=lambda item: (str(item.task_id), item.seed)
        ):
            for metric in comparison.metrics:
                lines.append(
                    f"| {_escape(task_titles[comparison.task_id])} | {comparison.n} | {_escape(metric.metric)} | {_escape(metric.unit)} | {_metric(metric.condition_a.mean)} | {_metric(metric.condition_a.median)} | {_metric(metric.condition_a.standard_deviation)} | "
                    f"{_metric(metric.condition_b.mean)} | {_metric(metric.condition_b.median)} | {_metric(metric.condition_b.standard_deviation)} | {_metric(metric.absolute_effect_b_minus_a)} | {_metric(metric.relative_effect_b_vs_a)} | {_metric(metric.effect_size)} |"
                )
        if not any(comparison.metrics for comparison in report.comparisons):
            lines.append("| No numeric metrics are recorded. | | | | | | | | | | | | |")
        lines.append("")
        binary = [
            (comparison, item)
            for comparison in report.comparisons
            for item in comparison.paired_binary_comparisons
        ]
        if binary:
            lines.extend(
                [
                    "### Paired binary outcomes",
                    "",
                    "| Task | Outcome | n | B wins | Ties | B losses |",
                    "|---|---|---:|---:|---:|---:|",
                ]
            )
            for comparison, item in binary:
                lines.append(
                    f"| {task_titles[comparison.task_id]} | {_escape(item.metric)} | "
                    f"{item.n} | {item.wins_b_over_a} | {item.ties} | {item.losses_b_to_a} |"
                )
            lines.append("")

    if not report.results:
        lines.extend(
            [
                "## Interpretation",
                "",
                "No experimental findings can be reported. Hypotheses remain untested.",
                "",
            ]
        )
    elif not report.comparisons:
        lines.extend(
            [
                "## Interpretation",
                "",
                "Recorded outcomes are present, but no paired comparisons are available.",
                "No comparative finding is reported.",
                "",
            ]
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "report_json", type=Path, help="validated EvaluationReport JSON"
    )
    arguments = parser.parse_args(argv)
    try:
        report = load_report(arguments.report_json)
        sys.stdout.write(render_markdown(report))
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        parser.error(str(exc))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
