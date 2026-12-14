# M13 C++ sorting evidence bundle

Owner-exported evidence from the successful, host-approved study. Original export bytes are retained unchanged under `original/`; the audit script writes derived results only.

- Session: `fad5a4d9-fa65-4250-b789-cbafe0afc97c`
- Workload: `m13-int64-sorting-cpp-v1`
- Approved manifest SHA-256: `c72e28ffae69890dde38762793035df26c5245b570e42a2585b1c43f95f652c6`
- Study totals: 20 experiments (14 optimization attempts, six holdouts), 3,240 measurements, 108 aggregates; two incorrect-control attempts failed correctness.
- Same-server and fresh-server readbacks matched all experiment IDs and the persisted recommendation.
- All six valid candidates passed exact correctness and holdout. Three distinct signed-int64 boundary inputs overlap optimization, leaving 24 disjoint holdout inputs per candidate.
- The seed-specific four-objective frontiers and all metric medians/paired intervals are in [independent-analysis.md](independent-analysis.md).
- `cpp-qsort` calls C `qsort` inside the native ABI; it is not a measurement of idiomatic `std::sort`.
- Artifact digests are retained from build provenance, but binary files were not exported for independent digest rehashing.
- The two earlier failed C++ preflight attempts remain preserved at `../m13-cpp-sorting-2026-12-13/failed-attempts/`; they are engineering failures, not study executions.

## Reproduction

From the repository root, run:

```powershell
.venv\Scripts\python.exe docs/evidence/m13-cpp-sorting-2026-12-14/reproduce.py
```

The script validates raw counts, IDs, objectives, scopes, correctness, case coverage/overlap, medians, throughput, paired exploratory intervals, provenance pins, optimizer cohorts, Pareto results, budgets, and fresh-server consistency. It writes `audit.json` and regenerates `independent-analysis.md`.

## Original file integrity

| File | Bytes | SHA-256 |
|---|---:|---|
| `original/preflight.json` | 25250765 | `4d5c66abd845efefbd607f2b42993ba68355eab9a0b0de64ff6cddfd5923dadb` |
| `original/study.json` | 25660628 | `d57e83c3ce1a5e6bd306e8f0c7fa1e5d68ec6a3958459b567341292afb17f572` |
| `original/raw-database.json` | 1327400 | `726fc2d2bd999eb877eaa8220c76fb81e8a6a75a90b84ad216e040f2046e985e` |

## Final verification status

The audited branch head `9e7affc8611dde7d478b50ea9b91a4c352412023` passed GitHub Actions push run #169 and PR run #170 on Ubuntu and Windows; these historical runs do not verify later commits. The compiler/platform inventory and protocol boundary/error matrix are now recorded. Local Windows verification passed: 395 tests, 8 skipped, 75% combined coverage; Ruff check/format, strict mypy for 52 source files, source/wheel build, and installed-wheel smoke also passed. Local follow-up commits `5b52432` and `6051a2082b355841d20a6855d4130293f965158f` are not yet on GitHub because `git push` could not resolve `github.com`; CI on the current head is pending. M13 remains open until Ubuntu and Windows CI pass on the final branch head.

## Limits

The evidence describes one Ubuntu 24.04.5 / WSL2 host and one pinned workload. Paired intervals are exploratory and unadjusted; optimization seeds reuse the same case inputs and were not pooled. No reliable tail-latency quantiles or language-causal claims are made. CPU and RSS are sampled observations, not hard caps. Function latency includes JSON parsing, native allocation, sorting, and serialization inside the ABI. Compilation is excluded from invocation latency but included in charged runtime.
