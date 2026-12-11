import json
from pathlib import Path

import pytest

from marginal.preparation import prepare_manifest, validate_manifest


def _prepared(tmp_path: Path) -> dict:
    (tmp_path / "candidate.py").write_text(
        "def execute(x): return x\n", encoding="utf-8"
    )
    (tmp_path / "data.json").write_text("[]\n", encoding="utf-8")
    (tmp_path / "deps.txt").write_text("demo==1\n", encoding="utf-8")
    draft = {
        "protocol_version": 1,
        "workload_id": "test-workload",
        "candidates": {"c1": ["candidate.py"]},
        "data": "data.json",
        "dependencies": ["deps.txt"],
    }
    spec = tmp_path / "draft.json"
    spec.write_text(json.dumps(draft), encoding="utf-8")
    return prepare_manifest(spec, tmp_path).to_dict()


def test_validate_manifest_verifies_all_pinned_contents(tmp_path: Path) -> None:
    report = validate_manifest(_prepared(tmp_path), tmp_path)
    assert report.valid
    assert not report.errors
    assert {item.path for item in report.verified_artifacts} == {
        "candidate.py",
        "data.json",
        "deps.txt",
    }


def test_validate_manifest_detects_tampered_artifact(tmp_path: Path) -> None:
    manifest = _prepared(tmp_path)
    (tmp_path / "candidate.py").write_text(
        "def execute(x): return x + 1\n", encoding="utf-8"
    )
    report = validate_manifest(manifest, tmp_path)
    assert not report.valid
    assert report.errors == ("candidate.py: SHA-256 mismatch",)


def test_validate_manifest_distinguishes_missing_dependencies(tmp_path: Path) -> None:
    manifest = _prepared(tmp_path)
    (tmp_path / "deps.txt").unlink()
    (tmp_path / "data.json").unlink()
    report = validate_manifest(manifest, tmp_path)
    assert not report.valid
    assert report.missing_dependencies == ("deps.txt",)
    assert report.missing_artifacts == ("data.json",)


@pytest.mark.parametrize(
    "bad_path", ["../outside.py", "/tmp/outside.py", "C:\\outside.py"]
)
def test_validate_manifest_rejects_unsafe_path(tmp_path: Path, bad_path: str) -> None:
    manifest = _prepared(tmp_path)
    manifest["candidates"]["c1"][0]["path"] = bad_path
    report = validate_manifest(manifest, tmp_path)
    assert not report.valid
    assert any("project-relative" in message for message in report.errors)


def test_validate_manifest_rejects_malformed_hash_and_version(tmp_path: Path) -> None:
    manifest = _prepared(tmp_path)
    manifest["candidates"]["c1"][0]["sha256"] = "not-a-hash"
    assert not validate_manifest(manifest, tmp_path).valid
    manifest = _prepared(tmp_path)
    manifest["protocol_version"] = 2
    report = validate_manifest(manifest, tmp_path)
    assert not report.valid
    assert "protocol_version" in report.errors[0]


def test_validate_manifest_rejects_symlink_escape_when_supported(
    tmp_path: Path,
) -> None:
    manifest = _prepared(tmp_path)
    outside = tmp_path.parent / f"{tmp_path.name}-outside.py"
    outside.write_text("untrusted = True\n", encoding="utf-8")
    target = tmp_path / "candidate.py"
    target.unlink()
    try:
        target.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is unavailable")
    report = validate_manifest(manifest, tmp_path)
    assert not report.valid
    assert any("escapes project_root" in message for message in report.errors)
