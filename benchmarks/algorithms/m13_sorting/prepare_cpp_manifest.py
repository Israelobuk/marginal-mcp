"""Pin the installed owner-host GCC C++ driver into a draft manifest (no build)."""

from __future__ import annotations

import hashlib
import json
import platform
import shutil
import subprocess
from pathlib import Path


def main() -> int:
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise SystemExit("C++ approval preparation requires Linux x86_64")
    found = shutil.which("g++")
    if found is None:
        raise SystemExit("g++ is not installed or is not on PATH")
    compiler = Path(found).resolve(strict=True)
    if not compiler.is_file() or not compiler.stat().st_mode & 0o111:
        raise SystemExit("g++ did not resolve to an executable compiler file")
    version_result = subprocess.run(
        [str(compiler), "--version"], capture_output=True, check=True, timeout=5
    )
    version = (version_result.stdout + version_result.stderr).decode().splitlines()[0]
    if "13.3.0" not in version:
        raise SystemExit(f"Expected GCC 13.3.0; found {version!r}")
    target = (
        subprocess.run(
            [str(compiler), "-dumpmachine"], capture_output=True, check=True, timeout=5
        )
        .stdout.decode()
        .strip()
    )
    if "x86_64" not in target or "linux" not in target:
        raise SystemExit(f"Expected an x86_64 Linux target; found {target!r}")
    digest = hashlib.sha256(compiler.read_bytes()).hexdigest()
    root = Path(__file__).resolve().parent
    draft = json.loads((root / "manifest-cpp-draft.json").read_text(encoding="utf-8"))
    build = draft["execution"]["cpp-qsort"]
    build.update(
        compiler_path=str(compiler),
        compiler_version=version,
        compiler_sha256=digest,
        target_triple=target,
        target_architecture=platform.machine(),
        operating_system="linux",
    )
    output = root / "manifest-cpp-generated.json"
    output.write_text(json.dumps(draft, indent=2) + "\n", encoding="utf-8")
    print(
        json.dumps(
            {
                "compiler_path": str(compiler),
                "compiler_version": version,
                "compiler_sha256": digest,
                "target_triple": target,
                "generated_manifest": str(output),
                "manifest_prepared": False,
                "host_approval_requested": False,
                "candidate_executed": False,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
