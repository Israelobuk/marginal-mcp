# C++ preflight failure evidence

These are unmodified owner-provided outputs from the two actual MCP runner attempts against approved manifest `c72e28ffae69890dde38762793035df26c5245b570e42a2585b1c43f95f652c6`.

Both attempts completed workload and candidate discovery, then failed the runner's incorrect assumption that workload-level objectives must equal the session objectives. The manifest has no workload-level objective declaration; the four approved optimization objectives are supplied when the session is created. Neither attempt created a session or executed a candidate (`candidate_execution_started` is false; there are no experiment records). They must remain classified as failed preflight attempts, not as C++ workload results.

| File | SHA-256 | Recorded outcome |
|---|---|---|
| `preflight.json` | `2e888a35b631bf538a21c795534e008f42cfc3cf0c876c4224c32a3acae08483` | `Actual MCP objective policy differs from the four approved objectives`; no session |
| `study.json` | `0c9aeedb5998b521b9bbbf0642069486ec982f6cc7d471262fbe1f2208d66642` | Same preflight failure; no session |

The correction preserves workload-level declaration state, rejects explicit conflicts, checks the complete approved metric set, and reads the persisted session policy before any candidate registration or invocation. Regression tests cover both the realistic undeclared discovery response and the actual MCP discovery-to-session path.
