"""Exercise the language-neutral native worker lifecycle without a compiler."""

from __future__ import annotations

import ctypes
import io
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from marginal.benchmark import native_worker
from marginal.benchmark.protocol import (
    DEFAULT_MAX_FRAME_BYTES,
    Response,
    decode_response,
    encode_request,
)


class _NativeFunction:
    def __init__(self, function: Any) -> None:
        self.function = function
        self.argtypes: Any = None
        self.restype: Any = None

    def __call__(self, *args: Any) -> Any:
        return self.function(*args)


def _run_worker(
    monkeypatch: pytest.MonkeyPatch,
    *,
    run_output: bytes = b"9007199254740993",
) -> tuple[int, list[Response], dict[str, int]]:
    requests = b"".join(
        (
            encode_request("handshake-1", "handshake"),
            encode_request("setup-1", "setup", {"mode": "test"}),
            encode_request("run-1", "run", 9007199254740993),
            encode_request("teardown-1", "teardown"),
        )
    )
    output = io.BytesIO()
    lifecycle = {"setup": 0, "run": 0, "teardown": 0}

    def setup(configuration: Any, length: int) -> int:
        lifecycle["setup"] += 1
        assert b"mode" in ctypes.string_at(configuration, length)
        return 0

    def run(
        input_value: Any,
        input_length: int,
        output_value: Any,
        output_capacity: int,
        output_length: Any,
    ) -> int:
        lifecycle["run"] += 1
        assert ctypes.string_at(input_value, input_length) == b"9007199254740993"
        if len(run_output) > output_capacity:
            return 1
        ctypes.memmove(output_value, run_output, len(run_output))
        ctypes.cast(output_length, ctypes.POINTER(ctypes.c_size_t))[0] = len(run_output)
        return 0

    def teardown() -> int:
        lifecycle["teardown"] += 1
        return 0

    library = SimpleNamespace(
        marginal_setup=_NativeFunction(setup),
        marginal_run=_NativeFunction(run),
        marginal_teardown=_NativeFunction(teardown),
    )
    monkeypatch.setattr(native_worker.ctypes, "CDLL", lambda _path: library)
    monkeypatch.setattr(native_worker.os, "dup", lambda _fd: 91)
    monkeypatch.setattr(native_worker.os, "dup2", lambda _source, _target: None)
    monkeypatch.setattr(native_worker.os, "fdopen", lambda *_args, **_kwargs: output)
    monkeypatch.setattr(
        native_worker.sys,
        "stdin",
        SimpleNamespace(buffer=io.BytesIO(requests)),
    )
    monkeypatch.setattr(
        native_worker.sys,
        "argv",
        ["native_worker.py", str(Path("candidate.so")), str(DEFAULT_MAX_FRAME_BYTES)],
    )
    code = native_worker.main()
    responses = [
        decode_response(frame + b"\n") for frame in output.getvalue().splitlines()
    ]
    return code, responses, lifecycle


def test_native_worker_uses_v1_lifecycle_and_preserves_wide_integer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    code, responses, lifecycle = _run_worker(monkeypatch)

    assert code == 0
    assert [item.op for item in responses] == [
        "handshake",
        "setup",
        "run",
        "teardown",
    ]
    assert responses[2].payload == 9007199254740993
    assert responses[2].status == "ok"
    assert lifecycle == {"setup": 1, "run": 1, "teardown": 1}


@pytest.mark.parametrize(
    "run_output",
    [
        b"NaN",
        b"not-json",
        b'{"duplicate":1,"duplicate":2}',
        b"1e9999",
        b"x" * (DEFAULT_MAX_FRAME_BYTES + 1),
    ],
)
def test_native_worker_rejects_malformed_or_oversized_candidate_json_output(
    monkeypatch: pytest.MonkeyPatch, run_output: bytes
) -> None:
    code, responses, lifecycle = _run_worker(monkeypatch, run_output=run_output)

    assert code == 0
    assert responses[2].status == "error"
    assert responses[2].error == "native candidate execution failed"
    assert lifecycle["teardown"] == 1
