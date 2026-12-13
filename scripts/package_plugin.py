"""Build a portable local Marginal plugin archive without host data or secrets."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
PACKAGE_PATHS = (
    Path(".agents/plugins/marketplace.json"),
    Path("plugin.json"),
    Path("mcp.json"),
    Path("pyproject.toml"),
    Path("uv.lock"),
    Path("LICENSE"),
    Path("README.md"),
    Path("PLAN.md"),
    Path("configs/example.toml"),
    Path("docs/benchmarking.md"),
    Path("docs/mcp-api.md"),
    Path("docs/plugin-installation.md"),
    Path("docs/results.md"),
    Path("docs/security.md"),
    Path("skills/marginal"),
    Path("src/marginal"),
    Path("src/marginal_evaluation"),
    Path("benchmarks"),
)
EXCLUDED_PARTS = {"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"}
EXCLUDED_SUFFIXES = {".pyc", ".duckdb", ".wal"}


def _files() -> list[Path]:
    selected: set[Path] = set()
    for relative in PACKAGE_PATHS:
        source = ROOT / relative
        if not source.exists():
            raise FileNotFoundError(f"plugin distribution input is missing: {relative}")
        paths = (source,) if source.is_file() else source.rglob("*")
        for path in paths:
            if not path.is_file() or any(part in EXCLUDED_PARTS for part in path.parts):
                continue
            if path.suffix in EXCLUDED_SUFFIXES or path.name.endswith(
                ".duckdb.owner.lock"
            ):
                continue
            resolved = path.resolve()
            if not resolved.is_relative_to(ROOT):
                raise ValueError(
                    f"plugin distribution input escapes repository: {path}"
                )
            selected.add(path)
    return sorted(selected, key=lambda path: path.relative_to(ROOT).as_posix())


def build(output: Path) -> Path:
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "w", compression=ZIP_DEFLATED) as archive:
        for path in _files():
            archive.write(path, path.relative_to(ROOT).as_posix())
    with ZipFile(output, "r") as archive:
        bad_member = archive.testzip()
    if bad_member is None:
        return output
    output.unlink(missing_ok=True)
    raise OSError("plugin archive failed its CRC check")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--output",
        type=Path,
        help="destination zip (defaults to dist/marginal-plugin-<version>.zip)",
    )
    args = parser.parse_args()
    manifest = json.loads((ROOT / "plugin.json").read_text(encoding="utf-8"))
    destination = (
        args.output or ROOT / "dist" / f"marginal-plugin-{manifest['version']}.zip"
    )
    print(build(destination.resolve()))


if __name__ == "__main__":
    main()
