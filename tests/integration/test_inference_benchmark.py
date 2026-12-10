"""Integration coverage for the pinned synthetic inference workload."""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path

import pytest

from marginal.benchmark.engine import run_benchmark
from marginal.config import load_config
from marginal.core.approval import ApprovalRegistry


@pytest.mark.parametrize("candidate", ["float64_reference", "float32_vectorized"])
def test_pinned_inference_candidate_on_optimization_and_holdout(
    candidate: str, tmp_path: Path
) -> None:
    root = Path(__file__).resolve().parents[2]
    workload_dir = root / "benchmarks" / "inference"
    manifest_path = workload_dir / "manifest.json"
    config_path = tmp_path / "host.toml"
    config_path.write_text(
        "\n".join(
            (
                f'workspace_roots = ["{workload_dir.as_posix()}"]',
                f'database_path = "{(tmp_path / "history.duckdb").as_posix()}"',
                "",
                "[[approved_manifests]]",
                'id = "inference-v1"',
                f'path = "{manifest_path.as_posix()}"',
                f'sha256 = "{hashlib.sha256(manifest_path.read_bytes()).hexdigest()}"',
            )
        ),
        encoding="utf-8",
    )
    registry = ApprovalRegistry(load_config(config_path))
    snapshot = registry.approve_candidate("inference-v1", candidate, {})

    for split in ("optimization", "holdout"):
        result = run_benchmark(
            snapshot,
            split=split,
            repetitions=12,
            seed=42,
            deadline=time.monotonic() + 30,
        )
        assert result.status == "completed"
        assert result.correctness == "passed"
        measured = [sample for sample in result.samples if not sample.warmup]
        assert len(measured) == 12
        records = json.loads(
            (workload_dir / f"{split}.json").read_text(encoding="utf-8")
        )
        assert {len(record["input"]["features"]) for record in records} == {1, 4, 16}


def test_inference_data_regeneration_is_byte_reproducible(tmp_path: Path) -> None:
    import importlib.util

    generator_path = (
        Path(__file__).resolve().parents[2]
        / "benchmarks"
        / "inference"
        / "generate_data.py"
    )
    spec = importlib.util.spec_from_file_location("inference_generator", generator_path)
    assert spec is not None and spec.loader is not None
    generator = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(generator)

    generator.write_splits(tmp_path)
    root = Path(__file__).resolve().parents[2] / "benchmarks" / "inference"
    for name in ("optimization.json", "holdout.json"):
        assert (tmp_path / name).read_bytes() == (root / name).read_bytes()


def test_float32_probabilities_track_reference_and_preserve_predictions() -> None:
    import importlib.util

    root = Path(__file__).resolve().parents[2] / "benchmarks" / "inference"

    def load(name: str) -> object:
        spec = importlib.util.spec_from_file_location(name, root / f"{name}.py")
        assert spec is not None and spec.loader is not None
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    reference = load("reference")
    float32 = load("float32_vectorized")
    rows = [
        row
        for record in json.loads((root / "holdout.json").read_text(encoding="utf-8"))
        for row in record["input"]["features"]
    ]
    ref_scores = reference.predict_scores(rows)  # type: ignore[attr-defined]
    f32_scores = float32.predict_scores(rows)  # type: ignore[attr-defined]
    assert (
        max(
            abs(left - right)
            for left, right in zip(ref_scores, f32_scores, strict=True)
        )
        < 1e-5
    )
    assert [int(score >= 0.5) for score in ref_scores] == [
        int(score >= 0.5) for score in f32_scores
    ]
