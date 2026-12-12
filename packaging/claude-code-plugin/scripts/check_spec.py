"""PostToolUse hook: after Claude edits a spec, run the KeelSpec gate.

Reads the hook's JSON from stdin. If the edited file is under the project's product
directory, or is product.config.yaml, runs ``keelspec validate`` in the project and,
when it fails, prints the findings to stderr with exit code 2 so Claude sees them and
fixes the spec in its next step. Anything else exits 0 silently: a hook that talks on
every edit is noise.

Standard library only. It never edits a file and never blocks an edit (PostToolUse
runs after the edit has happened); the gate in CI is still the judge.
"""
from __future__ import annotations

import json
import os
import pathlib
import shutil
import subprocess
import sys


def project_root(start: pathlib.Path) -> pathlib.Path | None:
    for d in [start, *start.parents]:
        if (d / "product.config.yaml").is_file():
            return d
    return None


def product_dir(root: pathlib.Path) -> str:
    try:
        for line in (root / "product.config.yaml").read_text(encoding="utf-8").splitlines():
            if line.startswith("product_dir:"):
                return line.split(":", 1)[1].strip().strip("'\"") or "product"
    except OSError:
        pass
    return "product"


def main() -> int:
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    try:
        event = json.load(sys.stdin)
    except ValueError:
        return 0
    file_path = (event.get("tool_input") or {}).get("file_path")
    if not file_path:
        return 0
    path = pathlib.Path(event.get("cwd") or ".", file_path).resolve()
    root = project_root(path.parent)
    if root is None:
        return 0
    rel = path.relative_to(root).as_posix() if path.is_relative_to(root) else ""
    if not (rel == "product.config.yaml" or rel.startswith(product_dir(root) + "/")):
        return 0
    exe = shutil.which("keelspec")
    cmd = [exe] if exe else [sys.executable, "-c",
                             "import sys; from keelspec.cli import main; "
                             "sys.exit(main(sys.argv[1:]))"]
    try:
        proc = subprocess.run([*cmd, "-C", str(root), "validate"], capture_output=True,
                              text=True, encoding="utf-8", errors="replace", timeout=50,
                              env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"keelspec validate could not run ({exc}); is keelspec installed? "
              "pip install 'keelspec[mcp]'", file=sys.stderr)
        return 1
    if proc.returncode == 0:
        return 0
    print(f"keelspec validate failed after editing {rel}. Fix the spec:\n"
          + (proc.stdout + proc.stderr).strip()[-3000:], file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
