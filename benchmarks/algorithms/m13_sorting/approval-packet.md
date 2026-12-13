# M13 sorting approval packet (draft; not approved)

Workload: `m13-int64-sorting-v1`

Status: **human approval blocked pending a Linux host-toolchain capture**
Prepared manifest SHA-256 (with explicit compiler placeholders):
`ea8e9da8cd55bf7de71e93c09c8d6166180a5ff4fc00165383404eb17e5f92ab`

The fingerprint above identifies this unapproved draft only. It must be replaced
after the compiler path, SHA-256, version, target architecture and OS are
captured on the Linux host. The manifest then needs to be prepared again; do not
pin this provisional digest.

## Reviewed candidate artifacts

| Candidate | Source | SHA-256 | Execution permissions |
| --- | --- | --- | --- |
| Python baseline | `python_sort.py` | `8aa29aef049dd84d14a8e4849042a22260a88f77066df3a5b2d6fe782af9024c` | Read only; loaded by Marginal's Python worker |
| NumPy alternative | `numpy_sort.py` | `183be73ed0f6efb565a124ee0095ba525254cb3e7efeccac4c2a123284f42067` | Read only; loaded by Marginal's Python worker |
| C candidate | `sort.c` | `0bbd5a7be46a2e0565f66f7a907d199289f169dd4470fd1c57961129e14e7f4c` | Read only; compiled by Marginal, then loaded in its native worker |
| Incorrect control | `incorrect_reverse.py` | `db53150bf3c9a9bf097542919a78f58159f69613912ba2efb40d978772119b6a` | Read only; loaded by Marginal's Python worker |

Dependency file: `requirements.txt`, SHA-256
`8532953aa6cef3597602c2a8763b6eeb59c3cc9034eaf19185bc58a6d72090ae`;
contains `numpy==2.5.5`. The C candidate uses no external library or build
dependency.

## Workload artifacts

| Artifact | SHA-256 | Bytes | Contents |
| --- | --- | ---: | --- |
| `optimization.json` | `11912d21b6281d1505ea88074cbc2d217d3d4095fda3ede7596dd6c82e97d125` | 6,644,610 | 15 cases; seed 20261213 |
| `holdout.json` | `9712fec6590b69ff5e5cbe60d06100d7aaab3b0e3c9d637f38475e3700153744` | 6,643,365 | 15 independent cases; seed 20261214 |

Each split covers sizes 32, 4,096 and 65,536, with five input families per
size. The exact evaluator compares against the expected ascending int64 list.
The largest JSON output remains below the shared 16 MiB protocol-frame limit.

## C build pin

- Compiler identifier: `cc`
- Resolved compiler executable path: **not captured; WSL returned access denied**
- Compiler executable SHA-256: **not captured**
- Exact first `cc --version` line: **not captured**
- Build flags: `-std=c11 -O2 -Wall -Wextra`; the adapter adds `-fPIC -shared`
- Target architecture: **not captured** (`uname -m` and `cc -dumpmachine` required)
- Operating system: Linux (distribution/version still to capture from the selected WSL distribution)
- Source and manifest: Linux-local checkout required for the final approval

The C candidate uses a signed int64 parser and comparison without subtractive
overflow. Compiler output, compilation time, build artifact hash, and resulting
library integrity must be retained by the adapter. Source and dependencies must
remain readable by the host account and need no execute bit. The worker and
compiler processes run with the host account's ordinary permissions; this is a
trusted-host facility, not an OS sandbox.

## Measurement boundaries

- `function_latency_ms`: candidate algorithm invocation inside the worker;
  excludes compilation, process launch, protocol serialization, and worker
  initialization.
- `process_latency_ms`: request/response round trip, including protocol and
  worker handling; it does not include compilation in the adapter's process
  timer.
- C build duration and provenance: captured separately and charged to
  experimental runtime accounting by Marginal.
- Throughput: item count divided by the matching latency boundary, as separately
  reported by the shared profiler.
- CPU time and peak RSS: sampled worker-process observations, not hard limits.
- Correctness: exact comparison on optimization cases and a separate exact
  holdout validation after selection.

## Owner commands

See [the workload README](README.md) for WSL availability checks and the exact
host approval commands. The prepared manifest must be regenerated after the
actual Linux compiler fields replace the placeholders. Then review the new
manifest digest and every artifact hash in `marginal approve`. Do not reuse the
Windows host database or configuration, and do not treat the temporary C MCP
integration fixture as approval.
