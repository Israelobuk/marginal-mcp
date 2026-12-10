from __future__ import annotations

import importlib.util
from pathlib import Path


def _load_fraud_module(name: str) -> object:
    path = (
        Path(__file__).resolve().parents[2]
        / "benchmarks"
        / "fintech"
        / "fraud_detection"
        / f"{name}.py"
    )
    spec = importlib.util.spec_from_file_location(f"fraud_{name}", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_features = _load_fraud_module("features")
_generator = _load_fraud_module("generate_data")
_splitter = _load_fraud_module("split_data")


def test_generation_is_seeded_and_splits_are_strictly_chronological() -> None:
    first = _generator.generate(seed=10, count=1_000)  # type: ignore[attr-defined]
    second = _generator.generate(seed=10, count=1_000)  # type: ignore[attr-defined]
    assert first == second
    partitions = _splitter.split(first)  # type: ignore[attr-defined]
    assert [len(partitions[name]) for name in ("train", "optimization", "test")] == [
        600,
        200,
        200,
    ]
    assert (
        partitions["train"][-1]["timestamp"]
        < partitions["optimization"][0]["timestamp"]
        < partitions["optimization"][-1]["timestamp"]
        < partitions["test"][0]["timestamp"]
    )
    assert len({row["transaction_id"] for row in first}) == len(first)


def test_features_use_only_scoring_fields_and_prior_history() -> None:
    row = _generator.generate(seed=12, count=100)[0]  # type: ignore[attr-defined]
    features = _features.extract(row)  # type: ignore[attr-defined]
    assert tuple(features) == _features.FULL_FEATURES  # type: ignore[attr-defined]
    changed_label = {**row, "label": 1 - row["label"]}
    assert _features.extract(changed_label) == features  # type: ignore[attr-defined]
    assert "label" not in features
    assert "customer_id" not in features
    assert "merchant_id" not in features
    assert row["prior_customer_count"] == 0
    assert row["prior_merchant_count"] == 0
