"""Test candidate discovery and actionable MCP runner error reporting."""

from marginal.study import m13_rust_sorting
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
