import hashlib
import json
from pathlib import Path

import pytest

from marginal.config import load_config
from marginal.core.approval import ApprovalRegistry
from marginal.core.fingerprints import (
    compatibility_descriptor,
    compatibility_fingerprint,
)
from marginal.errors import DomainError, ErrorCode


def _pin(path: str, content: bytes) -> dict[str, str]:
    return {"path": path, "sha256": hashlib.sha256(content).hexdigest()}


def _fixture(tmp_path: Path) -> tuple[Path, Path]:
    root = tmp_path / "workspace"
    root.mkdir()
    files = {
        "candidate.py": b"def run(x): return x\n",
        "helper.py": b"x = 1\n",
        "data.json": b"[1,2]\n",
        "data2.json": b"[3,4]\n",
        "dep.lock": b"dep==1\n",
    }
    for name, content in files.items():
        (root / name).write_bytes(content)
    manifest = root / "manifest.json"
    metadata = {
        "workload_id": "w1",
        "candidates": {
            "c1": [
                _pin("candidate.py", files["candidate.py"]),
                _pin("helper.py", files["helper.py"]),
            ]
        },
        "data": [
            _pin("data.json", files["data.json"]),
            _pin("data2.json", files["data2.json"]),
        ],
        "dependencies": [_pin("dep.lock", files["dep.lock"])],
        "configurations": {"c1": {"mode": ["fast", "safe"], "nested": [{"x": 1}]}},
    }
    manifest.write_text(json.dumps(metadata), encoding="utf-8")
    digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
    config = tmp_path / "host.toml"
    config.write_text(
        f'workspace_roots=["{root.as_posix()}"]\n'
        f'database_path="{(tmp_path / "db.duckdb").as_posix()}"\n'
        '[[approved_manifests]]\nid="w1"\n'
        f'path="{manifest.as_posix()}"\nsha256="{digest}"\n',
        encoding="utf-8",
    )
    return config, root


def test_registry_returns_immutable_verified_snapshot(tmp_path: Path) -> None:
    config_path, root = _fixture(tmp_path)
    snapshot = ApprovalRegistry(load_config(config_path)).approve_candidate(
        "w1", "c1", {"mode": "fast", "nested": {"x": 1}}
    )
    assert snapshot.artifacts["candidate.py"] == b"def run(x): return x\n"
    assert snapshot.artifacts["helper.py"] == b"x = 1\n"
    assert snapshot.data_artifacts == {
        "data.json": b"[1,2]\n",
        "data2.json": b"[3,4]\n",
    }
    assert snapshot.dependencies == b"dep==1\n"
    assert snapshot.manifest_bytes == (root / "manifest.json").read_bytes()
    with pytest.raises(TypeError):
        snapshot.configuration["new"] = 1
    (root / "candidate.py").write_bytes(b"changed")
    assert snapshot.artifacts["candidate.py"] == b"def run(x): return x\n"


def test_registry_denies_unpinned_ids_and_typed_config_mismatch(tmp_path: Path) -> None:
    config_path, _ = _fixture(tmp_path)
    registry = ApprovalRegistry(load_config(config_path))
    for workload, candidate, config in [
        ("other", "c1", {"mode": "fast", "nested": {"x": 1}}),
        ("w1", "missing", {"mode": "fast", "nested": {"x": 1}}),
        ("w1", "c1", {"mode": "unsafe", "nested": {"x": 1}}),
        ("w1", "c1", {"mode": "fast", "nested": {"x": True}}),
        ("w1", "c1", {"mode": "fast"}),
    ]:
        with pytest.raises(DomainError) as error:
            registry.approve_candidate(workload, candidate, config)
        assert error.value.code is ErrorCode.NOT_APPROVED


def test_registry_denies_changed_manifest(tmp_path: Path) -> None:
    config_path, root = _fixture(tmp_path)
    manifest = root / "manifest.json"
    manifest.write_bytes(manifest.read_bytes().replace(b'"w1"', b'"x1"'))
    with pytest.raises(DomainError) as error:
        ApprovalRegistry(load_config(config_path)).approve_candidate(
            "w1", "c1", {"mode": "fast", "nested": {"x": 1}}
        )
    assert error.value.code is ErrorCode.ARTIFACT_CHANGED


@pytest.mark.parametrize(
    ("filename", "original", "changed"),
    [
        ("candidate.py", b"def run(x): return x\n", b"def run(x): return y\n"),
        ("data.json", b"[1,2]\n", b"[1,3]\n"),
        ("dep.lock", b"dep==1\n", b"dep==2\n"),
    ],
)
def test_registry_denies_same_size_artifact_changes(
    tmp_path: Path, filename: str, original: bytes, changed: bytes
) -> None:
    config_path, root = _fixture(tmp_path)
    assert len(original) == len(changed)
    (root / filename).write_bytes(changed)
    manifest = root / "manifest.json"
    metadata = json.loads(manifest.read_text(encoding="utf-8"))
    if filename == "candidate.py":
        metadata["candidates"]["c1"][0] = _pin(filename, original)
    elif filename == "data.json":
        metadata["data"][0] = _pin(filename, original)
    else:
        metadata["dependencies"][0] = _pin(filename, original)
    manifest.write_text(json.dumps(metadata), encoding="utf-8")
    text = config_path.read_text(encoding="utf-8")
    old_pin = text.split('sha256="')[1].split('"')[0]
    config_path.write_text(
        text.replace(old_pin, hashlib.sha256(manifest.read_bytes()).hexdigest()),
        encoding="utf-8",
    )
    with pytest.raises(DomainError) as error:
        ApprovalRegistry(load_config(config_path)).approve_candidate(
            "w1", "c1", {"mode": "fast", "nested": {"x": 1}}
        )
    assert error.value.code is ErrorCode.ARTIFACT_CHANGED


def test_registry_rejects_symlink_escape_and_parent_path(tmp_path: Path) -> None:
    config_path, root = _fixture(tmp_path)
    outside = tmp_path / "outside.py"
    outside.write_bytes(b"x=1\n")
    try:
        (root / "candidate.py").unlink()
        (root / "candidate.py").symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlink creation is unavailable")
    with pytest.raises(DomainError) as error:
        ApprovalRegistry(load_config(config_path)).approve_candidate(
            "w1", "c1", {"mode": "fast", "nested": {"x": 1}}
        )
    assert error.value.code is ErrorCode.NOT_APPROVED


def test_registry_rejects_parent_path_even_when_root_contains_target(
    tmp_path: Path,
) -> None:
    config_path, root = _fixture(tmp_path)
    outside = root.parent / "outside.py"
    outside.write_bytes(b"x=1\n")
    manifest = root / "manifest.json"
    metadata = json.loads(manifest.read_text(encoding="utf-8"))
    metadata["candidates"]["c1"][0] = _pin("../outside.py", b"x=1\n")
    manifest.write_text(json.dumps(metadata), encoding="utf-8")
    config_text = config_path.read_text(encoding="utf-8")
    old_digest = config_text.split('sha256="')[1].split('"')[0]
    new_digest = hashlib.sha256(manifest.read_bytes()).hexdigest()
    config_path.write_text(
        config_text.replace(old_digest, new_digest), encoding="utf-8"
    )
    with pytest.raises(DomainError) as error:
        ApprovalRegistry(load_config(config_path)).approve_candidate(
            "w1", "c1", {"mode": "fast", "nested": {"x": 1}}
        )
    assert error.value.code is ErrorCode.NOT_APPROVED


def test_compatibility_fingerprint_is_canonical_and_complete() -> None:
    fields = {
        "candidate_hash": "a",
        "configuration": {"b": 2, "a": 1},
        "manifest_hash": "m",
        "data_hash": "d",
        "split_hash": "s",
        "environment_hash": "e",
        "dependency_hash": "p",
        "seed": 4,
        "input_order": ["i1", "i2"],
        "measurement_scope": "worker",
        "adapter_version": "1",
        "protocol_version": "1",
        "evaluator_version": "1",
    }
    assert compatibility_fingerprint(**fields) == compatibility_fingerprint(
        **{**fields, "configuration": {"a": 1, "b": 2}}
    )
    descriptor = compatibility_descriptor(**fields)
    assert set(descriptor) == set(fields)
    for key, changed in [
        ("seed", 5),
        ("data_hash", "changed"),
        ("measurement_scope", "process"),
        ("protocol_version", "2"),
        ("evaluator_version", "2"),
    ]:
        assert compatibility_fingerprint(**fields) != compatibility_fingerprint(
            **{**fields, key: changed}
        )
