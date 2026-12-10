"""Command-line interface for Marginal."""

from __future__ import annotations

import argparse
import os
from importlib.metadata import version
from pathlib import Path


def default_config_path() -> Path:
    """Return the per-user configuration path for the current platform."""
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
        return base / "Marginal" / "config.toml"
    base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "marginal" / "config.toml"


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="marginal", description="Local-first benchmarking and optimization."
    )
    parser.add_argument(
        "--version", action="version", version=f"%(prog)s {version('marginal-mcp')}"
    )
    commands = parser.add_subparsers(dest="command")
    serve = commands.add_parser("serve", help="Run the local stdio MCP server.")
    serve.add_argument(
        "--config",
        type=Path,
        default=default_config_path(),
        help="host-owned TOML config (default: %(default)s)",
    )
    return parser


def main() -> None:
    args = _parser().parse_args()
    if args.command == "serve":
        from marginal.server import create_server

        create_server(args.config).run(transport="stdio")
        return
    _parser().print_help()


if __name__ == "__main__":
    main()
