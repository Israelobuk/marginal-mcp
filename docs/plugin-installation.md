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

Build a portable source archive with `uv run --locked python scripts/package_plugin.py --output dist/marginal-plugin-0.1.0.zip`. The archive contains the runtime, lockfile, skill, local marketplace entry, fixture artifacts and migration SQL. It does not contain the host-owned `${PLUGIN_DATA}/config.toml` or a local database. Extract it to a directory and register that directory as a local marketplace with `codex plugin marketplace add <extracted-directory>`.

For Codex desktop testing, the repository includes a local marketplace entry at `.agents/plugins/marketplace.json`. From the repository root, register the local source with `codex plugin marketplace add .`, restart Codex desktop, then install Marginal from the Plugins Directory. The marketplace makes the plugin available; it does not install or enable it automatically. Review the host-owned config before enabling the stdio server.

This stdio package requires a local desktop executor. It cannot run in ChatGPT web/mobile or a cloud agent. Public directory submission is not part of installation and local MCP submissions require platform eligibility and review. No submission or publication is implied.

## Invocation and support status

The MCP stdio transport exposes twelve tools, including read-only discovery of approved workloads and candidates before creating a session. The skill is explicitly invoked by the user; installing the plugin does not automatically start a benchmark. Adaptive proposals require the optional `adaptive` extra. The local plugin was installed from this repository's marketplace in Codex CLI 0.174.0-alpha.17 and invoked through its installed skill and MCP server. The client completed session creation, candidate registration, seeded benchmarks, comparison, explicit lexicographic optimization, independent holdout validation and final session retrieval.

The recorded session was `b0c0fa67-d345-4925-9fb0-7ee98c4f845a`. With seed 42, the native baseline measured 0.0033 ms (`03b03105-79b9-4c74-9933-8c45a57f4b46`) and the alternative measured 0.00615 ms (`1905b6e1-5152-428c-9f96-0339be5c446a`) for `function_latency_ms`; optimization selected the native baseline. Independent holdout validation passed at 0.00225 ms (`e2f5b5a8-28e1-4de0-b093-87721e4f987a`). Each measurement used eight samples, which is insufficient for reliable P95/P99 tail estimates. These are local acceptance-run observations, not general performance claims.

Codex CLI is the client surface tested above. ChatGPT web/mobile and Claude Code have not been tested. Do not infer successful compatibility with an untested client from schema validation alone.
