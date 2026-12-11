"""Command-line interface for Marginal."""

from __future__ import annotations

import argparse
import json
import os
from collections.abc import Sequence
from importlib.metadata import version
from pathlib import Path

from marginal.commands import doctor, initialize_project, inspect_approved_workloads
from marginal.errors import DomainError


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
    initialize = commands.add_parser(
        "init", help="Initialize a project without replacing existing configuration."
    )
    initialize.add_argument("--project-root", type=Path, default=Path.cwd())

    prepare = commands.add_parser(
        "prepare", help="Prepare and validate an unapproved workload manifest."
    )
    prepare.add_argument("spec", type=Path, help="JSON workload specification")
    prepare.add_argument("--project-root", type=Path, default=Path.cwd())
    prepare.add_argument("--output", type=Path)

    approve = commands.add_parser(
        "approve", help="Review and host-approve a prepared workload."
    )
    approve.add_argument("manifest", type=Path)
    approve.add_argument("--config", type=Path, default=default_config_path())

    diagnose = commands.add_parser(
        "doctor", help="Diagnose configuration, artifacts, storage and adapters."
    )
    diagnose.add_argument("--config", type=Path, default=default_config_path())
    diagnose.add_argument("--mcp-config", type=Path)

    workloads = commands.add_parser(
        "workloads", help="List or inspect locally approved workloads."
    )
    workloads.add_argument("workload_id", nargs="?")
    workloads.add_argument("--config", type=Path, default=default_config_path())
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    if args.command == "serve":
        from marginal.server import create_server

        create_server(args.config).run(transport="stdio")
        return 0
    if args.command == "init":
        try:
            config, workloads = initialize_project(args.project_root)
        except (OSError, ValueError) as exc:
            print(f"marginal init: {exc}")
            return 1
        print(f"Initialized project config: {config}")
        print(f"Workload drafts: {workloads}")
        print(
            "New workloads remain unapproved until a host reviews them with `marginal approve`."
        )
        return 0
    if args.command == "prepare":
        return _prepare(args.spec, args.project_root, args.output)
    if args.command == "approve":
        return _approve(args.manifest, args.config)
    if args.command == "doctor":
        messages, status = doctor(args.config, args.mcp_config)
        print("\n".join(messages))
        return status
    if args.command == "workloads":
        try:
            available = inspect_approved_workloads(args.config)
        except (OSError, ValueError, TypeError) as exc:
            print(f"marginal workloads: {exc}")
            return 1
        if args.workload_id is not None:
            available = [
                item for item in available if item["workload_id"] == args.workload_id
            ]
            if not available:
                print("No approved workload matched that identifier.")
                return 1
        print(json.dumps(available, indent=2, sort_keys=True))
        return 0
    _parser().print_help()
    return 0


def _prepare(spec: Path, project_root: Path, output: Path | None) -> int:
    from marginal.preparation.manifest import prepare_manifest

    try:
        prepared = prepare_manifest(spec, project_root)
        destination = output or (
            project_root / f"{prepared.to_dict()['workload_id']}.manifest.json"
        )
        destination = destination.expanduser().resolve()
        if destination.parent != project_root.expanduser().resolve():
            raise ValueError(
                "prepared manifest must be saved in the project root so approved relative artifacts remain valid"
            )
        if destination.exists():
            raise FileExistsError("refusing to replace an existing prepared manifest")
        destination.write_bytes(prepared.to_json_bytes())
    except (OSError, ValueError, TypeError) as exc:
        print(f"marginal prepare: {exc}")
        return 1
    print(f"Prepared unapproved workload: {destination}")
    print(f"Manifest SHA-256: {prepared.manifest_sha256}")
    print(prepared.approval_summary())
    print("No code was executed and no approval was granted.")
    return 0


def _approve(manifest_path: Path, config_path: Path) -> int:
    from marginal.config import load_config
    from marginal.preparation.manifest import prepare_manifest

    try:
        config = config_path.expanduser().resolve()
        host_config = load_config(config)
        prepared = prepare_manifest(manifest_path, manifest_path.resolve().parent)
        manifest = prepared.to_dict()
        workload_id = manifest["workload_id"]
        for item in host_config.approved_manifests:
            if item.id == workload_id:
                raise ValueError(
                    "workload ID is already pinned; use a new ID for changed content"
                )
        manifest_path = manifest_path.expanduser().resolve(strict=True)
        roots = host_config.workspace_roots
        if not any(
            manifest_path == root or root in manifest_path.parents for root in roots
        ):
            raise ValueError(
                "prepared manifest is outside the host-configured workspace roots"
            )
        host_backend = host_config.execution_backend
        manifest_adapter = manifest.get("adapter", "python")
        if manifest_adapter != host_backend:
            raise ValueError(
                f"manifest adapter {manifest_adapter!r} does not match host backend {host_backend!r}"
            )
        docker = host_config.docker
    except (OSError, ValueError, TypeError, KeyError, DomainError) as exc:
        print(f"marginal approve: {exc}")
        return 1
    print(prepared.approval_summary())
    print(f"Host execution backend: {host_backend}")
    if host_backend == "python":
        print(
            "Host permissions: candidate Python runs as the current user; this is not an OS sandbox."
        )
    else:
        assert docker is not None
        print(
            "Host permissions: Docker runs with networking disabled, a read-only root filesystem, "
            "dropped capabilities and no-new-privileges."
        )
        print(
            "Host Docker limits: "
            f"image={docker.image}, cpus={docker.cpus}, "
            f"memory_bytes={docker.memory_bytes}, pids={docker.pids}, "
            f"tmpfs_bytes={docker.tmpfs_bytes}"
        )
    print(f"Manifest: {manifest_path}")
    print(f"Manifest SHA-256: {prepared.manifest_sha256}")
    print("Approval pins this exact content and host execution policy.")
    try:
        answer = input(f"Type APPROVE {workload_id} to grant host approval: ")
    except (EOFError, KeyboardInterrupt):
        print("Approval cancelled.")
        return 1
    if answer != f"APPROVE {workload_id}":
        print("Approval cancelled.")
        return 1
    with config.open("a", encoding="utf-8", newline="\n") as stream:
        stream.write(
            "\n[[approved_manifests]]\n"
            f"id = {json.dumps(workload_id)}\n"
            f"path = {json.dumps(str(manifest_path))}\n"
            f"sha256 = {json.dumps(prepared.manifest_sha256)}\n"
        )
    print("Host approval recorded. Re-run `marginal doctor` before serving.")
    return 0


if __name__ == "__main__":
    main()
