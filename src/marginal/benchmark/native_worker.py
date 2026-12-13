"""Protocol-v1 worker that calls a fixed native C ABI in its child process."""

from __future__ import annotations

import ctypes
import json
import os
import sys
import time
from typing import Any

from marginal.benchmark.protocol import decode_request, encode_response


def _loads_strict(raw: bytes) -> Any:
    def pairs(items: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate JSON key")
            result[key] = value
        return result

    def reject(value: str) -> None:
        raise ValueError(f"non-standard JSON number: {value}")

    return json.loads(
        raw.decode("utf-8", errors="strict"),
        object_pairs_hook=pairs,
        parse_constant=reject,
    )


def _json_bytes(value: Any) -> bytes:
    return json.dumps(
        value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    ).encode("utf-8", errors="strict")


def _reply(
    output: Any,
    request_id: str,
    operation: str,
    *,
    payload: Any = None,
    latency: int | None = None,
    error: str | None = None,
    limit: int,
) -> None:
    output.write(
        encode_response(
            request_id,
            operation,
            payload=payload,
            function_latency_ns=latency,
            error=error,
            max_frame_bytes=limit,
        )
    )
    output.flush()


def _read_frame(limit: int) -> bytes | None:
    frame = sys.stdin.buffer.readline(limit + 1)
    if not frame:
        return None
    if len(frame) > limit or not frame.endswith(b"\n"):
        raise ValueError("request frame exceeds limit")
    return frame


def main() -> int:
    if len(sys.argv) != 3:
        return 2
    library_path, raw_limit = sys.argv[1:]
    try:
        limit = int(raw_limit)
        if limit <= 1:
            return 2
    except (OSError, AttributeError, ValueError):
        return 2

    # Preserve protocol stdout, then direct candidate C/Python output to stderr.
    protocol_fd = os.dup(1)
    os.dup2(2, 1)
    protocol_output = os.fdopen(protocol_fd, "wb", buffering=0)
    try:
        library = ctypes.CDLL(library_path)
        setup = library.marginal_setup
        setup.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        setup.restype = ctypes.c_int
        run = library.marginal_run
        run.argtypes = [
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.c_void_p,
            ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_size_t),
        ]
        run.restype = ctypes.c_int
        teardown = library.marginal_teardown
        teardown.argtypes = []
        teardown.restype = ctypes.c_int
    except (OSError, AttributeError, ValueError):
        return 2
    setup_done = False
    while True:
        try:
            frame = _read_frame(limit)
            if frame is None:
                return 0
            request = decode_request(frame, max_frame_bytes=limit)
        except (OSError, UnicodeError, TypeError, ValueError):
            return 2

        if request.op == "handshake":
            _reply(protocol_output, request.id, request.op, limit=limit)
        elif request.op == "setup":
            if setup_done:
                _reply(
                    protocol_output,
                    request.id,
                    request.op,
                    error="native worker setup failed",
                    limit=limit,
                )
                continue
            try:
                configuration = _json_bytes(request.payload)
                config_buffer = ctypes.create_string_buffer(configuration)
                if setup(config_buffer, len(configuration)) != 0:
                    raise ValueError("setup rejected")
                setup_done = True
                _reply(protocol_output, request.id, request.op, limit=limit)
            except (TypeError, ValueError, UnicodeError, ctypes.ArgumentError):
                _reply(
                    protocol_output,
                    request.id,
                    request.op,
                    error="native worker setup failed",
                    limit=limit,
                )
        elif request.op == "run":
            if not setup_done:
                _reply(
                    protocol_output,
                    request.id,
                    request.op,
                    error="native candidate execution failed",
                    limit=limit,
                )
                continue
            try:
                input_bytes = _json_bytes(request.payload)
                input_buffer = ctypes.create_string_buffer(input_bytes)
                output_buffer = ctypes.create_string_buffer(limit - 1)
                output_length = ctypes.c_size_t()
                started = time.perf_counter_ns()
                code = run(
                    input_buffer,
                    len(input_bytes),
                    output_buffer,
                    len(output_buffer),
                    ctypes.byref(output_length),
                )
                elapsed = time.perf_counter_ns() - started
                if code != 0 or output_length.value > len(output_buffer):
                    raise ValueError("candidate call failed or output overflowed")
                payload = _loads_strict(output_buffer.raw[: output_length.value])
                _reply(
                    protocol_output,
                    request.id,
                    request.op,
                    payload=payload,
                    latency=elapsed,
                    limit=limit,
                )
            except (TypeError, ValueError, UnicodeError, ctypes.ArgumentError):
                _reply(
                    protocol_output,
                    request.id,
                    request.op,
                    error="native candidate execution failed",
                    limit=limit,
                )
        elif request.op == "teardown":
            if setup_done and teardown() != 0:
                _reply(
                    protocol_output,
                    request.id,
                    request.op,
                    error="native candidate teardown failed",
                    limit=limit,
                )
                return 0
            _reply(protocol_output, request.id, request.op, limit=limit)
            return 0


if __name__ == "__main__":
    raise SystemExit(main())
