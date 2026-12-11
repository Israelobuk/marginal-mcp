import hashlib
import json
from pathlib import Path

import pytest

from marginal.preparation import PreparationError, prepare_manifest


def _draft(root: Path, *, dependency: str = "requirements.lock") -> Path:
    (root / "candidate.py").write_text("def execute(x): return x\n", encoding="utf-8")
    (root / "data.json").write_text("[]\n", encoding="utf-8")
    (root / dependency).write_text("demo==1\n", encoding="utf-8")
    draft = {
        "protocol_version": 1,
        "workload_id": "demo-v1",
        "candidates": {"candidate-a": ["candidate.py"]},
        "data": ["data.json"],
        "dependencies": [dependency],
        "entrypoints": {"candidate-a": "candidate:execute"},
        "splits": {"test": "data.json"},
        "metrics": ["function_latency_ms"],
    }
    spec = root / "manifest-draft.json"
    spec.write_text(json.dumps(draft), encoding="utf-8")
    return spec


def test_prepare_manifest_hashes_files_and_preserves_v1_fields(tmp_path: Path) -> None:
    spec = _draft(tmp_path)
    prepared = prepare_manifest(spec, tmp_path)
    manifest = prepared.to_dict()

    assert manifest["protocol_version"] == 1
    assert manifest["workload_id"] == "demo-v1"
    assert manifest["entrypoints"] == {"candidate-a": "candidate:execute"}
    assert manifest["candidates"]["candidate-a"] == [
        {
            "path": "candidate.py",
            "sha256": hashlib.sha256(
                (tmp_path / "candidate.py").read_bytes()
            ).hexdigest(),
        }
    ]
    assert (
        prepared.manifest_sha256 == hashlib.sha256(prepared.to_json_bytes()).hexdigest()
    )
    assert prepared.to_json_bytes().endswith(b"\n")
    summary = prepared.approval_summary().lower()
    assert "does not execute" in summary
    assert "explicitly pin" in summary
    assert "execution adapter: python" in summary
    assert "maximum runtime per experiment" in summary


def test_preparation_checks_any_supplied_hash(tmp_path: Path) -> None:
    spec = _draft(tmp_path)
    draft = json.loads(spec.read_text(encoding="utf-8"))
    draft["candidates"]["candidate-a"] = [{"path": "candidate.py", "sha256": "0" * 64}]
    spec.write_text(json.dumps(draft), encoding="utf-8")
    with pytest.raises(PreparationError, match="does not match"):
        prepare_manifest(spec, tmp_path)


@pytest.mark.parametrize(
    "limits",
    [
        {"max_runtime_seconds": 0},
        {"max_runtime_seconds": float("inf")},
        {"memory_bytes": 1024},
    ],
)
def test_preparation_rejects_unsupported_resource_limits(
    tmp_path: Path, limits: dict[str, object]
) -> None:
    spec = _draft(tmp_path)
    draft = json.loads(spec.read_text(encoding="utf-8"))
    draft["resource_limits"] = limits
    spec.write_text(json.dumps(draft), encoding="utf-8")

    with pytest.raises(PreparationError, match="resource_limits"):
        prepare_manifest(spec, tmp_path)


@pytest.mark.parametrize(
    "unsafe",
    [
        "../candidate.py",
        "sub/../../candidate.py",
        "/tmp/candidate.py",
        "C:\\temp\\candidate.py",
    ],
)
def test_preparation_rejects_absolute_and_traversal_paths(
    tmp_path: Path, unsafe: str
) -> None:
    spec = _draft(tmp_path)
    draft = json.loads(spec.read_text(encoding="utf-8"))
    draft["candidates"]["candidate-a"] = [unsafe]
    spec.write_text(json.dumps(draft), encoding="utf-8")
    with pytest.raises(PreparationError, match="project-relative"):
        prepare_manifest(spec, tmp_path)


def test_preparation_reports_missing_artifacts_and_dependencies(tmp_path: Path) -> None:
    spec = _draft(tmp_path, dependency="missing.lock")
    (tmp_path / "candidate.py").unlink()
    (tmp_path / "missing.lock").unlink()
    with pytest.raises(PreparationError) as caught:
        prepare_manifest(spec, tmp_path)
    assert caught.value.missing_artifacts == ("candidate.py",)
    assert caught.value.missing_dependencies == ("missing.lock",)


def test_preparation_rejects_symlink_escape_when_supported(tmp_path: Path) -> None:
    spec = _draft(tmp_path)
    outside = tmp_path.parent / f"{tmp_path.name}-outside.py"
    outside.write_text("untrusted = True\n", encoding="utf-8")
    target = tmp_path / "candidate.py"
    target.unlink()
    try:
        target.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is unavailable")
    with pytest.raises(PreparationError, match="escapes project_root"):
        prepare_manifest(spec, tmp_path)
