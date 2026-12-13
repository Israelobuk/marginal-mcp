"""Strict bounded JSON-lines protocol shared by host and trusted worker."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

PROTOCOL_VERSION = 1
DEFAULT_MAX_FRAME_BYTES = 16 * 1_048_576
_OPERATIONS = {"handshake", "setup", "run", "teardown"}
_STATUSES = {"ok", "error"}


@dataclass(frozen=True, slots=True)
class Request:
    version: Literal[1]
    id: str
    op: Literal["handshake", "setup", "run", "teardown"]
    payload: Any = None


@dataclass(frozen=True, slots=True)
class Response:
    version: Literal[1]
    id: str
    status: Literal["ok", "error"]
    op: str
    payload: Any = None
    function_latency_ns: int | None = None
    error: str | None = None


def _json_value(value: Any, path: str = "$") -> None:
    if value is None or isinstance(value, (str, bool, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError(f"non-finite JSON number at {path}")
        return
    if isinstance(value, list):
        for index, item in enumerate(value):
            _json_value(item, f"{path}[{index}]")
        return
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise TypeError(f"non-string JSON object key at {path}")
            _json_value(item, f"{path}.{key}")
        return
    raise ValueError(f"non-JSON value at {path}")


def _pairs(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate JSON object key")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError(f"invalid JSON numeric constant {value}")


def _dump(frame: Mapping[str, Any], max_frame_bytes: int) -> bytes:
    _json_value(dict(frame))
    try:
        body = json.dumps(
            frame,
            ensure_ascii=False,
            allow_nan=False,
            separators=(",", ":"),
            sort_keys=True,
        ).encode("utf-8")
    except (TypeError, ValueError, UnicodeEncodeError) as exc:
        raise ValueError("frame is not strict JSON") from exc
    if not isinstance(max_frame_bytes, int) or max_frame_bytes <= 1:
        raise ValueError("frame limit must be an integer greater than one")
    if len(body) + 1 > max_frame_bytes:
        raise ValueError("frame exceeds configured byte limit")
    return body + b"\n"


def _load(frame: bytes, max_frame_bytes: int) -> dict[str, Any]:
    if not isinstance(frame, bytes) or not frame.endswith(b"\n"):
        raise ValueError("frame must be bytes ending in one newline")
    if len(frame) > max_frame_bytes:
        raise ValueError("frame exceeds configured byte limit")
    if frame.count(b"\n") != 1 or b"\r" in frame:
        raise ValueError("frame must contain exactly one JSON line")
    try:
        parsed = json.loads(
            frame[:-1].decode("utf-8", errors="strict"),
            object_pairs_hook=_pairs,
            parse_constant=_reject_constant,
        )
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValueError("frame is not valid strict JSON") from exc
    if not isinstance(parsed, dict):
        raise TypeError("frame root must be a JSON object")
    _json_value(parsed)
    return parsed


def _check_id(value: Any) -> str:
    if not isinstance(value, str) or not value or len(value) > 128:
        raise ValueError(
            "request ID must be a non-empty string of at most 128 characters"
        )
    return value


def encode_request(
    request_id: str,
    op: str,
    payload: Any = None,
    *,
    max_frame_bytes: int = DEFAULT_MAX_FRAME_BYTES,
) -> bytes:
    _check_id(request_id)
    if op not in _OPERATIONS:
        raise ValueError("unknown protocol operation")
    if op in {"handshake", "teardown"} and payload is not None:
        raise ValueError(f"{op} request cannot carry a payload")
    if op == "setup" and not isinstance(payload, dict):
        raise ValueError("setup payload must be a JSON object")
    return _dump(
        {"version": PROTOCOL_VERSION, "id": request_id, "op": op, "payload": payload},
        max_frame_bytes,
    )


def decode_request(
    frame: bytes, *, max_frame_bytes: int = DEFAULT_MAX_FRAME_BYTES
) -> Request:
    obj = _load(frame, max_frame_bytes)
    if set(obj) != {"version", "id", "op", "payload"}:
        raise ValueError("request fields do not match protocol schema")
    if obj["version"] != PROTOCOL_VERSION or isinstance(obj["version"], bool):
        raise ValueError("unsupported protocol version")
    request_id = _check_id(obj["id"])
    op = obj["op"]
    if not isinstance(op, str) or op not in _OPERATIONS:
        raise ValueError("unknown protocol operation")
    payload = obj["payload"]
    if op in {"handshake", "teardown"} and payload is not None:
        raise ValueError(f"{op} request cannot carry a payload")
    if op == "setup" and not isinstance(payload, dict):
        raise ValueError("setup payload must be a JSON object")
    return Request(PROTOCOL_VERSION, request_id, op, payload)  # type: ignore[arg-type]


def encode_response(
    request_id: str,
    op: str,
    *,
    payload: Any = None,
    function_latency_ns: int | None = None,
    error: str | None = None,
    max_frame_bytes: int = DEFAULT_MAX_FRAME_BYTES,
) -> bytes:
    _check_id(request_id)
    if op not in _OPERATIONS:
        raise ValueError("unknown protocol operation")
    if error is not None and (not isinstance(error, str) or not error):
        raise ValueError("error message must be a non-empty string")
    if function_latency_ns is not None and (
        isinstance(function_latency_ns, bool)
        or not isinstance(function_latency_ns, int)
        or function_latency_ns < 0
    ):
        raise ValueError("function latency must be a non-negative integer")
    if error is not None and (payload is not None or function_latency_ns is not None):
        raise ValueError("error response cannot contain result fields")
    if op != "run" and function_latency_ns is not None:
        raise ValueError("only run responses may include function latency")
    status = "error" if error is not None else "ok"
    body: dict[str, Any] = {
        "version": PROTOCOL_VERSION,
        "id": request_id,
        "op": op,
        "status": status,
        "payload": payload,
    }
    if function_latency_ns is not None:
        body["function_latency_ns"] = function_latency_ns
    if error is not None:
        body["error"] = error
    return _dump(body, max_frame_bytes)


def decode_response(
    frame: bytes,
    *,
    expected_id: str | None = None,
    expected_op: str | None = None,
    max_frame_bytes: int = DEFAULT_MAX_FRAME_BYTES,
) -> Response:
    obj = _load(frame, max_frame_bytes)
    base = {"version", "id", "op", "status", "payload"}
    allowed = base | {"function_latency_ns", "error"}
    if not base.issubset(obj) or not set(obj).issubset(allowed):
        raise ValueError("response fields do not match protocol schema")
    if obj["version"] != PROTOCOL_VERSION or isinstance(obj["version"], bool):
        raise ValueError("unsupported protocol version")
    request_id = _check_id(obj["id"])
    if expected_id is not None and request_id != expected_id:
        raise ValueError("response request ID does not match")
    op, status = obj["op"], obj["status"]
    if not isinstance(op, str) or op not in _OPERATIONS:
        raise ValueError("unknown response operation")
    if expected_op is not None and op != expected_op:
        raise ValueError("response operation does not match")
    if not isinstance(status, str) or status not in _STATUSES:
        raise ValueError("unknown response status")
    latency = obj.get("function_latency_ns")
    error = obj.get("error")
    payload = obj["payload"]
    if status == "error":
        if set(obj) != base | {"error"} or not isinstance(error, str) or not error:
            raise ValueError("error response requires only a bounded error message")
        if payload is not None:
            raise ValueError("error response cannot contain a payload")
    else:
        if "error" in obj:
            raise ValueError("successful response cannot include an error")
        if latency is not None and (
            isinstance(latency, bool) or not isinstance(latency, int) or latency < 0
        ):
            raise ValueError("function latency must be a non-negative integer")
        if op == "run" and latency is None:
            raise ValueError("run response requires function latency")
        if op != "run" and latency is not None:
            raise ValueError("only run responses may include function latency")
        if op != "run" and payload is not None:
            raise ValueError("only run responses may include a payload")
    return Response(PROTOCOL_VERSION, request_id, status, op, payload, latency, error)  # type: ignore[arg-type]
