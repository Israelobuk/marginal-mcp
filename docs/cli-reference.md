# CLI reference

Marginal's command line is for local project setup, manifest preparation and host approval, diagnostics, and starting the stdio MCP server. Run `marginal <command> --help` for the installed version's argument details.

## Commands

| Command | Purpose |
| --- | --- |
| `marginal --version` | Print the installed package version. |
| `marginal init [--project-root PATH]` | Create `.marginal/config.toml` and `.marginal/workloads/` under an existing project directory. Refuses to replace an existing config. The generated config starts with no approved manifests. |
| `marginal prepare SPEC [--project-root PATH] [--output PATH]` | Validate a protocol-v1 JSON workload specification and write a canonical, still-unapproved manifest. Does not import or execute candidate code and does not grant approval. The output must be directly in the project root and an existing file is never replaced. |
| `marginal approve MANIFEST [--config PATH]` | Re-prepare the manifest, show its digest and verified files, check that it is inside a host-configured workspace root, then ask the host to type `APPROVE <workload_id>`. On success, appends a pin to the host config. |
| `marginal workloads [WORKLOAD_ID] [--config PATH]` | Print locally approved workload summaries as JSON; optionally select one workload ID. |
| `marginal doctor [--config PATH] [--mcp-config PATH]` | Check Python/dependencies, optional MCP config, host config, database directory, manifest and artifact fingerprints, and configured adapters. |
| `marginal serve [--config PATH]` | Start the local stdio MCP server using the selected host-owned config. |

`--config` defaults to `%APPDATA%\Marginal\config.toml` on Windows, `$XDG_CONFIG_HOME/marginal/config.toml` when that environment variable is set, or `~/.config/marginal/config.toml` on other systems. Relative paths inside TOML are resolved relative to the TOML file.

## Typical setup

```sh
marginal init --project-root /path/to/project
marginal prepare workload.spec.json --project-root /path/to/project
marginal approve /path/to/project/workload-id.manifest.json --config /path/to/host/config.toml
marginal doctor --config /path/to/host/config.toml
marginal serve --config /path/to/host/config.toml
```

Approval is a local host action. MCP requests cannot approve a workload or replace the host-owned policy. See [approval workflow](approval-workflow.md) and [workload authoring](workload-authoring.md) for the review steps and specification format.
