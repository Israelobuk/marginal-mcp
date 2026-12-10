# Local MCP and plugin installation

Marginal runs as a local stdio MCP server. Python 3.12 and `uv` must be installed on the same machine as the approved workloads. The server executes only host-approved, hash-pinned workload artifacts; a subprocess is not an operating-system sandbox. Review [the security model](security.md) before approving candidates.

## Run from a checkout

From the repository root, install the locked dependencies and confirm the command:

```sh
uv sync --locked --group dev
uv run marginal --version
uv run marginal serve --help
```

Copy `configs/example.toml` to a host-owned location and edit it. Set `workspace_roots` to the absolute directory containing approved workload artifacts, `database_path` to an absolute local database path, and the manifest `path` and SHA-256 pin to the approved manifest. The example pins `benchmarks/algorithms/manifest.json`; do not edit that manifest or its artifacts without regenerating and explicitly approving new hashes.

For the default configuration path, `marginal serve` reads `%APPDATA%\Marginal\config.toml` on Windows, `$XDG_CONFIG_HOME/marginal/config.toml` when `XDG_CONFIG_HOME` is set, or `~/.config/marginal/config.toml` otherwise. A caller may pass `--config <path>` to select a different host-owned file.

## Connect a local MCP client

Use the platform's MCP server configuration and adapt [the stdio example](../examples/mcp_config.json) to the local repository and host configuration paths. The command launches the installed project entry point, not an arbitrary script. Keep the host config and database outside the distributable plugin; do not place credentials in either manifest.

## Install the portable plugin package

The repository root contains the portable `plugin.json` and `mcp.json` manifests and the Marginal skill. The bundled local server uses `${PLUGIN_ROOT}` for the checkout/package and `${PLUGIN_DATA}/config.toml` for host-owned approval and storage settings. Before enabling it, create that config file with absolute paths to the approved workspace, manifest, and database. The user must install Python 3.12 and `uv`; plugin installation does not install Python or grant access to host files.

For Codex desktop testing, the repository includes a local marketplace entry at `.agents/plugins/marketplace.json`. From the repository root, register the local source with `codex plugin marketplace add .`, restart Codex desktop, then install Marginal from the Plugins Directory. The marketplace makes the plugin available; it does not install or enable it automatically. Review the host-owned config before enabling the stdio server.

This stdio package requires a local desktop executor. It cannot run in ChatGPT web/mobile or a cloud agent. Public directory submission is not part of installation and local MCP submissions require platform eligibility and review. No submission or publication is implied.

## Invocation and support status

The MCP stdio transport and all eight tools are covered by repository integration tests. The plugin packaging files and CLI entry point are validated in CI. A fresh invocation from an installed ChatGPT desktop plugin, Codex plugin, and Claude Code installation has not yet been exercised here; those client surfaces remain unverified until a clean install and actual tool-call trace are recorded. Do not infer successful plugin invocation from schema validation alone.
