"""Test candidate discovery and actionable MCP runner error reporting."""

from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Self

import duckdb

from marginal.study import m13_cpp_sorting, m13_rust_session_audit, m13_rust_sorting
from marginal.study.m13_sorting import _candidate_map, _exception_details


def test_candidate_discovery_uses_implementation_ref() -> None:
    candidates = [
        {"implementation_ref": "python-sort", "languages": ["python"]},
        {"implementation_ref": "c-qsort", "languages": ["c"]},
    ]

    assert _candidate_map(candidates) == {
        "python-sort": "python",
        "c-qsort": "c",
    }


def test_exception_details_preserve_type_message_and_traceback() -> None:
    try:
        raise ValueError("compiler fingerprint mismatch")
    except ValueError as error:
        details = _exception_details("benchmark", error)

    assert details["operation"] == "benchmark"
    assert details["exception_type"] == "ValueError"
    assert details["message"] == "compiler fingerprint mismatch"
    assert "ValueError: compiler fingerprint mismatch" in details["traceback"]


def test_rust_runner_covers_candidates_and_distinguishes_sort_configurations() -> None:
    assert set(m13_rust_sorting.CANDIDATES) == {
        "python-sort",
        "numpy-sort",
        "c-qsort",
        "rust-sort-stable",
        "rust-sort-unstable",
        "incorrect-reverse",
    }
    assert m13_rust_sorting.CANDIDATE_CONFIGURATIONS["rust-sort-stable"] == {
        "stable": True
    }
    assert m13_rust_sorting.CANDIDATE_CONFIGURATIONS["rust-sort-unstable"] == {
        "stable": False
    }
    assert tuple(reversed(m13_rust_sorting.CANDIDATES)) != tuple(
        m13_rust_sorting.CANDIDATES
    )
    assert len(m13_rust_sorting.SEEDS) == 2


def test_cpp_runner_reconstructs_each_group_frontier_without_incorrect_control() -> (
    None
):
    metrics = [
        {"metric": item["metric"], "unit": item["unit"], "estimate": estimate}
        for item, estimate in zip(
            m13_cpp_sorting.OBJECTIVES, (1.0, 2.0, 3.0, 4.0), strict=True
        )
    ]
    dominated_metrics = [
        {"metric": item["metric"], "unit": item["unit"], "estimate": estimate}
        for item, estimate in zip(
            m13_cpp_sorting.OBJECTIVES, (2.0, 3.0, 4.0, 5.0), strict=True
        )
    ]
    records = {
        "python-sort": {
            "status": "completed",
            "correctness": "passed",
            "metrics": metrics,
        },
        "cpp-qsort": {
            "status": "completed",
            "correctness": "passed",
            "metrics": dominated_metrics,
        },
        "incorrect-reverse": {
            "status": "completed",
            "correctness": "failed",
            "metrics": metrics,
        },
    }

    frontier = m13_cpp_sorting._reproduce_frontier(records)

    assert frontier["frontier"] == ["python-sort"]
    assert frontier["excluded"] == {"incorrect-reverse": "correctness failed"}
    assert frontier["objective_vectors"]["cpp-qsort"]["function_latency_ms"] == 2.0


def test_cpp_optimizer_snapshot_records_evidence_seed_separately_from_trigger() -> None:
    snapshot = m13_cpp_sorting._attribute_optimizer_snapshot(
        {
            "evidence_experiment_ids": ["from-seed-one", "from-seed-one-b"],
            "selected_candidate_id": None,
        },
        trigger_seed=20261214,
        seed_by_experiment_id={
            "from-seed-one": 20261213,
            "from-seed-one-b": 20261213,
            "from-seed-two": 20261214,
        },
    )

    assert snapshot["trigger_seed"] == 20261214
    assert snapshot["evidence_seeds"] == [20261213]
    assert snapshot["evidence_experiment_ids"] == ["from-seed-one", "from-seed-one-b"]
    assert snapshot["recommendation"]["selected_candidate_id"] is None


def test_cpp_mcp_discovery_requires_exact_approved_candidate_pins() -> None:
    fingerprints = {
        name: f"{index:064x}"
        for index, name in enumerate(m13_cpp_sorting.CANDIDATES, start=1)
    }
    workload = {
        "workload_id": m13_cpp_sorting.WORKLOAD_ID,
        "manifest_hash": m13_cpp_sorting.MANIFEST_SHA256,
        "approval_status": "approved",
        "approved_candidate_count": len(m13_cpp_sorting.CANDIDATES),
        "repetitions": 30,
        "seed": m13_cpp_sorting.SEEDS[0],
        "splits": ["holdout", "optimization"],
        "metrics": [
            [item["metric"], item["unit"]] for item in m13_cpp_sorting.OBJECTIVES
        ],
        "objectives": None,
        "objectives_declared": False,
        "execution_adapters": sorted(m13_cpp_sorting.EXPECTED_ADAPTERS),
        "toolchains": [
            list(item) for item in sorted(m13_cpp_sorting.EXPECTED_TOOLCHAINS)
        ],
    }
    listing = {
        "items": [
            {
                "implementation_ref": name,
                "languages": [m13_cpp_sorting.CANDIDATES[name]],
                "approval_status": "approved",
                "supported_configurations": [
                    [key, values]
                    for key, values in m13_cpp_sorting.CANDIDATE_CONFIGURATION_CHOICES[
                        name
                    ].items()
                ],
                "artifact_fingerprint": fingerprints[name],
            }
            for name in m13_cpp_sorting.CANDIDATES
        ]
    }
    summary = {
        "candidate_artifact_fingerprints": fingerprints,
        "case_coverage": {
            "optimization": {"case_count": 30},
            "holdout": {"case_count": 30},
        },
    }

    discovery = m13_cpp_sorting._verify_discovery(
        workload,
        listing,
        manifest_sha256=m13_cpp_sorting.MANIFEST_SHA256,
        manifest_summary=summary,
    )

    assert discovery["approval_status"] == "approved"
    assert set(discovery["candidates"]) == set(m13_cpp_sorting.CANDIDATES)
    assert (
        discovery["candidates"]["cpp-qsort"]["artifact_fingerprint"]
        == fingerprints["cpp-qsort"]
    )
    assert m13_cpp_sorting._verify_objective_policy(workload) == {
        "declared": False,
        "objectives": None,
    }


def test_cpp_discovery_rejects_conflicting_or_malformed_explicit_objectives() -> None:
    conflicting = {
        "objectives_declared": True,
        "objectives": [
            {"metric": "function_latency_ms", "direction": "maximize", "unit": "ms"}
        ],
    }
    try:
        m13_cpp_sorting._verify_objective_policy(conflicting)
    except RuntimeError as error:
        assert "conflicts" in str(error)
    else:
        raise AssertionError("Conflicting workload objective policy was accepted")

    malformed = {
        "objectives_declared": True,
        "objectives": [
            {
                **m13_cpp_sorting.OBJECTIVES[0],
                "unexpected": "field",
            },
            *m13_cpp_sorting.OBJECTIVES[1:],
        ],
    }
    try:
        m13_cpp_sorting._verify_objective_policy(malformed)
    except RuntimeError as error:
        assert "malformed" in str(error)
    else:
        raise AssertionError("Malformed workload objective policy was accepted")

    for undeclared_shape in (
        {"objectives": None},
        {"objectives_declared": False, "objectives": []},
        {"objectives_declared": True, "objectives": []},
    ):
        try:
            m13_cpp_sorting._verify_objective_policy(undeclared_shape)
        except (RuntimeError, TypeError):
            pass
        else:
            raise AssertionError(
                f"Ambiguous or conflicting objective metadata was accepted: {undeclared_shape!r}"
            )


def test_cpp_session_policy_must_be_persisted_exactly_before_execution() -> None:
    session_id = "session-123"
    objectives = [dict(item) for item in m13_cpp_sorting.OBJECTIVES]
    payload = {
        "session": {
            "id": session_id,
            "workload_id": m13_cpp_sorting.WORKLOAD_ID,
            "objectives": objectives,
        }
    }
    assert m13_cpp_sorting._verify_session_objectives(payload, session_id)["verified"]
    payload["session"]["objectives"] = objectives[:-1]
    try:
        m13_cpp_sorting._verify_session_objectives(payload, session_id)
    except RuntimeError as error:
        assert "differ" in str(error)
    else:
        raise AssertionError("Mismatched persisted session objectives were accepted")


def test_rust_runner_candidate_map_and_mcp_result_errors_are_actionable() -> None:
    assert m13_rust_sorting._candidate_map(
        [{"implementation_ref": "rust-sort", "languages": ["rust"]}]
    ) == {"rust-sort": "rust"}
    assert m13_rust_sorting._tool_value(
        SimpleNamespace(isError=False, structuredContent={"ok": True}, content=[]),
        "describe_workload",
        {},
    ) == {"ok": True}
    assert m13_rust_sorting._tool_value(
        SimpleNamespace(
            isError=False,
            structuredContent=None,
            content=[SimpleNamespace(type="text", text='{"ok": true}')],
        ),
        "get_session",
        {},
    ) == {"ok": True}
    try:
        m13_rust_sorting._tool_value(
            SimpleNamespace(
                isError=True, structuredContent={"reason": "blocked"}, content=[]
            ),
            "benchmark",
            {"candidate_id": "approved-id"},
        )
    except RuntimeError as error:
        assert "approved-id" in str(error)
        assert "blocked" in str(error)
    else:
        raise AssertionError("MCP tool error was not raised")


def test_rust_runner_writes_atomic_checkpoint(tmp_path: Path) -> None:
    path = tmp_path / "progress.json"
    m13_rust_sorting._checkpoint(path, {"calls": [{"tool": "benchmark"}]})

    assert json.loads(path.read_text()) == {"calls": [{"tool": "benchmark"}]}
    assert not path.with_suffix(".json.tmp").exists()


def test_rust_runner_actual_mcp_preflight_checkpoints_discovery(
    tmp_path: Path, monkeypatch: Any
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    config = tmp_path / "host.toml"
    config.write_text("host config is only a path fixture", encoding="utf-8")
    rust_version = "rustc 1.100.1 (20ddd0171 2026-11-25)"
    c_version = "gcc 13.3.0"
    responses = {
        "describe_workload": {
            "workload": {
                "manifest_hash": "a" * 64,
                "approval_status": "approved",
                "execution_adapters": ["python", "c-native", "rust-native"],
                "toolchains": [
                    ["rust", "rustc", "fingerprint_matches", rust_version],
                    ["c", "cc", "fingerprint_matches", c_version],
                ],
            }
        },
        "list_candidates": {
            "items": [
                {"implementation_ref": name, "languages": [language]}
                for name, language in m13_rust_sorting.CANDIDATES.items()
            ]
        },
    }

    class FakeClient:
        async def __aenter__(self) -> Self:
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def initialize(self) -> None:
            return None

        async def call_tool(self, name: str, _args: dict[str, Any]) -> Any:
            return SimpleNamespace(
                isError=False, structuredContent=responses[name], content=[]
            )

    @asynccontextmanager
    async def fake_stdio(_parameters: Any) -> Any:
        yield object(), object()

    monkeypatch.setattr(m13_rust_sorting, "ClientSession", lambda *_args: FakeClient())
    monkeypatch.setattr(m13_rust_sorting, "stdio_client", fake_stdio)
    output = tmp_path / "preflight.json"
    args = SimpleNamespace(
        project=str(project),
        config=str(config),
        output=str(output),
        manifest_sha256="a" * 64,
        rustc_version=rust_version,
        execute=False,
    )

    evidence = asyncio.run(m13_rust_sorting._run(args))

    assert evidence["workflow_complete"] is True
    assert evidence["preflight"]["manifest_sha256"] == "a" * 64
    assert len(json.loads(output.read_text())["calls"]) == 2


def test_rust_runner_executes_full_mcp_workflow_exports_and_reconnects(
    tmp_path: Path, monkeypatch: Any
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    config = tmp_path / "host.toml"
    config.write_text("host config is only a path fixture", encoding="utf-8")
    rust_version = "rustc 1.100.1 (20ddd0171 2026-11-25)"
    c_version = "gcc 13.3.0"
    manifest_sha = "b" * 64
    session_id = "5f8d33a1-e561-4931-b02b-352fb3020fab"
    candidates = dict(m13_rust_sorting.CANDIDATES)
    candidate_ids = {name: f"candidate-{i}" for i, name in enumerate(candidates)}
    experiments: list[dict[str, str]] = []
    counter = 0

    class FakeClient:
        async def __aenter__(self) -> Self:
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def initialize(self) -> None:
            return None

        async def call_tool(self, name: str, arguments: dict[str, Any]) -> Any:
            nonlocal counter
            if name == "describe_workload":
                response = {
                    "workload": {
                        "manifest_hash": manifest_sha,
                        "approval_status": "approved",
                        "execution_adapters": ["python", "c-native", "rust-native"],
                        "toolchains": [
                            ["rust", "rustc", "fingerprint_matches", rust_version],
                            ["c", "cc", "fingerprint_matches", c_version],
                        ],
                    }
                }
            elif name == "list_candidates":
                response = {
                    "items": [
                        {"implementation_ref": ref, "languages": [language]}
                        for ref, language in candidates.items()
                    ]
                }
            elif name == "create_session":
                response = {"session_id": session_id}
            elif name == "register_candidate":
                response = {
                    "candidate_id": candidate_ids[arguments["implementation_ref"]]
                }
            elif name in {"benchmark", "validate"}:
                counter += 1
                experiment_id = f"experiment-{counter}"
                experiments.append({"id": experiment_id})
                failed_control = (
                    arguments["candidate_id"] == candidate_ids["incorrect-reverse"]
                )
                response = {
                    "experiment_id": experiment_id,
                    "status": "completed",
                    "correctness": "failed" if failed_control else "passed",
                }
            elif name == "get_session":
                response = {
                    "experiments": list(experiments),
                    "recommendation": {"selected_candidate_id": None},
                }
            elif name == "optimize":
                response = {"frontier": [], "selected_candidate_id": None}
            else:
                response = {}
            return SimpleNamespace(
                isError=False, structuredContent=response, content=[]
            )

    @asynccontextmanager
    async def fake_stdio(_parameters: Any) -> Any:
        yield object(), object()

    monkeypatch.setattr(m13_rust_sorting, "ClientSession", lambda *_args: FakeClient())
    monkeypatch.setattr(m13_rust_sorting, "stdio_client", fake_stdio)
    monkeypatch.setattr(
        m13_rust_sorting,
        "_export_raw_session",
        lambda _config, _session, path: path.write_text("{}", encoding="utf-8"),
    )
    output = tmp_path / "run.json"
    args = SimpleNamespace(
        project=str(project),
        config=str(config),
        output=str(output),
        manifest_sha256=manifest_sha,
        rustc_version=rust_version,
        execute=True,
    )

    evidence = asyncio.run(m13_rust_sorting._run(args))

    assert evidence["workflow_complete"] is True
    assert len(evidence["optimization_results"]["python-sort"]) == 2
    assert len(evidence["holdout_results"]) == 5
    assert evidence["same_server_readback_experiment_ids_match"] is True
    assert evidence["fresh_server_readback_ids_match"] is True
    assert len(evidence["calls"]) == 31
    assert output.with_name("raw-database.json").read_text() == "{}"


def test_raw_database_export_is_session_scoped_and_keeps_raw_measurements(
    tmp_path: Path,
) -> None:
    database = tmp_path / "study.duckdb"
    session_id = "5f8d33a1-e561-4931-b02b-352fb3020fab"
    workload_id = "99cdb273-4d99-5325-b24c-16dd81bb822e"
    experiment_id = "198136ee-07fc-4e4b-a978-e50bc8abae30"
    connection = duckdb.connect(str(database))
    connection.execute("CREATE TABLE sessions(session_id UUID, payload JSON)")
    connection.execute("CREATE TABLE workloads(workload_id UUID, payload JSON)")
    connection.execute("CREATE TABLE candidates(session_id UUID, payload JSON)")
    connection.execute(
        "CREATE TABLE experiments(experiment_id UUID, session_id UUID, payload JSON)"
    )
    connection.execute(
        "CREATE TABLE measurements(experiment_id UUID, metric VARCHAR, sample_index INTEGER, payload JSON)"
    )
    connection.execute("CREATE TABLE aggregates(experiment_id UUID, payload JSON)")
    connection.execute("CREATE TABLE results(experiment_id UUID, payload JSON)")
    connection.execute("CREATE TABLE recommendations(session_id UUID, payload JSON)")
    connection.execute(
        "INSERT INTO sessions VALUES (?, CAST(? AS JSON))",
        [session_id, json.dumps({"id": session_id, "workload_id": workload_id})],
    )
    connection.execute(
        "INSERT INTO workloads VALUES (?, CAST(? AS JSON))",
        [workload_id, json.dumps({"id": workload_id})],
    )
    connection.execute(
        "INSERT INTO candidates VALUES (?, CAST(? AS JSON))",
        [session_id, json.dumps({"id": "candidate-1"})],
    )
    connection.execute(
        "INSERT INTO experiments VALUES (?, ?, CAST(? AS JSON))",
        [experiment_id, session_id, json.dumps({"id": experiment_id})],
    )
    connection.execute(
        "INSERT INTO measurements VALUES (?, ?, ?, CAST(? AS JSON))",
        [
            experiment_id,
            "function_latency_ms",
            0,
            json.dumps({"value": 0.4, "unit": "ms", "pair_id": "case-1"}),
        ],
    )
    connection.execute(
        "INSERT INTO aggregates VALUES (?, CAST(? AS JSON))",
        [experiment_id, json.dumps({"metric": "function_latency_ms", "estimate": 0.4})],
    )
    connection.execute(
        "INSERT INTO results VALUES (?, CAST(? AS JSON))",
        [
            experiment_id,
            json.dumps({"experiment_id": experiment_id, "correctness": "passed"}),
        ],
    )
    connection.execute(
        "INSERT INTO recommendations VALUES (?, CAST(? AS JSON))",
        [
            session_id,
            json.dumps({"session_id": session_id, "selected_candidate_id": None}),
        ],
    )
    connection.close()
    config = tmp_path / "host.toml"
    config.write_text(
        f"workspace_roots = [{json.dumps(str(tmp_path))}]\n"
        f"database_path = {json.dumps(str(database))}\n",
        encoding="utf-8",
    )
    destination = tmp_path / "raw-database.json"

    m13_rust_sorting._export_raw_session(config, session_id, destination)

    export = json.loads(destination.read_text())
    assert export["sessions"][0]["id"] == session_id
    assert export["experiments"] == [{"id": experiment_id}]
    assert export["measurements"][0] == {
        "value": 0.4,
        "unit": "ms",
        "pair_id": "case-1",
        "experiment_id": experiment_id,
        "metric": "function_latency_ms",
        "sample_index": 0,
    }
    assert export["recommendations"][0]["selected_candidate_id"] is None


def test_fresh_session_audit_compares_two_server_process_readbacks(
    tmp_path: Path, monkeypatch: Any
) -> None:
    project = tmp_path / "project"
    project.mkdir()
    config = tmp_path / "host.toml"
    config.write_text('workspace_roots = ["."]\ndatabase_path = "db.duckdb"\n')
    recommendation = {"frontier": ["candidate"], "selected_candidate_id": None}
    session = {"recommendation": recommendation, "experiments": [{"id": "exp-1"}]}

    class FakeClient:
        async def __aenter__(self) -> Self:
            return self

        async def __aexit__(self, *_args: object) -> None:
            return None

        async def initialize(self) -> None:
            return None

        async def call_tool(self, name: str, _args: dict[str, Any]) -> Any:
            if name == "optimize":
                response = recommendation
            else:
                response = session
            return SimpleNamespace(
                isError=False, structuredContent=response, content=[]
            )

    @asynccontextmanager
    async def fake_stdio(_parameters: Any) -> Any:
        yield object(), object()

    monkeypatch.setattr(
        m13_rust_session_audit, "ClientSession", lambda *_args: FakeClient()
    )
    monkeypatch.setattr(m13_rust_session_audit, "stdio_client", fake_stdio)
    monkeypatch.setattr(
        m13_rust_session_audit,
        "_export_raw_session",
        lambda _config, _session, path: path.write_text("{}", encoding="utf-8"),
    )
    output = tmp_path / "audit.json"
    args = SimpleNamespace(
        project=str(project),
        config=str(config),
        output=str(output),
        session_id="5f8d33a1-e561-4931-b02b-352fb3020fab",
    )

    result = asyncio.run(m13_rust_session_audit._run(args))

    assert result["fresh_process_recommendations_match"] is True
    assert result["fresh_process_experiment_ids_match"] is True
    assert json.loads(output.read_text())["experiment_ids"] == ["exp-1"]
