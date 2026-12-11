from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

import pytest

from marginal_evaluation.provenance import canonical_fingerprint
from marginal_evaluation.report import load_report, render_markdown
from marginal_evaluation.v1 import (
    AgentConfiguration,
    ConditionArm,
    EvaluationBudget,
    EvaluationReport,
    EvaluationResult,
    ExperimentalCondition,
    IndependentScore,
    TaskFingerprint,
    Trial,
    TrialStatus,
)

HASH = "a" * 64


def _empty_report() -> EvaluationReport:
    budget = EvaluationBudget(
        max_trials=3,
        max_runtime_seconds=30.0,
        max_tokens_per_trial=100,
        max_total_tokens=300,
        max_cost_usd=1.0,
    )
    conditions = tuple(
        ExperimentalCondition(
            condition_id=f"condition-{arm.value}",
            arm=arm,
            label=f"Condition {arm.value}",
            matched_pair_key="matched-v1",
            budget=budget,
            agent=AgentConfiguration(
                configuration_id=f"agent-{arm.value}",
                display_name=f"Agent {arm.value}",
                agent_kind="deterministic_baseline"
                if arm == ConditionArm.C
                else "model_agent",
                model_name=None if arm == ConditionArm.C else "test-model",
                system_prompt_fingerprint=None if arm == ConditionArm.C else HASH,
                implementation_fingerprint=HASH if arm == ConditionArm.C else None,
            ),
        )
        for arm in ConditionArm
    )
    report = EvaluationReport(
        report_id=uuid4(),
        manifest_fingerprint=HASH,
        task_fingerprints=(),
        conditions=conditions,
        results=(),
        comparisons=(),
        generated_at=datetime(2026, 1, 1, tzinfo=UTC),
        report_fingerprint=HASH,
    )
    payload = report.model_dump(mode="json")
    payload.pop("report_fingerprint")
    return report.model_copy(
        update={"report_fingerprint": canonical_fingerprint(payload)}
    )


def _sign_report(report: EvaluationReport) -> EvaluationReport:
    payload = report.model_dump(mode="json")
    payload.pop("report_fingerprint")
    return EvaluationReport.model_validate(
        {**payload, "report_fingerprint": canonical_fingerprint(payload)}
    )


def test_unrun_report_does_not_invent_observations() -> None:
    rendered = render_markdown(_empty_report())

    assert "Evidence status: NOT RUN" in rendered
    assert "No paired comparisons are recorded." in rendered
    assert "No experimental findings can be reported." in rendered
    assert "0/0" in rendered
    assert "No performance advantage" not in rendered


def test_report_fingerprint_must_match_validated_contents(tmp_path) -> None:
    report = _empty_report()
    payload = report.model_dump(mode="json")
    payload["manifest_fingerprint"] = "b" * 64
    path = tmp_path / "report.json"
    path.write_text(json.dumps(payload), encoding="utf-8")

    with pytest.raises(ValueError, match="fingerprint does not match"):
        load_report(path)


def test_report_loader_rejects_symlink_and_oversize(tmp_path, monkeypatch) -> None:
    link = tmp_path / "report.json"
    monkeypatch.setattr(Path, "is_symlink", lambda path: path == link)
    with pytest.raises(ValueError, match="non-symlink"):
        load_report(link)

    large = tmp_path / "large.json"
    monkeypatch.setattr(Path, "is_symlink", lambda path: False)
    large.write_bytes(b" " * 20_000_001)
    with pytest.raises(ValueError, match="20 MB"):
        load_report(large)


def test_report_round_trip_is_deterministic(tmp_path) -> None:
    report = _empty_report()
    path = tmp_path / "report.json"
    path.write_text(report.model_dump_json(), encoding="utf-8")

    loaded = load_report(path)
    assert render_markdown(loaded) == render_markdown(report)


def test_recorded_failure_and_missing_cost_are_not_rendered_as_zero() -> None:
    report = _empty_report()
    arm_a = next(c for c in report.conditions if c.arm == ConditionArm.A)
    task_id = uuid4()
    trial_id = uuid4()
    trial = Trial(
        trial_id=trial_id,
        task_id=task_id,
        task_fingerprint=HASH,
        manifest_fingerprint=HASH,
        condition_id=arm_a.condition_id,
        arm=ConditionArm.A,
        seed=17,
        status=TrialStatus.FAILED,
        started_at=datetime(2026, 1, 1, tzinfo=UTC),
        duration_seconds=1.25,
        input_tokens=3,
        input_tokens_unavailable_reason=None,
        output_tokens=4,
        output_tokens_unavailable_reason=None,
        cost_usd=None,
        cost_unavailable_reason="provider billing telemetry unavailable",
        provenance_fingerprint=HASH,
    )
    score = IndependentScore(
        score_id=uuid4(),
        trial_id=trial_id,
        evaluator_id="trusted-test-evaluator",
        rubric_version="1",
        score=0.0,
        passed=False,
        blinded=True,
        rationale="test record only",
        scored_at=datetime(2026, 1, 1, tzinfo=UTC),
    )
    result = EvaluationResult(
        result_id=uuid4(),
        task_id=task_id,
        task_fingerprint=HASH,
        manifest_fingerprint=HASH,
        condition_id=arm_a.condition_id,
        arm=ConditionArm.A,
        trials=(trial,),
        scores=(score,),
    )
    payload = report.model_dump(mode="json")
    payload["task_fingerprints"] = [
        TaskFingerprint(
            task_id=task_id, task_fingerprint=HASH, budget=arm_a.budget
        ).model_dump(mode="json")
    ]
    payload["results"] = [result.model_dump(mode="json")]
    report = _sign_report(EvaluationReport.model_validate(payload))

    rendered = render_markdown(report)
    assert "A | 1 | 0 | 1 | 0 | 0 | 0/1 | 1.25" in rendered
    assert "Known subtotal 3" in rendered
    assert "Known subtotal 4" in rendered
    assert "Unavailable (1 trial)" in rendered
    assert "Cost (USD) |\n|---" in rendered
