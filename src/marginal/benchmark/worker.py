"""Trusted child process that loads only the staged approved candidate."""

from __future__ import annotations

import importlib
import json
import os
import sys
import time
from collections.abc import Callable
from typing import IO, Any

from marginal.benchmark.protocol import (
    decode_request,
    encode_response,
)


def _send(frame: bytes, output: Any) -> None:
    output.write(frame)
    output.flush()


def _reply(
    request_id: str,
    operation: str,
    output: Any,
    *,
    payload: Any = None,
    elapsed: int | None = None,
    error: str | None = None,
    max_frame_bytes: int,
) -> None:
    _send(
        encode_response(
            request_id,
            operation,
            payload=payload,
            function_latency_ns=elapsed,
            error=error,
            max_frame_bytes=max_frame_bytes,
        ),
        output,
    )


def _read_frame(stream: IO[bytes], limit: int) -> bytes | None:
    data = stream.readline(limit + 1)
    if not isinstance(data, bytes):
        raise TypeError("worker input must be bytes")
    if not data:
        return None
    if len(data) > limit or not data.endswith(b"\n"):
        raise ValueError("request frame exceeds limit")
    return data


def _import_entrypoint(
    root: str, entrypoint: str
) -> tuple[Callable[..., Any], Callable[..., Any], Callable[..., Any]]:
    module_name, function_name = entrypoint.split(":", maxsplit=1)
    sys.path.insert(0, root)
    module = importlib.import_module(module_name)
    setup = getattr(module, "setup", None)
    execute = getattr(module, function_name, None)
    teardown = getattr(module, "teardown", None)
    if not callable(setup) or not callable(execute) or not callable(teardown):
        raise TypeError("candidate entry point does not implement required functions")
    return setup, execute, teardown


def main() -> int:
    args = sys.argv[1:]
    if len(args) != 3:
        return 2
    root, entrypoint, raw_limit = args
    try:
        limit = int(raw_limit)
        if limit <= 1:
            return 2
    except ValueError:
        return 2

    # Keep protocol output on its saved descriptor and redirect candidate stdout to stderr.
    protocol_fd = os.dup(1)
    os.dup2(2, 1)
    protocol_output = os.fdopen(protocol_fd, "wb", buffering=0)
    request_stream = sys.stdin.buffer
    setup_fn: Callable[..., Any] | None = None
    execute_fn: Callable[..., Any] | None = None
    teardown_fn: Callable[..., Any] | None = None
    state: Any = None
    setup_done = False

    while True:
        try:
            frame = _read_frame(request_stream, limit)
            if frame is None:
                return 0
            request = decode_request(frame, max_frame_bytes=limit)
        except (OSError, ValueError):
            return 2

        if request.op == "handshake":
            _reply(request.id, request.op, protocol_output, max_frame_bytes=limit)
            continue
        if request.op == "setup":
            if setup_done:
                _reply(
                    request.id,
                    request.op,
                    protocol_output,
                    error="worker setup failed",
                    max_frame_bytes=limit,
                )
                continue
            try:
                setup_fn, execute_fn, teardown_fn = _import_entrypoint(root, entrypoint)
                state = setup_fn(request.payload)
                setup_done = True
                _reply(request.id, request.op, protocol_output, max_frame_bytes=limit)
            except Exception:  # noqa: BLE001 - redact arbitrary candidate failures
                _reply(
                    request.id,
                    request.op,
                    protocol_output,
                    error="candidate setup failed",
                    max_frame_bytes=limit,
                )
            continue
        if request.op == "run":
            if not setup_done or execute_fn is None:
                _reply(
                    request.id,
                    request.op,
                    protocol_output,
                    error="candidate execution failed",
                    max_frame_bytes=limit,
                )
                continue
            try:
                started = time.perf_counter_ns()
                result = execute_fn(state, request.payload)
                elapsed = time.perf_counter_ns() - started
                # Use the same strict JSON serializer as the frame encoder.
                json.dumps(result, allow_nan=False, separators=(",", ":"))
                _reply(
                    request.id,
                    request.op,
                    protocol_output,
                    payload=result,
                    elapsed=elapsed,
                    max_frame_bytes=limit,
                )
            except Exception:  # noqa: BLE001 - candidate outputs can fail in any way
                _reply(
                    request.id,
                    request.op,
                    protocol_output,
                    error="candidate execution failed",
                    max_frame_bytes=limit,
                )
            continue
        if request.op == "teardown":
            if setup_done and teardown_fn is not None:
                try:
                    teardown_fn(state)
                except Exception:  # noqa: BLE001 - teardown failures are caller-safe
                    _reply(
                        request.id,
                        request.op,
                        protocol_output,
                        error="candidate teardown failed",
                        max_frame_bytes=limit,
                    )
                    return 0
            _reply(request.id, request.op, protocol_output, max_frame_bytes=limit)
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
