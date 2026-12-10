# Marginal workflow reference

## Inputs and approval

Ask for missing choices that materially affect results: approved workload, candidate references, baseline, objectives and units, constraints, and trial/runtime budget. `create_session` accepts a host-approved workload ID and a positive budget. `register_candidate` accepts only implementation IDs and configurations present in that pinned workload. Approval is host-owned; never use tool input to approve new artifacts.

## Evidence sequence

1. Create one session and register candidates, identifying one baseline.
2. Benchmark the baseline and each candidate using unique request IDs. Tool parameters can select only manifest-permitted seeds and repetition counts. Each attempt consumes durable budget, including failed or cancelled work.
3. Compare only completed evidence with matching workload, environment, split, and seed. Explain exclusions and uncertainty.
4. Optimize under the session objectives, constraints, and selection policy. Do not describe an estimated frontier as a validated winner.
5. Validate a selected candidate only on the manifest's independent holdout. A missing or non-independent holdout blocks validation; do not substitute optimization data.
6. Retrieve the final session state and report experiment IDs and the persisted budget snapshot.

## Failure handling

- `NOT_APPROVED`: stop execution and explain that host configuration or pinned artifacts need attention.
- `BUDGET_EXHAUSTED`: stop and report the remaining trial/runtime amounts from persisted state.
- `INCOMPATIBLE_EVIDENCE`: do not combine samples with different workload/environment/split/seed evidence.
- Cancellation: wait for the tool's terminal result and persisted charge before reporting cleanup complete.
- Missing server: state that Marginal is unavailable; do not fabricate a result.

Tool errors use stable bracketed domain codes where available. A failed tool call is not a benchmark result.
