"""Strict wire-protocol and worker contract tests."""

import json
import time

import pytest

from marginal.benchmark.protocol import (
    decode_request,
    decode_response,
    encode_request,
    encode_response,
)
from marginal.benchmark.python_adapter import PythonAdapter
from marginal.core.approval import ApprovedSnapshot
from marginal.errors import DomainError, ErrorCode


def test_request_round_trip_and_payload_validation() -> None:
    frame = encode_request("request-1", "run", {"values": [1, 2, 3]})
    request = decode_request(frame)
    assert request.id == "request-1"
    assert request.op == "run"
    assert request.payload == {"values": [1, 2, 3]}
    with pytest.raises(ValueError, match="setup payload"):
        encode_request("request-2", "setup", [])


@pytest.mark.parametrize(
    "frame",
    [
        b'{"version":2,"id":"x","op":"run","payload":null}\n',
        b'{"version":1,"id":"x","id":"y","op":"run","payload":null}\n',
        b'{"version":1,"id":"x","op":"run","payload":NaN}\n',
        b'{"version":1,"id":"x","op":"unknown","payload":null}\n',
        b'{"version":1,"id":"x","op":"setup","payload":[]}\n',
        b'{"version":1,"id":"x","op":"run","payload":null,"extra":true}\n',
        b"[]\n",
        b"{}\n{}\n",
        b"{}",
        b"{}\r\n",
        b"\xff\n",
    ],
)
def test_invalid_requests_are_rejected(frame: bytes) -> None:
    with pytest.raises((ValueError, TypeError)):
        decode_request(frame)


def test_response_round_trip_and_id_op_binding() -> None:
    frame = encode_response("r1", "run", payload={"answer": 42}, function_latency_ns=17)
    response = decode_response(frame, expected_id="r1", expected_op="run")
    assert response.status == "ok"
    assert response.payload == {"answer": 42}
    assert response.function_latency_ns == 17
    with pytest.raises(ValueError, match="ID"):
        decode_response(frame, expected_id="other")
    with pytest.raises(ValueError, match="operation"):
        decode_response(frame, expected_op="setup")


@pytest.mark.parametrize(
    "body",
    [
        {
            "version": 1,
            "id": "x",
            "op": "run",
            "status": "success",
            "payload": 1,
            "function_latency_ns": 1,
        },
        {"version": 1, "id": "x", "op": "run", "status": "ok", "payload": 1},
        {
            "version": 1,
            "id": "x",
            "op": "run",
            "status": "ok",
            "payload": 1,
            "function_latency_ns": True,
        },
        {
            "version": 1,
            "id": "x",
            "op": "run",
            "status": "ok",
            "payload": 1,
            "function_latency_ns": -1,
        },
        {
            "version": 1,
            "id": "x",
            "op": "setup",
            "status": "ok",
            "payload": None,
            "function_latency_ns": 1,
        },
        {
            "version": 1,
            "id": "x",
            "op": "run",
            "status": "error",
            "payload": None,
            "error": "nope",
            "function_latency_ns": 1,
        },
        {
            "version": 1,
            "id": "x",
            "op": "run",
            "status": "ok",
            "payload": float("inf"),
            "function_latency_ns": 1,
        },
        {
            "version": True,
            "id": "x",
            "op": "run",
            "status": "ok",
            "payload": 1,
            "function_latency_ns": 1,
        },
    ],
)
def test_invalid_responses_are_rejected(body: dict[str, object]) -> None:
    raw = json.dumps(body, allow_nan=True, separators=(",", ":")).encode() + b"\n"
    with pytest.raises(ValueError):
        decode_response(raw)


def test_encoding_rejects_nonfinite_values_and_oversized_frames() -> None:
    with pytest.raises(ValueError, match="non-finite"):
        encode_request("x", "run", {"bad": float("nan")})
    with pytest.raises(ValueError, match="limit"):
        encode_request("x", "run", "too large", max_frame_bytes=8)
    with pytest.raises(ValueError, match="limit"):
        decode_request(b'{"version":1}\n', max_frame_bytes=4)


def test_default_frame_limit_accepts_large_approved_input() -> None:
    payload = {"data": "x" * (2 * 1_048_576)}

    frame = encode_request("large-input", "run", payload)

    assert len(frame) > 1_048_576
    assert decode_request(frame).payload == payload


def _snapshot(candidate_source: str) -> ApprovedSnapshot:
    return ApprovedSnapshot(
        workload_id="test-workload",
        candidate_id="test-candidate",
        configuration={"offset": 5},
        manifest_hash="a" * 64,
        artifacts={"candidate.py": candidate_source.encode("utf-8")},
        data=b"",
        data_artifacts={},
        dependencies=b"",
        dependency_artifacts={},
        data_hash="a" * 64,
        dependency_hash="a" * 64,
        candidate_hash="a" * 64,
        manifest_bytes=b"{}",
    )


def test_python_adapter_runs_setup_repeatedly_and_teardown_in_worker() -> None:
    snapshot = _snapshot(
        "def setup(config):\n"
        "    print('candidate setup output')\n"
        "    return config['offset']\n"
        "def execute(state, value):\n"
        "    print('candidate run output')\n"
        "    return value + state\n"
        "def teardown(state):\n"
        "    print('candidate teardown output')\n"
    )
    adapter = PythonAdapter(
        snapshot, "candidate:execute", time.monotonic() + 10, lambda: False
    )
    with adapter as worker:
        first = worker.invoke(7)
        second = worker.invoke(8)
        assert first.output == 12
        assert second.output == 13
        assert first.function_latency_ns >= 0
        assert first.process_latency_ns >= first.function_latency_ns
        assert first.cpu_seconds is None or first.cpu_seconds >= 0
        assert first.peak_rss_bytes is None or first.peak_rss_bytes >= 0


def test_python_adapter_accepts_approved_filename_entrypoint() -> None:
    adapter = PythonAdapter(
        _snapshot(
            "def setup(config): return config['offset']\n"
            "def execute(state, value): return value + state\n"
            "def teardown(state): pass\n"
        ),
        "candidate.py",
        time.monotonic() + 10,
        lambda: False,
    )
    with adapter as worker:
        assert worker.invoke(2).output == 7


def test_python_adapter_redacts_candidate_errors() -> None:
    snapshot = _snapshot(
        "def setup(config): return None\n"
        "def execute(state, value): raise RuntimeError('secret trace detail')\n"
        "def teardown(state): pass\n"
    )
    adapter = PythonAdapter(
        snapshot, "candidate:execute", time.monotonic() + 10, lambda: False
    )
    with adapter as worker, pytest.raises(DomainError) as caught:
        worker.invoke(1)
    assert caught.value.code is ErrorCode.EXECUTION_FAILED
    assert "secret trace detail" not in str(caught.value)


def test_python_adapter_rejects_missing_approved_module() -> None:
    adapter = PythonAdapter(
        _snapshot(
            "def setup(config): return None\ndef execute(state, value): return value\ndef teardown(state): pass\n"
        ),
        "outside:execute",
        time.monotonic() + 10,
        lambda: False,
    )
    with pytest.raises(DomainError) as caught:
        adapter.__enter__()
    assert caught.value.code is ErrorCode.NOT_APPROVED
