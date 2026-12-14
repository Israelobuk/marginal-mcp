# M13 compiler and platform compatibility inventory

This inventory distinguishes product behavior, tests, and completed benchmark
execution. A passing integration fixture is not a cross-language performance
study. The M13 C, Rust, and C++ sorting measurements were executed only on the
owner-approved Ubuntu 24.04.5 LTS environment under WSL 2, x86_64.

## Platform matrix

| Runtime or adapter | Linux x86_64 | Ubuntu under WSL 2 | Windows native | Evidence and limits |
|---|---|---|---|---|
| Python host and Python candidates | Supported; MCP/CLI integration is exercised in Linux CI | Supported and used for all three approved M13 studies | Supported for the Python host; Windows CI runs the MCP suite | Project requires CPython `>=3.12,<3.13`. Approved study host was CPython 3.12.3. CI selects Python 3.12 but does not pin its patch release. |
| NumPy candidates | Supported when the approved Python environment has the pinned NumPy dependency | Used in all three approved M13 sorting studies | No M13 NumPy sorting study was executed on Windows; package/platform compatibility is not evidence of that workload's measured behavior | Project dependency is `numpy`; approved C sorting manifest pins `numpy==2.5.5`. M13 actual measurements are Linux/WSL only. |
| C adapter | Supported on `sys.platform == "linux"`; actual MCP compilation and execution is tested | Supported; approved C sorting study ran here | Explicitly unsupported; live MCP integration asserts `UNSUPPORTED_PLATFORM` | Adapter accepts compiler IDs `cc`, `gcc`, `clang`; exact executable bytes and first version line are checked. Current C study used GCC 13.3.0. |
| C++ adapter | Supported on Linux; real MCP compilation, provenance, and build-failure integration fixture is gated to Linux | Supported; approved C++ sorting study ran here | Explicitly unsupported; adapter code rejects non-Linux. The C++ MCP execution test is skipped on Windows, so no Windows-native execution is claimed. | Adapter accepts `g++`; it validates resolved path, executable SHA-256, exact `--version` line, `-dumpmachine` target triple, architecture, and OS. The approved study used G++ 13.3.0. |
| Rust adapter | Supported on Linux; real MCP build/run/failure/timeout fixtures are gated to Linux | Supported; approved Rust sorting study ran here | Explicitly unsupported; adapter code rejects non-Linux. Rust MCP execution is skipped on Windows; no Windows-native execution is claimed. | Adapter requires the canonical executable named `rustc`, checks path, SHA-256, exact version, and `rustc -vV` host triple. The approved study used Rust 1.100.1. |

WSL 2 presents Linux userland and `sys.platform == "linux"`; the native
adapters are Linux adapters running inside Ubuntu, not Windows-native compiler
support. Only x86_64 has actual approved M13 study evidence. ARM/AArch64,
32-bit, macOS, WSL 1, other Linux distributions, and cross-compilation are
untested. Windows CI validates the Python server and unsupported native paths;
it does not run the approved C, C++, or Rust workloads natively.

## Approved M13 toolchains and build contract

| Language | Approved compiler | Target / architecture | Candidate build flags | Extra adapter flags | Dependency / ABI |
|---|---|---|---|---|---|
| Python | CPython 3.12.3 on the study host; app supports `>=3.12,<3.13` | `x86_64` Linux in the studies | None | None | Python and approved Python dependencies; Python worker protocol v1. |
| NumPy | Same CPython; approved workload pins `numpy==2.5.5` | `x86_64` Linux in the studies | None | None | NumPy; same Python worker protocol v1. |
| C | `/usr/bin/x86_64-linux-gnu-gcc-13`, GCC 13.3.0, SHA-256 `d32b775cee11c3940d0ae8ca0cac87a0ff7d0506792b036100172134e8c0337c` | Reported target `x86_64-linux-gnu`, architecture `x86_64`, Linux | `-std=c11 -O2 -Wall -Wextra` | Adapter adds `-fPIC -shared` and approved include root | No external build dependency; libc `qsort`; fixed protocol-v1 C ABI. The C adapter checks architecture/OS plus executable digest and exact version; it does not independently query the C compiler target triple. |
| C++ | `/usr/bin/x86_64-linux-gnu-g++-13`, G++ 13.3.0, SHA-256 `ad9c7cecc1abde5f9da20189dad25b53bf0ff1c6abd7cfed5545455bbd7b1fc7` | `x86_64-linux-gnu`, architecture `x86_64`, Linux | `-std=c++20 -O2 -Wall -Wextra` | Adapter adds `-fPIC -shared` | System C++ runtime and libc `qsort`; no package manager/build scripts; same protocol-v1 C ABI. This candidate calls C `qsort`, not `std::sort`. |
| Rust | Owner-pinned executable at the canonical `stable-x86_64-unknown-linux-gnu` toolchain path, Rust 1.100.1, SHA-256 `4b5fa0c9e8728ad557ac46724cfeee63b8e5849dd3c3e93f9f21ff32967730df` | `x86_64-unknown-linux-gnu`, architecture `x86_64`, Linux | `--edition=2021 -Copt-level=2 -Cpanic=abort --target=x86_64-unknown-linux-gnu --crate-type=cdylib` | None | Rust standard library only; Cargo and build scripts are not invoked; same protocol-v1 C ABI. The Rustup proxy is not accepted as the compiler. |

For C++, Rust, and the approved C study, the compiler build configuration,
source/dependency content, and resulting library digest are recorded in build
provenance. Native compilation is Linux-only, host-approved, and does not
install dependencies. The C++ and Rust adapters execute exact pinned compiler
paths. C resolves its approved compiler identifier through the controlled host
PATH, then verifies the resolved executable hash/version and records its path.
The adapter permits only its fixed language-specific flag allowlist; version
numbers are pinned per approved manifest rather than hard-coded as a global
compiler-version allowlist. Missing or changed tools fail closed.

The M13 compiler versions above are approved evidence pins, not a claim that
every listed version is preinstalled or tested on every Linux distribution.
Linux CI's temporary compiler fixtures test adapter integration against the
runner image's available compilers; they do not replace the owner-approved
compiler pins or study results. Docker remains a separate, host-selected
Python execution backend and does not provide a native compiler sandbox.

## Evidence classification

- **Actual study execution:** C, Rust, and C++ each ran through actual Marginal
  MCP in the owner's Ubuntu 24.04.5 WSL 2 x86_64 environment, with separate
  approved manifests and preserved evidence. Python and NumPy were candidate
  implementations in each study.
- **Actual integration execution:** Linux CI and Linux-gated tests compile and
  invoke temporary C/C++/Rust fixtures through stdio MCP. These establish
  adapter integration and error handling only, not workload performance.
- **Windows:** Windows CI runs Python MCP/CLI tests and checks the unsupported
  native behavior; C's integration test asserts the platform error. C++/Rust
  native-MCP integration tests are skipped on Windows and their adapter error
  paths are unit-tested with a simulated platform. There is no Windows-native
  C/C++/Rust benchmark or execution claim.
- **Toolchain fingerprinting:** C checks digest/version; C++ checks resolved
  path/digest/version/target triple; Rust additionally requires the canonical
  `rustc` executable and checks its host triple. All three persist build
  provenance and verify the built artifact before invocation.

## Current limits

This is a compatibility inventory of implemented and observed paths, not a
cross-platform support promise. Compiler versions on other platforms, target
triples, architectures, libc/runtime combinations, and dependency combinations
remain untested. Adding a platform or compiler requires a separately approved
artifact and actual MCP integration evidence. No C++ result establishes
idiomatic C++ sorting performance.
