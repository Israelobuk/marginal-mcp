# M13 Rust sorting approval packet

Workload: `m13-int64-sorting-rust-v1`
Status: **draft; not host-approved and not executed**
Draft spec: [`manifest-rust-draft.json`](manifest-rust-draft.json)

This is a new workload ID and separate approval packet. It does not change or
replace the approved C workload, Linux host configuration, Windows approvals,
or existing manifest content. The owner must review and separately approve the
final prepared manifest before Rust candidates can compile or run.

## Candidate artifacts and behavior

| Candidate | Source | SHA-256 | Configuration |
| --- | --- | --- | --- |
| Python baseline | `python_sort.py` | `8aa29aef049dd84d14a8e4849042a22260a88f77066df3a5b2d6fe782af9024c` | `{}` |
| Rust stable sort | `rust_sort.rs` | `6c3cee8bcb2d336382e4c665a4c50d59fc9967942bdd194ddab40a06e005a9f35` | `{"stable":true}` selects `slice::sort()` |
| Rust unstable sort | `rust_sort.rs` | `6c3cee8bcb2d336382e4c665a4c50d59fc9967942bdd194ddab40a06e005a9f35` | `{"stable":false}` selects `slice::sort_unstable()` |
| Incorrect control | `incorrect_reverse.py` | `db53150bf3c9a9bf097542919a78f58159f69613912ba2efb40d978772119b6a` | `{}` |

The Rust source uses only the standard library. It parses signed 64-bit JSON
integer arrays with range checks, sorts them, and serializes a JSON array inside
the existing `marginal_setup`, `marginal_run`, and `marginal_teardown` ABI. Both
implementations share one reviewed source and differ only in an enumerated
host-approved configuration value. The input/output remain protocol-v1 JSON
bytes; correctness remains host-evaluated. Rust is compiled to a `cdylib` and
loaded by the existing bounded native worker.

The workload reuses the existing independently seeded 15-case optimization
and 15-case holdout datasets. Its manifest default is 15 repetitions, so both
splits request all three sizes, all five families, and signed-int64 boundaries.
The Python baseline has already been approved for the separate C workload; it
must still be reviewed as part of this separate workload approval.

## Exact Rust compiler pin required

The current Codex host receives `Wsl/E_ACCESSDENIED` for `wsl.exe` list and
Ubuntu invocations. No Rust toolchain path, exact `rustc --version` line,
binary hash, host target triple, or actual Linux build has been captured here.
The draft contains explicit unresolved markers for these values and must not
be approved or executed. No Rust compiler was installed or substituted.

On the intended Ubuntu host, first choose an already installed concrete
`rustc` executable (avoid a mutable `rustup` shim if its resolved executable
does not identify the pinned toolchain), then collect:

```bash
RUSTC="$(readlink -f "$(command -v rustc)")"
printf 'compiler_path=%s\n' "$RUSTC"
"$RUSTC" --version
"$RUSTC" -vV
sha256sum "$RUSTC"
uname -m
```

Review that `host:` from `rustc -vV` matches the intended native build target,
and that the executable is the exact compiler the host will use. Replace each
compiler marker in `manifest-rust-draft.json` with that path, exact first
version line, SHA-256, and target triple; keep `x86_64`/`linux` only if the host
confirms those values. The adapter additionally resolves `rustc` through the
controlled PATH and checks that its real path, file hash, first version line,
and compiler host triple all match the approved manifest before compiling.

## Build and measurement policy

- Compiler identifier: `rustc`
- Output: `candidate.so`, Rust crate type `cdylib`
- Flags: `--edition=2021 -Copt-level=2 -Cpanic=abort`
- Additional fixed argument: `--target=<approved rustc host triple>`
- Platform: Linux only; target architecture and compiler target are pinned
- Build time is recorded separately, excluded from function latency, and
  included in experiment runtime accounting
- Function latency is the complete native ABI call, including Rust JSON
  parsing, sorting, and JSON output serialization; it is not isolated sort time
- Process latency includes worker protocol, IPC, and request/response handling
- CPU seconds and peak RSS are sampled process-tree observations, not limits
- Python, both Rust implementations, and the negative control use the same
  shared correctness, metrics, comparison, optimization, Pareto and holdout
  engine; no Rust-specific optimizer is introduced

After compiler fields are pinned, prepare a **new** manifest at the workload
directory, inspect every source/data/config/compiler hash, and provide that
final digest to the owner for separate explicit approval:

```bash
uv run --locked marginal prepare \
  benchmarks/algorithms/m13_sorting/manifest-rust-draft.json \
  --project-root benchmarks/algorithms/m13_sorting \
  --output benchmarks/algorithms/m13_sorting/m13-int64-sorting-rust-v1.manifest.json
uv run --locked marginal approve \
  benchmarks/algorithms/m13_sorting/m13-int64-sorting-rust-v1.manifest.json \
  --config "$HOME/.config/marginal/config.toml"
uv run --locked marginal doctor --config "$HOME/.config/marginal/config.toml"
```

Approval is an owner action. Review the complete artifact and toolchain packet,
the final manifest digest and exact permission boundary, then enter the
workload-specific confirmation token. The approval becomes valid only on that
host and does not authorize Rust artifacts on Windows or any other machine.
After approval, test the Rust adapter through the actual MCP server, verify
build provenance and correctness on both splits, and pass the empirical and
reliability gates before preparing C++.
