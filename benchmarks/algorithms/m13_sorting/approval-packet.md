# M13 int64 sorting approval record

Workload: `m13-int64-sorting-v1`
Status: **host-approved on the owner's Linux configuration and executed through
the actual Marginal MCP server**
Approved Linux manifest SHA-256:
`f7272a3f34d0c12fba59815e314bcf7c650da7a9ebc39c43d7a44bcdab0eb39d`

This packet records the Linux approval and completed C study. The Windows
provisional manifest and existing Windows approvals were not changed. The
Linux host retains its approval in
`/home/isobu/.config/marginal/config.toml`; the owner-run session recorded the
same host configuration hash before and after the study.

## Host and toolchain approved

- Ubuntu 24.04.5 LTS under WSL 2; Linux kernel 6.18.33.2-microsoft-standard-WSL2
- x86_64, CPython 3.12.3
- Compiler identifier `cc`, resolved executable
  `/usr/bin/x86_64-linux-gnu-gcc-13`
- Exact compiler version line:
  `x86_64-linux-gnu-gcc-13 (Ubuntu 13.3.0-6ubuntu2~24.04.2) 13.3.0`
- Compiler executable SHA-256:
  `d32b775cee11c3940d0ae8ca0cac87a0ff7d0506792b036100172134e8c0337c`
- Compiler target `x86_64-linux-gnu`; adapter target architecture `x86_64`
- OS `linux`; flags `-std=c11 -O2 -Wall -Wextra`; adapter adds `-fPIC -shared`

The owner reported `marginal doctor` passed all diagnostics and the approved
workload listed four candidates. Actual MCP discovery returned `c-native` and a
matching compiler fingerprint before execution. CLI `marginal workloads`
reports the manifest-level Python backend; it does not establish which
per-candidate native adapters the MCP server can invoke.

## Approved artifacts

| Candidate | Source and SHA-256 | Approval/execution |
| --- | --- | --- |
| Python baseline | `python_sort.py` — `8aa29aef049dd84d14a8e4849042a22260a88f77066df3a5b2d6fe782af9024c` | Approved; exact Python evaluator passed |
| NumPy | `numpy_sort.py` — `183be73ed0f6efb565a124ee0095ba525254cb3e7efeccac4c2a123284f42067` | Approved; exact evaluator passed |
| C qsort | `sort.c` — `0bbd5a7be46a2e0565f66f7a907d199289f169dd4470fd1c57961129e14e7f4c` | Approved; compiler-built ABI library executed and exact evaluator passed |
| Incorrect control | `incorrect_reverse.py` — `db53150bf3c9a9bf097542919a78f58159f69613912ba2efb40d978772119b6a` | Approved negative control; correctly failed exact evaluation |

Dependency file `requirements.txt` has SHA-256
`8532953aa6cef3597602c2a8763b6eeb59c3cc9034eaf19185bc58a6d72090ae` and pins
`numpy==2.5.5`. The C source has no external build dependency. Optimization
and holdout data hashes are recorded in the manifest and the retained evidence
bundle at [`docs/evidence/m13-sorting-2026-12-13`](../../../docs/evidence/m13-sorting-2026-12-13/README.md).

## Measurement and evidence status

Function latency for C is the time spent inside the `marginal_run` ABI call. It
includes parsing the JSON int64 array, qsort, and serializing the sorted JSON
result. It is not isolated qsort time. Process latency includes the surrounding
JSONL request/response, IPC, and worker handling. Compilation is timed
separately, excluded from function latency, and included in charged experiment
runtime. CPU seconds and peak RSS are sampled process-tree observations, not
enforced limits. Throughput is derived from pinned work-unit counts divided by
the corresponding raw latency and is not one of the four optimization
objectives.

The actual MCP session retained seven experiment IDs and 414 raw measurements:
three correct 15-case optimization experiments, one 15-attempt failed
correctness control, and three independent holdouts of eight cases each. Raw
database values independently reproduce the persisted four-objective frontier
of Python, NumPy, and C. The selected candidate is null because there is no
unique point-estimate winner. There are no explicit resource constraints; the
three correct candidates are feasible under the correctness gate. See the
retained evidence README for full IDs, measurements, intervals, Pareto vectors,
coverage, and the audit script.

Holdouts cover all three sizes and four input families but do not include the
`int64-boundaries` family. All observed holdout cases passed; independent
boundary-case validation remains unobserved. Relative latency intervals use
five paired cases per size and are exploratory. The source interval export did
not record its bootstrap seed; the retained independent reproduction records a
seeded rerun and preserves both sets of intervals.

## Native trust boundary

Source and dependencies are staged from immutable host-approved snapshots.
Compiler identity, exact version, executable hash, flags, architecture, OS,
configuration digest, build duration, and resulting library hash were retained
in both C experiments. Native code runs with the host account's permissions in
a Marginal-managed worker process. This is not an OS sandbox: native code can
access the host filesystem/network, corrupt its worker, or consume resources.
