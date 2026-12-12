"""Build a release on this machine, for a person to upload to PyPI.

Why this exists: PyPI Trusted Publishing from CI (`publish.yml`) fails for this
repository with `invalid-publisher`. GitHub issues it OIDC tokens in the "immutable
subject" format (`repo:OWNER@ID/REPO@ID:...`), which PyPI does not match, and the
setting cannot be switched off from the repository. Until one side changes, a
release is built here and uploaded by hand. `publish.yml` stays as it is, so CI
publishing resumes on its own once the formats agree.

Nothing here touches a credential. The script builds and checks; the person runs
the one upload command it prints, with a short-lived PyPI token they create and
delete themselves.

    python scripts/release_local.py build v1.0.2          # build + check, print the upload command
    python scripts/release_local.py verify 1.0.2 --dist DIR [--install]

`build` exports the tag with `git archive`, so only committed, tagged content ships
(never the working tree). It then checks that:

- the tag's `pyproject.toml` version equals the tag
- both the wheel and the sdist carry that version
- the tag's own `scripts/check_no_secrets.py --dist` is clean
- `twine check` passes

It needs `build`, `hatchling` and `twine` installed locally:
`pip install --user build hatchling twine`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

ROOT = pathlib.Path(__file__).resolve().parent.parent
TAG_RE = re.compile(r"^v(\d+\.\d+\.\d+(?:(?:a|b|rc)\d+)?)$")
NEEDS = ("build", "hatchling", "twine")


class ReleaseError(RuntimeError):
    """A check failed; the message says which and what to do."""


# ── pure helpers (tested) ────────────────────────────────────────────────────
def version_from_tag(tag: str) -> str:
    m = TAG_RE.match(tag)
    if not m:
        raise ReleaseError(f"{tag!r} is not a release tag like v1.2.3")
    return m.group(1)


def pyproject_version(text: str) -> str:
    m = re.search(r'(?m)^version\s*=\s*"([^"]+)"', text)
    if not m:
        raise ReleaseError("pyproject.toml has no version")
    return m.group(1)


def dist_version(path: pathlib.Path) -> str:
    """The version in a built file's name: keelspec-1.2.3-py3-none-any.whl or .tar.gz."""
    m = re.match(r"keelspec-([^-]+?)(?:-py3.*\.whl|\.tar\.gz)$", path.name)
    if not m:
        raise ReleaseError(f"unexpected file in dist: {path.name}")
    return m.group(1)


def sha256(path: pathlib.Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def compare_with_pypi(local: dict[str, str], pypi: dict[str, str]) -> list[str]:
    """Problems between local {filename: sha256} and PyPI's, or [] when they match."""
    problems = [f"{name} is on PyPI but was not built here" for name in sorted(set(pypi) - set(local))]
    problems += [f"{name} was built here but is not on PyPI" for name in sorted(set(local) - set(pypi))]
    problems += [f"{name} differs: local {local[name][:16]}, PyPI {pypi[name][:16]}"
                 for name in sorted(set(local) & set(pypi)) if local[name] != pypi[name]]
    return problems


def upload_command(dist: pathlib.Path) -> str:
    return f'python -m twine upload --username __token__ "{dist / "*"}"'


# ── steps ────────────────────────────────────────────────────────────────────
def _run(cmd: list[str], cwd: pathlib.Path | None = None) -> str:
    done = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if done.returncode != 0:
        raise ReleaseError(f"{' '.join(cmd[:4])} failed:\n{(done.stderr or done.stdout).strip()}")
    return done.stdout


def _missing_tools() -> list[str]:
    import importlib.util
    return [name for name in NEEDS if importlib.util.find_spec(name) is None]


def build(tag: str, out: pathlib.Path) -> pathlib.Path:
    version = version_from_tag(tag)
    missing = _missing_tools()
    if missing:
        raise ReleaseError(f"missing {', '.join(missing)}: pip install --user {' '.join(NEEDS)}")
    _run(["git", "rev-parse", "--verify", "--quiet", f"refs/tags/{tag}"], cwd=ROOT)
    tagged = _run(["git", "show", f"{tag}:pyproject.toml"], cwd=ROOT)
    if pyproject_version(tagged) != version:
        raise ReleaseError(f"{tag} has version {pyproject_version(tagged)} in pyproject.toml")
    if out.exists() and any(out.iterdir()):
        raise ReleaseError(f"{out} is not empty; pass a fresh --out")

    src, dist = out / "src", out / "dist"
    src.mkdir(parents=True)
    archive = out / "src.tar"
    _run(["git", "archive", "--format=tar", "-o", str(archive), tag], cwd=ROOT)
    with tarfile.open(archive) as tar:
        if hasattr(tarfile, "data_filter"):   # 3.10.12+/3.11.4+; our own git archive either way
            tar.extractall(src, filter="data")
        else:  # pragma: no cover
            tar.extractall(src)
    archive.unlink()

    print(f"building {tag} from a clean export ...")
    _run([sys.executable, "-m", "build", "--no-isolation", "--outdir", str(dist)], cwd=src)
    files = sorted(dist.iterdir())
    kinds = {p.suffix for p in files}
    if len(files) != 2 or kinds != {".whl", ".gz"}:
        raise ReleaseError(f"expected one wheel and one sdist, got {[p.name for p in files]}")
    for path in files:
        if dist_version(path) != version:
            raise ReleaseError(f"{path.name} is not version {version}")

    # The tag's own scanner, so the rules that ship are the rules that check.
    shutil.copytree(dist, src / "dist")
    print(_run([sys.executable, "-I", "scripts/check_no_secrets.py", "--dist"], cwd=src).strip())
    _run([sys.executable, "-m", "twine", "check", "--strict", *map(str, files)])
    print("twine check: passed")
    return dist


def pypi_digests(version: str) -> dict[str, str]:
    url = f"https://pypi.org/pypi/keelspec/{version}/json"
    try:
        with urllib.request.urlopen(url, timeout=20) as response:
            data = json.load(response)
    except Exception as exc:
        raise ReleaseError(f"PyPI has no keelspec {version} yet ({exc}). "
                           "Its JSON API can lag an upload by a minute.") from exc
    return {f["filename"]: f["digests"]["sha256"] for f in data.get("urls", [])}


def install_check(version: str) -> str:
    """Install from PyPI into a fresh venv outside the repo; return the version it reports."""
    with tempfile.TemporaryDirectory(prefix="keelspec-verify-") as tmp:
        venv = pathlib.Path(tmp) / "venv"
        _run([sys.executable, "-m", "venv", str(venv)])
        python = venv / ("Scripts/python.exe" if sys.platform == "win32" else "bin/python")
        _run([str(python), "-m", "pip", "install", "-q", f"keelspec=={version}"], cwd=pathlib.Path(tmp))
        return _run([str(python), "-I", "-c", "import keelspec; print(keelspec.__version__)"],
                    cwd=pathlib.Path(tmp)).strip()


# ── cli ──────────────────────────────────────────────────────────────────────
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build and check a tag; print the upload command")
    b.add_argument("tag", help="the release tag, e.g. v1.0.2")
    b.add_argument("--out", type=pathlib.Path, default=None,
                   help="an empty directory (default: a new one under the system temp dir)")
    v = sub.add_parser("verify", help="after uploading: compare PyPI's files with the local build")
    v.add_argument("version", help="e.g. 1.0.2")
    v.add_argument("--dist", type=pathlib.Path, required=True, help="the dist directory `build` printed")
    v.add_argument("--install", action="store_true",
                   help="also install from PyPI into a fresh venv (downloads its dependencies)")
    args = parser.parse_args(argv)

    try:
        if args.cmd == "build":
            out = args.out or pathlib.Path(tempfile.mkdtemp(prefix=f"keelspec-{args.tag}-"))
            dist = build(args.tag, out)
            print("\nfiles:")
            for path in sorted(dist.iterdir()):
                print(f"  {path.name}  sha256 {sha256(path)}")
            version = version_from_tag(args.tag)
            print("\nnext, in your own terminal (the token never needs to go anywhere else):\n"
                  "  1. create a token at https://pypi.org/manage/account/token/ "
                  "scoped to the keelspec project\n"
                  f"  2. {upload_command(dist)}\n"
                  "     (paste the token at the password prompt)\n"
                  "  3. delete the token\n"
                  f"  4. python scripts/release_local.py verify {version} --dist \"{dist}\" --install")
            return 0
        local = {p.name: sha256(p) for p in sorted(args.dist.iterdir())}
        problems = compare_with_pypi(local, pypi_digests(args.version))
        if problems:
            print("PyPI does not match the local build:\n  " + "\n  ".join(problems), file=sys.stderr)
            return 1
        print(f"PyPI keelspec {args.version}: {len(local)} file(s), hashes match the local build")
        if args.install:
            got = install_check(args.version)
            if got != args.version:
                print(f"a clean install reports {got}, not {args.version}", file=sys.stderr)
                return 1
            print(f"clean install from PyPI: keelspec {got}")
        return 0
    except ReleaseError as exc:
        print(f"release_local: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
