"""Run the fixed inference candidates and print real local measurements."""

from __future__ import annotations

import argparse
import importlib.util
import json
import statistics
import threading
import time
from pathlib import Path
from types import ModuleType
from typing import Any

import psutil  # type: ignore[import-untyped]

ROOT = Path(__file__).resolve().parent


def _load_module(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"cannot load candidate {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _measure(
    candidate: ModuleType, records: list[dict[str, Any]], repetitions: int
) -> dict[str, Any]:
    state = candidate.setup({})
    latencies_ns: list[int] = []
    predictions: list[int] = []
    labels: list[int] = []
    total_rows = 0
    process = psutil.Process()
    base_rss = process.memory_info().rss
    peak_rss = base_rss
    stop = threading.Event()

    def sample_rss() -> None:
        nonlocal peak_rss
        while not stop.is_set():
            try:
                peak_rss = max(peak_rss, process.memory_info().rss)
            except psutil.Error:
                return
            stop.wait(0.001)

    sampler = threading.Thread(target=sample_rss, daemon=True)
    sampler.start()
    try:
        for record in records:
            value = record["input"]
            expected_rows = len(value["features"])
            for _ in range(repetitions):
                started = time.perf_counter_ns()
                output = candidate.execute(state, value)
                latencies_ns.append(time.perf_counter_ns() - started)
                if len(output["predictions"]) != expected_rows:
                    raise RuntimeError("candidate returned a different batch size")
            output = candidate.execute(state, value)
            predictions.extend(output["predictions"])
            labels.extend(value["labels"])
            total_rows += expected_rows
    finally:
        stop.set()
        sampler.join()
        candidate.teardown(state)

    elapsed_seconds = sum(latencies_ns) / 1e9
    ordered = sorted(latencies_ns)
    p95 = ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))]
    return {
        "calls": len(latencies_ns),
        "rows": total_rows,
        "batch_sizes": sorted({len(record["input"]["features"]) for record in records}),
        "accuracy": sum(
            prediction == label
            for prediction, label in zip(predictions, labels, strict=True)
        )
        / len(labels),
        "median_batch_latency_ms": statistics.median(latencies_ns) / 1e6,
        "p95_batch_latency_ms": p95 / 1e6,
        "throughput_rows_per_second": total_rows * repetitions / elapsed_seconds,
        "rss_before_bytes": base_rss,
        "sampled_peak_rss_bytes": peak_rss,
        "sampled_rss_increase_bytes": max(0, peak_rss - base_rss),
    }


def run(repetitions: int = 100) -> dict[str, Any]:
    data = json.loads((ROOT / "optimization.json").read_text(encoding="utf-8"))
    records = data
    reference = _load_module("inference_reference", ROOT / "reference.py")
    float32 = _load_module("inference_float32", ROOT / "float32_vectorized.py")
    reference_result = _measure(reference, records, repetitions)
    float32_result = _measure(float32, records, repetitions)
    all_rows = [row for record in records for row in record["input"]["features"]]
    reference_scores = reference.predict_scores(all_rows)
    float32_scores = float32.predict_scores(all_rows)
    deviations = [
        abs(left - right)
        for left, right in zip(reference_scores, float32_scores, strict=True)
    ]
    return {
        "environment": {
            "python": __import__("platform").python_version(),
            "numpy": __import__("numpy").__version__,
            "platform": __import__("platform").platform(),
            "repetitions_per_batch": repetitions,
        },
        "split": "optimization",
        "reference_float64": reference_result,
        "candidate_float32_vectorized": float32_result,
        "probability_absolute_deviation": {
            "max": max(deviations),
            "mean": statistics.fmean(deviations),
            "classification_disagreements": sum(
                int(left >= 0.5) != int(right >= 0.5)
                for left, right in zip(reference_scores, float32_scores, strict=True)
            ),
            "compared_rows": len(deviations),
        },
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--repetitions", type=int, default=100)
    args = parser.parse_args()
    if args.repetitions < 1:
        parser.error("--repetitions must be positive")
    print(json.dumps(run(args.repetitions), indent=2, sort_keys=True))
