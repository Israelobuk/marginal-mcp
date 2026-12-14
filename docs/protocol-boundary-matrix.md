# MCP and execution boundary/error matrix

This matrix maps the requested boundary conditions to implemented behavior,
caller-visible error/status, and existing or newly added regression coverage.
`INVALID_ARGUMENT`, `NOT_FOUND`, and the other listed values are `ErrorCode`
strings from the MCP error envelope. Benchmark failures that are represented as
persisted experiment outcomes return an experiment status and `error_code`
instead of turning the entire tool call into a transport error. Correctness
failure is a result, not a transport exception.

| Condition | Expected and implemented behavior | Error/status | Test coverage | Audit |
|---|---|---|---|---|
| Unknown/unapproved workload reference | No session or execution; only IDs in the host pin catalog are accepted | `NOT_APPROVED` for session creation; `NOT_FOUND` for discovery lookup | `tests/integration/test_mcp_stdio.py::test_stdio_client_discovers_and_executes_approved_workflow`; `tests/unit/test_discovery.py` | PASS |
| Unapproved manifest or implementation | Reject before candidate bytes are used; manifest and artifact pins are rechecked | `NOT_APPROVED`; changed bytes use `ARTIFACT_CHANGED` | `tests/unit/test_approval_fingerprints.py::test_registry_denies_unpinned_ids_and_typed_config_mismatch`, `::test_registry_denies_changed_manifest`; stdio approval-recheck test | PASS |
| Manifest digest/fingerprint mismatch | Fail before reservation or execution; no experiment is created | `ARTIFACT_CHANGED` | `tests/unit/test_discovery.py::test_rejects_tampered_pin_and_manifest_path_escape`; `tests/integration/test_mcp_stdio.py::test_mcp_rechecks_host_approval_before_candidate_execution` | PASS |
| Compiler fingerprint/version/target mismatch | Reject compiler identity or target before compilation; never substitute a matching PATH tool | `NOT_APPROVED`; missing executable uses `TOOLCHAIN_UNAVAILABLE` | `tests/unit/test_c_adapter.py`, `test_cpp_adapter.py`, `test_rust_adapter.py`; C++ checks path/hash/version/triple, Rust also canonical path/host triple | PASS |
| Malformed objective/selection policy | Schema or policy validation rejects duplicates, undeclared metrics, bad priorities, and invalid selection policy | `INVALID_ARGUMENT` (schema validation is an MCP invalid-params response) | `tests/unit/test_schemas.py`; `tests/integration/test_mcp_stdio.py::test_stdio_rejects_invalid_optimize_policy_without_corrupting_session`; C++ runner policy tests | PASS |
| Explicit objective-policy conflict | The C++ study runner rejects a conflicting explicit workload declaration and verifies session objectives after session creation. An absent workload-level declaration is allowed; MCP session objectives are then explicit at creation. | Runner preflight failure before candidate execution; session-level invalid metrics/units use `INVALID_ARGUMENT` | `tests/unit/test_m13_study_runner.py`; `tests/integration/test_cpp_mcp_execution.py` actual discovery/preflight path | PASS |
| Unsupported metric or unit | Objective and constraint metrics must be declared and units must match the host workload registry | `INVALID_ARGUMENT` | `tests/unit/test_schemas.py::test_session_checks_metric_uniqueness_and_units`; `tests/integration/test_mcp_stdio.py::test_stdio_allows_workload_scoped_units_for_generic_throughput` | PASS |
| Invalid candidate reference or configuration | Only host-listed implementation IDs and allowed configuration values are accepted; malformed config is rejected before execution | `NOT_APPROVED` or `INVALID_ARGUMENT` for schema-invalid JSON | `tests/unit/test_approval_fingerprints.py`; `tests/unit/test_cpp_adapter.py`; live MCP unknown-reference and arbitrary-config cases added in `test_stdio_client_discovers_and_executes_approved_workflow` | PASS |
| Duplicate request / idempotent retry | Same request ID and request fingerprint returns the existing reservation/result; a conflicting reuse is rejected | Same experiment ID on retry; `INVALID_ARGUMENT` for conflicting reuse; exhausted new request uses `BUDGET_EXHAUSTED` | `tests/unit/test_budget.py::test_duplicate_request_id_is_idempotent_while_running_and_after_settlement`; `tests/integration/test_mcp_stdio.py::test_adaptive_mcp_duplicate_execution_and_complete_budget_exhaustion` | PASS |
| Invalid repetition count or seed | Reject nonpositive counts, counts above manifest maximum, and seeds outside the approved list before reservation | MCP invalid-params or `INVALID_ARGUMENT`; budget remains unchanged | `tests/unit/test_evaluator.py::test_workload_rejects_unapproved_seed_and_repetition_limit`; stdio invalid-repetition case asserts no experiment/trial charge | PASS |
| Trial/runtime budget exhausted | Do not start work exceeding the remaining budget; settle timeouts and cancellation conservatively | `BUDGET_EXHAUSTED`; persisted timeout uses `TIMEOUT` | `tests/unit/test_budget.py`; `tests/integration/test_mcp_stdio.py::test_adaptive_mcp_duplicate_execution_and_complete_budget_exhaustion`, `::test_stdio_timeout_persists_budget_and_stops_worker` | PASS |
| Compilation failure / build timeout | Retain a failed experiment and compile duration; distinguish nonzero exit from deadline | `BUILD_FAILED` / `BUILD_TIMEOUT` | `tests/unit/test_c_adapter.py::test_build_failure_cleans_temporary_stage`; C++/Rust actual MCP build-failure cases | PASS |
| Execution crash or invocation timeout | Terminate worker/process group, persist failure/timeout, and retain the charge | `EXECUTION_FAILED` / `TIMEOUT` | `tests/integration/test_runner.py`; C actual MCP crash case; Rust actual MCP timeout case | PASS |
| Malformed candidate output | Strict UTF-8 JSON, duplicate-key and finite-number checks reject output; candidate failure is retained | `EXECUTION_FAILED` in the experiment result | `tests/unit/test_native_worker.py::test_native_worker_rejects_malformed_or_oversized_candidate_json_output`; Rust actual MCP malformed-output fixture | PASS |
| Correctness failure | Preserve the measured result and mark it failed; exclude it from comparison/frontier/recommendation | Experiment remains recorded; `correctness=failed`; no unique error code is required | M13 C/Rust/C++ incorrect-control evidence; `tests/unit/test_optimization.py::test_pareto_excludes_missing_incompatible_and_incorrect_results_with_reasons` | PASS |
| Incompatible evidence groups | Never pool different workload/environment/split/seed groups. Explicit comparison IDs must form one common group | `INCOMPATIBLE_EVIDENCE`; optimizer returns compatibility-filtered evidence with warnings | `tests/unit/test_mcp_stdio.py::test_compare_rejects_explicitly_mixed_seed_evidence` added; M13 raw audit reconstructs seed-specific frontiers and optimizer choice | PASS |
| Missing/insufficient validation evidence | Recommendation remains pending/indeterminate; validation requires an independent pinned holdout; missing objective/constraint evidence cannot confirm | `validation_status=pending` or `insufficient_evidence`; invalid host holdout pin uses `NOT_APPROVED`/`ARTIFACT_CHANGED` | `tests/unit/test_recommendation.py::test_frontier_has_only_feasible_correctness_passed_candidates`, `::test_missing_interval_is_indeterminate_and_excluded`; stdio validation/persistence test; M13 audits | PASS |
| Session persistence and restart recovery | Persist sessions, results, budget, decisions and recommendations; reopen/restart must preserve IDs and idempotency | Normal readback; corrupt storage uses `STORAGE_ERROR` | `tests/unit/test_repository.py`; `tests/integration/test_mcp_stdio.py::test_adaptive_decision_replays_after_server_restart`; owner fresh-server C++/Rust readbacks | PASS |
| Pagination and invalid cursors | Bound page sizes; bind cursors to workload/type/session; malformed, overlong, or cross-scope cursors are rejected | `INVALID_ARGUMENT` | `tests/unit/test_discovery.py::test_candidate_pages_are_bounded_cursor_scoped_and_omit_refs`; live malformed discovery and session cursors plus cross-scope cursor cases added to `tests/integration/test_mcp_stdio.py::test_stdio_client_discovers_and_executes_approved_workflow` | PASS |

## Verification notes

- New live MCP tests exercise malformed and cross-scope discovery cursors,
  session cursors, unknown implementation references, arbitrary candidate
  configuration, and explicit cross-seed comparison. They do not execute
  native study candidates or alter any approved workload.
- Existing native actual-MCP fixtures cover Linux C, C++, and Rust build/run
  paths; Windows exercises Python MCP plus native unsupported behavior. Exact
  platform scope is listed in [`compiler-platform-inventory.md`](compiler-platform-inventory.md).
- The known Rust and C++ sorting studies were not rerun. Their experiment
  records, incompatible/control outcomes, raw data, provenance, optimizer
  groups/frontiers, uncertainty, holdout overlap and fresh-server audits remain
  preserved in the existing evidence directories.
- This is a code/test audit, not a security sandbox certification. Native
  artifacts execute with host-user privileges; approval, hashes, timeouts and
  process cleanup do not make untrusted code safe.
