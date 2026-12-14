# Rust fresh-server persistence audit

The owner completed this audit on the Ubuntu host for existing session `5f8d33a1-e561-4931-b02b-352fb3020fab`. It performed no candidate execution and did not repeat the benchmark. It verified all 17 persisted experiment IDs and the recomputed recommendation across two fresh MCP server processes.

The fresh-process readback matched both experiment IDs and recommendation (`fresh_process_experiment_ids_match: true`, `fresh_process_recommendations_match: true`). The persisted recommendation has frontier candidates Python and Rust stable, `selected_candidate_id: null`, and validation pending. Its warning reports six experiments excluded because environment, seed, or split groups were incompatible. Those are the six second-block optimization experiments; they are not pooled with the first group. The raw export contains 17 experiments, 2,700 measurements, 90 aggregates, 17 results, one session, and six candidates.

| File | SHA-256 |
|---|---|
| `raw-database.json` | `f31c23c9aabc619df197b285a0eaf504f16d214ce39f35f09720060ca901c82b` |
| `session-audit.json` | `86132bfbd3f195ba01fa5c8015ac45959e8efb017e14ea3cc5198249998939db` |

These are copies of the owner-supplied files retained without edits. This closes the Rust fresh-server persistence gate; the empirical study itself was not rerun.
