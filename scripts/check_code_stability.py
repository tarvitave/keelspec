#!/usr/bin/env python3
"""Compare this working copy's diagnostic codes against the last release on PyPI.

`CON-codes-are-an-api` promises that a released code keeps its meaning for the
life of the library, because consumers key CI allowlists, triage rules and
dashboards on the number. Until this script existed the promise was a convention:
nothing checked it, and the failure it guards against is invisible — an allowlist
keyed on a retired number stops matching in silence, and a suppression scoped to
one rule quietly moves to another.

Self-hosting makes that worse rather than better. A schema change and the tree
that satisfies it land in the same commit, so the repository's own gate always
agrees with the repository's own engine. The only way to notice a break is to ask
a *different* version.

── what is and is not checkable ────────────────────────────────────────────

Two things are mechanical, and they are the two that fail silently:

  * a released code that has vanished without being declared retired
  * a code declared retired that is being emitted again

A third is not. Whether a reworded message still means the same thing is a
judgement, so a changed message is reported and not failed — requiring byte
equality would fail on a typo fix and teach everyone to bypass the gate, which
costs more than the wording drift it would catch.
"""
from __future__ import annotations

import argparse
import importlib.util
import json
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from types import ModuleType

PYPI_JSON = "https://pypi.org/pypi/keelspec/json"
INSTALL_RETRY_WAITS = (30, 60, 120)


class Outcome:
    """What the comparison found. Empty `broken` means the promise still holds."""

    def __init__(self) -> None:
        self.broken: list[str] = []
        self.notices: list[str] = []


def compare(released: dict[str, str], current: dict[str, str], retired: dict[str, str]) -> Outcome:
    """The whole rule, as a pure function so it can be tested without a network.

    `retired` is the escape hatch and the record at once: retiring a code is
    allowed, forgetting that you did is not.
    """
    out = Outcome()

    for code, meaning in sorted(released.items()):
        if code in current:
            if current[code] != meaning:
                out.notices.append(
                    f"{code} message changed\n    was: {meaning}\n    now: {current[code]}"
                )
            continue
        if code in retired:
            out.notices.append(f"{code} retired: {retired[code]}")
            continue
        out.broken.append(
            f"{code} was released meaning {meaning!r} and is now absent. "
            "Add it to RETIRED in keelspec/diagnostics.py — a number is burned, not reused."
        )

    for code in sorted(set(retired) & set(current)):
        out.broken.append(
            f"{code} is declared retired but is registered again meaning "
            f"{current[code]!r}. A retired number is never reassigned."
        )

    for code in sorted(set(current) - set(released)):
        out.notices.append(f"{code} is new: {current[code]}")

    return out


def _version_key(version: str) -> tuple[int, ...] | None:
    """A sortable key for a plain release number, or None for anything else.

    Pre-releases and dev builds are skipped rather than compared: a consumer's
    allowlist is keyed on what `pip install keelspec` gives them, and that is
    never a pre-release.
    """
    parts = version.split(".")
    if not all(part.isdigit() for part in parts):
        return None
    return tuple(int(part) for part in parts)


def pick_baseline(releases: dict[str, list[dict]], own_version: str) -> str | None:
    """The release to compare against: the newest one that is not this checkout.

    Comparing a version with itself proves nothing, and it is also what made the
    check flaky on release day. The release PR and the tag push both carry the
    new version number, and PyPI's JSON API lists a new upload before the index
    pip installs from does, so the check asked pip for a version it could not
    find yet. Skipping our own version compares against the release before it,
    which is the comparison that means something.

    A version with no files, or only yanked ones, is not something a consumer
    can install, so it is not a baseline either.
    """
    candidates = []
    for version, files in releases.items():
        key = _version_key(version)
        if key is None or version == own_version:
            continue
        if not files or all(f.get("yanked") for f in files):
            continue
        candidates.append((key, version))
    return max(candidates)[1] if candidates else None


def released_versions(timeout: float = 20.0) -> dict[str, list[dict]]:
    """Every version on PyPI with its files, or empty when the project is not there."""
    try:
        with urllib.request.urlopen(PYPI_JSON, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))["releases"]
    except urllib.error.HTTPError as exc:
        if exc.code == 404:
            return {}
        raise


def _load_released_diagnostics(version: str, into: Path) -> ModuleType:
    """Install one released wheel and import its diagnostics module from there.

    `--no-deps` and `--target` rather than a virtualenv: the module imports only
    the standard library, so there is nothing to resolve and nothing to activate.
    Importing it rather than parsing it means this check sees exactly what a
    consumer's `pip install` sees.
    """
    command = [
        sys.executable, "-m", "pip", "install", "--quiet", "--no-deps",
        "--no-cache-dir", "--target", str(into), f"keelspec=={version}",
    ]
    # The baseline is never the version being released, so the index should
    # already have it. The retries cover the narrow case left: a PR that runs in
    # the minutes after a release, while the index and its CDN catch up.
    for wait in INSTALL_RETRY_WAITS:
        if subprocess.run(command).returncode == 0:
            break
        print(f"  pip could not install keelspec=={version} yet; retrying in {wait}s")
        time.sleep(wait)
    else:
        subprocess.run(command, check=True)
    source = into / "keelspec" / "diagnostics.py"
    if not source.exists():
        raise SystemExit(f"keelspec {version} has no keelspec/diagnostics.py — cannot compare")

    spec = importlib.util.spec_from_file_location("keelspec_released_diagnostics", source)
    if spec is None or spec.loader is None:
        raise SystemExit(f"cannot load {source}")
    module = importlib.util.module_from_spec(spec)
    # Registered before execution because @dataclass resolves its own class's
    # module out of sys.modules to look up type names. Without this the released
    # module raises AttributeError on import and the check reads as a break in the
    # release rather than a defect here.
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    finally:
        sys.modules.pop(spec.name, None)
    return module


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--version",
        help="Released version to compare against. Defaults to the newest on PyPI "
        "that is not this checkout's own version.",
    )
    args = parser.parse_args()

    # Imported here rather than at module scope so `--help` works in a checkout
    # where the package is not installed.
    from keelspec import __version__
    from keelspec.diagnostics import CODES, RETIRED

    version = args.version or pick_baseline(released_versions(), __version__)
    if version is None:
        print("keelspec has no earlier release on PyPI — nothing to compare against.")
        return 0

    with tempfile.TemporaryDirectory() as tmp:
        released = _load_released_diagnostics(version, Path(tmp))
        outcome = compare(dict(released.CODES), dict(CODES), dict(RETIRED))

    for notice in outcome.notices:
        print(f"  note: {notice}")

    if outcome.broken:
        print(f"\ncode stability: {len(outcome.broken)} break(s) against keelspec {version}\n")
        for break_ in outcome.broken:
            print(f"  ERROR {break_}")
        print("\nSee product/constraints/CON-codes-are-an-api.md.")
        return 1

    print(f"\ncode stability: clean against keelspec {version} ({len(CODES)} codes).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
