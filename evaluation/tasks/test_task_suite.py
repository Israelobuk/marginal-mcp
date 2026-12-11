"""Offline fixture checks; this module never starts an agent or benchmark."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import math
import unittest
import uuid
from pathlib import Path

ROOT = Path(__file__).parent
EXPECTED_CATEGORIES = {
    "algorithms",
    "ml_inference",
    "databases",
    "numerical",
    "concurrency",
    "data_processing",
}


def canonical(value: object) -> bytes:
    return json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False
    ).encode()


def sha256(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def load_module(path: Path, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise AssertionError(f"cannot load {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TaskSuiteTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.manifest = json.loads(
            (ROOT / "evaluation-manifest.json").read_text(encoding="utf-8")
        )

    def test_contract_manifest_shape_categories_and_stable_fingerprints(self) -> None:
        manifest = self.manifest
        self.assertEqual(manifest["contract_version"], "1.0")
        self.assertEqual(manifest["name"], "M10.4 reproducible task suite")
        tasks = manifest["tasks"]
        self.assertEqual(
            {task["computational_category"] for task in tasks}, EXPECTED_CATEGORIES
        )
        self.assertEqual(len(tasks), 6)
        normalized = json.loads(json.dumps(manifest))
        normalized.pop("manifest_fingerprint")
        for task in normalized["tasks"]:
            task["provenance"]["manifest_fingerprint"] = "0" * 64
        self.assertEqual(
            sha256(canonical(normalized)), manifest["manifest_fingerprint"]
        )

        seen_ids: set[str] = set()
        for task in tasks:
            self.assertEqual(
                task["provenance"]["manifest_fingerprint"],
                manifest["manifest_fingerprint"],
            )
            self.assertNotIn(task["task_id"], seen_ids)
            seen_ids.add(task["task_id"])
            self.assertEqual(
                task["task_id"],
                str(
                    uuid.uuid5(
                        uuid.NAMESPACE_URL,
                        "m10.4:" + task["metadata"]["domain_category"],
                    )
                ),
            )
            core = {key: value for key, value in task.items() if key != "provenance"}
            self.assertEqual(
                task["provenance"]["task_fingerprint"], sha256(canonical(core))
            )
            domain = task["metadata"]["domain_category"]
            dataset_hashes = {
                "optimization_dataset_ref": sha256(
                    (
                        ROOT / domain / task["optimization_dataset_ref"]["path"]
                    ).read_bytes()
                ),
                "independent_holdout_ref": sha256(
                    (
                        ROOT / domain / task["independent_holdout_ref"]["path"]
                    ).read_bytes()
                ),
                "final_evaluation_ref": sha256(
                    (ROOT / domain / task["final_evaluation_ref"]["path"]).read_bytes()
                ),
            }
            self.assertEqual(
                task["provenance"]["dataset_fingerprint"],
                sha256(canonical(dataset_hashes)),
            )

            spec = json.loads(
                (ROOT / domain / "task-manifest.json").read_text(encoding="utf-8")
            )
            self.assertEqual(spec["task_id"], task["task_id"])
            self.assertEqual(spec["task_type"], "performance_optimization")
            self.assertEqual(
                spec["environment_fingerprint"], task["environment_fingerprint"]
            )
            self.assertEqual(len(spec["environment_fingerprint"]), 64)
            self.assertTrue(spec["environment"])
            self.assertEqual(
                spec["initial_implementation"],
                {"path": "baseline.py", "entrypoint": "solve"},
            )
            self.assertTrue(spec["permitted_modifications"])
            self.assertIn("latency_ms", spec["metrics"])
            self.assertIn("final_evaluation", spec["datasets"])
            self.assertEqual(
                len(set(spec["datasets"].values())),
                3,
                "optimization, holdout, and final evaluation references must be distinct",
            )
            self.assertTrue(spec["budgets"])
            for relpath, digest in spec["file_sha256"].items():
                self.assertEqual(sha256((ROOT / domain / relpath).read_bytes()), digest)

    def test_task_inputs_and_baselines_match_independent_oracle(self) -> None:
        for task in self.manifest["tasks"]:
            domain = task["metadata"]["domain_category"]
            task_dir = ROOT / domain
            baseline = load_module(task_dir / "baseline.py", f"{domain}_baseline")
            oracle = load_module(task_dir / "oracle.py", f"{domain}_oracle")
            spec = json.loads(
                (task_dir / "task-manifest.json").read_text(encoding="utf-8")
            )
            for split, relative in spec["datasets"].items():
                cases = json.loads((task_dir / relative).read_text(encoding="utf-8"))
                self.assertTrue(cases)
                self.assertEqual(len({case["id"] for case in cases}), len(cases))
                if split == "independent_holdout":
                    self.assertTrue(relative.startswith("holdout/"))
                if split == "final_evaluation":
                    self.assertTrue(relative.startswith("final_evaluation/"))
                for case in cases:
                    expected = oracle.score(case["input"])
                    self.assertEqual(case["expected"], expected)
                    actual = baseline.solve(case["input"])
                    if domain == "numerical_computation":
                        self.assertTrue(
                            math.isclose(actual, expected, rel_tol=0.0, abs_tol=1e-9)
                        )
                    else:
                        self.assertEqual(actual, expected)


if __name__ == "__main__":
    unittest.main()
