# Host approval workflow

Marginal separates workload discovery and preparation from execution. The MCP client can request measurements only for workloads and implementations that the host has approved in its local configuration.

## Flow

1. **Discover** the workload and candidate references configured by the host. Discovery returns approved metadata and history; it does not execute a candidate.
2. **Prepare** a JSON workload specification with `marginal prepare`. This validates the manifest structure and referenced files, calculates SHA-256 hashes where omitted, and writes an unapproved manifest. Preparation does not import or run code.
3. **Review and approve on the host.** Inspect the manifest, artifacts, datasets, evaluator type, split policy, adapter, repetition bounds and host execution policy. Run `marginal approve <manifest> --config <host-config>` and type the exact confirmation token. The summary shows every artifact path and hash, the adapter, repetition settings and host backend limits. The Python backend runs as the current user and has no OS-level CPU or memory cap; the Docker backend reports its pinned image and CPU, memory, process and temporary-filesystem limits. Approval pins the manifest digest in the host TOML config.
4. **Diagnose** with `marginal doctor --config <host-config>`. Resolve missing files, changed fingerprints, unavailable adapters, or invalid configuration before starting the server.
5. **Benchmark through MCP.** The agent can create a session, register pinned candidates, benchmark on the approved optimization split, compare compatible evidence, optimize under explicit constraints, and validate on an independent holdout split.

Only approved candidates and manifest-permitted configurations are accepted by MCP tools. A changed manifest or candidate artifact needs a new manifest digest and a separate host approval. An already pinned workload ID cannot be silently re-pinned; use a new ID for changed content.

## Host configuration

The host-owned TOML config contains workspace roots, the local database path, and approved manifest pins. For example:

```toml
workspace_roots = ["/srv/marginal/workloads"]
database_path = "/var/lib/marginal/history.duckdb"

[[approved_manifests]]
id = "sort-v1"
path = "/srv/marginal/workloads/sort-v1.manifest.json"
sha256 = "<64 lowercase hexadecimal characters>"
```

Paths in this config are trusted host policy. Keep this config and database outside the portable plugin package. Do not put credentials in a workload manifest.

## What approval means

Approval binds an exact manifest and its candidate, data, and dependency contents by hash. At execution time, Marginal rechecks containment and fingerprints and uses the approved snapshot. Approval does not make arbitrary code safe. The local Python subprocess is not an operating-system sandbox; the operator must review the code and its dependencies and must not approve untrusted artifacts. The optional restricted Docker adapter is host-selected, requires a digest-pinned image and Linux, and still does not support arbitrary untrusted code. See [security](security.md).

The plugin and skill require explicit user invocation. Installing or enabling the plugin does not automatically authorize workload execution.
