# M13 int64 sorting workload draft

This is the first M13 empirical workload slice. It is a new workload ID and does
not alter the approved M11 sorting manifest, its candidates, or its datasets.
The candidate contract sorts JSON arrays of signed int64 values and returns an
exactly equal ascending array.

## Workload design

- Candidates: Python `sorted`, NumPy `int64` sort, C `qsort`, and a descending
  negative control.
- Sizes: 32, 4,096, and 65,536 items.
- Families at each size: independently seeded random int64 values, dense
  duplicates, already-sorted values, reverse-sorted values, and repeated
  `INT64_MIN`/`INT64_MAX` boundary values.
- Optimization seed: 20261213. Independent holdout seed: 20261214.
- Evaluator: exact output equality. Every case includes the expected sorted
  value and item count for throughput normalization.
- Dependencies: NumPy is pinned in `requirements.txt`; the C candidate uses only
  the standard C library.
- Measurement: adapter function latency covers the candidate invocation.
  Process latency includes protocol serialization and worker request handling.
  C compilation/build time is recorded separately and charged under the host's
  experimental runtime budget. Worker initialization/setup is outside function
  latency. CPU and peak RSS are sampled observations, not enforced limits.
- Execution permissions: source, data, manifest, and dependency files need only
  be readable by the Marginal host process. Do not mark source files executable.
  Marginal compiles C with its fixed argument-vector command and loads the
  resulting library in its managed worker process.

The data files are generated deterministically by `generate_data.py`. Python and
NumPy can represent all cases; C parses signed decimal integers into `int64_t`
and rejects range errors rather than subtracting values in its comparator.

## Approval packet status

The candidate and workload files are reviewable, but this packet is **not ready
for host approval** until a Linux host is available to capture the actual
compiler executable path, SHA-256, exact version line, target architecture and
OS, then replace the explicit `OWNER_LINUX_*_REQUIRED` fields in
`manifest-draft.json`. Those values cannot be inferred from CI or from the
Windows host. The manifest and its fingerprint must then be regenerated. Do not
run `marginal approve` or execute this draft in the MCP before the owner reviews
that completed packet.

The current Windows host reports WSL access denied, and its Docker Linux engine
is stopped. Check an existing WSL installation first from PowerShell:

```powershell
wsl.exe --status
wsl.exe --list --verbose
```

Microsoft documents WSL 2 for Windows 10 build 19041 or later, or Windows 11.
Installing or enabling WSL requires an administrator PowerShell, hardware
virtualization enabled in firmware, and a restart. If WSL is absent, an
administrator can install the Ubuntu 24.04 distribution with:

```powershell
wsl.exe --install --distribution Ubuntu-24.04
```

The installation may require Windows optional components, hardware
virtualization enabled in firmware, administrator rights, and a restart. The
owner should complete any required enablement or installation; no system setting
or toolchain is changed by this repository workflow.

If an administrator must enable the Windows features manually, these commands
require an elevated PowerShell and a restart between enablement and distro
installation:

```powershell
dism.exe /online /enable-feature /featurename:Microsoft-Windows-Subsystem-Linux /all /norestart
dism.exe /online /enable-feature /featurename:VirtualMachinePlatform /all /norestart
Restart-Computer
wsl.exe --install --distribution Ubuntu-24.04
```

Inside Ubuntu, only if inventory shows the packages are missing and the owner
chooses to install them, use:

```bash
sudo apt-get update
sudo apt-get install --yes build-essential python3.12 python3.12-venv
```

`build-essential` supplies GCC and C++; install Clang only if it is specifically
needed with `sudo apt-get install --yes clang`. If `uv` is missing and the owner
chooses to add it, the official user-level installer is:

```bash
curl -LsSf https://astral.sh/uv/install.sh | env UV_NO_MODIFY_PATH=1 sh
```

These are owner-run setup options, not commands executed by Marginal.

Inside an existing Ubuntu WSL distribution, first record and verify the native
environment:

```bash
uname -a
uname -m
cat /etc/os-release
for tool in cc gcc clang c++ g++ rustc cargo java python3.12 uv docker; do
  if command -v "$tool" >/dev/null 2>&1; then
    printf '%s: ' "$tool"
    command -v "$tool"
    "$tool" --version 2>&1 | head -n 1
  else
    printf '%s: unavailable\n' "$tool"
  fi
done
compiler="$(command -v cc || command -v gcc || command -v clang)"
test -n "$compiler" || { echo 'No supported C compiler found'; exit 1; }
compiler_path="$(readlink -f "$compiler")"
printf 'selected compiler: %s\nresolved compiler path: %s\n' "$compiler" "$compiler_path"
"$compiler_path" --version | head -n 1
sha256sum "$compiler_path"
"$compiler_path" -dumpmachine
docker version
```

Use the repository checkout on the Linux filesystem, not `/mnt/c`:

```bash
mkdir -p "$HOME/src"
cd "$HOME/src"
git clone https://github.com/Israelobuk/marginal-mcp.git
cd marginal-mcp
git fetch origin milestone/m13-multi-language-execution
git switch --track origin/milestone/m13-multi-language-execution
```

After this packet is complete and reviewed, use a Linux-local host config whose
`workspace_roots` contains
`$HOME/src/marginal-mcp/benchmarks/algorithms/m13_sorting` and whose database is
under `$HOME/.local/share/marginal`. Then run:

```bash
uv run --locked marginal prepare \
  benchmarks/algorithms/m13_sorting/manifest-draft.json \
  --project-root benchmarks/algorithms/m13_sorting \
  --output benchmarks/algorithms/m13_sorting/m13-int64-sorting-v1.manifest.json
uv run --locked marginal approve \
  benchmarks/algorithms/m13_sorting/m13-int64-sorting-v1.manifest.json \
  --config "$HOME/.config/marginal/config.toml"
uv run --locked marginal doctor --config "$HOME/.config/marginal/config.toml"
```

The approval command is an owner action: review the displayed artifact paths,
hashes, compiler pin, flags, target and permissions, then type the exact
confirmation token. It changes only the Linux host-owned config. Do not copy its
approval to Windows, substitute the temporary C integration fixture, or change
the database/configuration used by the existing Windows host.

## Separate Rust comparison

The Rust follow-up is a separate workload ID, `m13-int64-sorting-rust-v1`,
with the exact owner-supplied `rustc` path, version, host triple and executable
SHA-256 in [`rust-approval-packet.md`](rust-approval-packet.md). It includes
Python, NumPy, C qsort, stable and unstable Rust sorting, and the incorrect
control. New `optimization-rust.json` and `holdout-rust.json` files each contain
30 cases: the original 15 plus a second independently seeded cohort of 15,
including signed-int64 boundaries. The original C workload and its data files
are unchanged. The separate Rust manifest remains unapproved; follow its packet
for manifest preparation, owner approval, live-MCP preflight and execution.

## Completed C++ compatibility study

The owner-approved C++ workload `m13-int64-sorting-cpp-v1` has completed through
the actual Marginal MCP server. The exact manifest SHA-256 is
`c72e28ffae69890dde38762793035df26c5245b570e42a2585b1c43f95f652c6`; the
compiler is `/usr/bin/x86_64-linux-gnu-g++-13` 13.3.0 with SHA-256
`ad9c7cecc1abde5f9da20189dad25b53bf0ff1c6abd7cfed5545455bbd7b1fc7`.
The session persisted 20 experiments and 3,240 measurement rows. See the
[independent raw-data audit](../../../docs/evidence/m13-cpp-sorting-2026-12-14/README.md)
and [owner approval packet](cpp-approval-packet.md).

All six correct implementations passed holdout; incorrect-reverse failed
correctness. Six signed-int64 holdout entries repeat three optimization inputs,
so they remain correctness coverage and only the other 24 holdout inputs count
as disjoint generalization evidence. Optimization seed groups reuse pinned case
inputs and are analyzed separately. The candidate named `cpp-qsort` calls C's
`qsort` inside the C++ adapter; the study establishes C++ adapter compatibility,
not idiomatic `std::sort` performance. Function latency includes ABI JSON
parsing, allocation, sorting, and serialization. Paired intervals are
exploratory, and no statistically supported C++ advantage is claimed.

For the verified OS/compiler/architecture matrix and distinction between actual
approved studies and CI fixtures, see [the M13 compiler/platform inventory](../../../docs/compiler-platform-inventory.md).
The protocol failure/status behavior and corresponding regression coverage are
listed in [the MCP boundary/error matrix](../../../docs/protocol-boundary-matrix.md).

## M13 final verification

M13 is complete at its documented, owner-approved evidence scope. GitHub Actions
CI push run [#171](https://github.com/Israelobuk/marginal-mcp/actions/runs/49217674964)
passed on head `9cf1d0936745956470715b294840557181b162bb`. Ubuntu job
`151411788250` passed 403 tests with no skips; Windows job `151411788543` passed
399 tests with four platform-gated skips. Both jobs passed Ruff lint and format,
strict mypy, source and wheel builds, and installed-wheel smoke. Linux exercised
native MCP integration; Windows tested supported Python paths and explicit
unsupported native behavior. This does not establish Windows-native C, C++, or
Rust execution. PR #33 is open and unmerged for owner review. M8/M10 remain
deferred; M14 has not started.
