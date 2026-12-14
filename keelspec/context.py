"""What an artifact already names, read before the line asks anyone anything.

A feature that is being built lists its code, and often the decisions that govern
it. A brief built from the graph alone carries those as paths and numbers, so the
stations that read it ask questions the code already answers -- and a person is
then blocked answering them. This module reads what the project said to read.

It knows no field names. The project declares them (``delivery.context`` in
``product.config.yaml``); this only follows them, within a budget, and records
what it read and what it left out so the run can say so.
"""
from __future__ import annotations

import dataclasses
import pathlib
from typing import Any

# Enough to tell text from a binary without reading the whole file first.
_SNIFF = 8192


@dataclasses.dataclass
class Gathered:
    """The text for the stations, and a manifest of how it was made."""

    text: str = ""
    files: list[dict[str, Any]] = dataclasses.field(default_factory=list)
    records: list[dict[str, Any]] = dataclasses.field(default_factory=list)
    omitted: list[dict[str, str]] = dataclasses.field(default_factory=list)

    @property
    def read_anything(self) -> bool:
        return bool(self.files or self.records)

    def manifest(self) -> dict[str, Any]:
        """For the run record: what was read, never the text itself."""
        return {"files": self.files, "records": self.records, "omitted": self.omitted}


def _values(record: dict, dotted: str) -> list[Any]:
    """The value(s) at a dotted field path, flattened to a list."""
    node: Any = record
    for part in dotted.split("."):
        if not isinstance(node, dict):
            return []
        node = node.get(part)
    if node in (None, ""):
        return []
    return list(node) if isinstance(node, list) else [node]


def _resolve(root: pathlib.Path, product_dir: str, value: str) -> pathlib.Path | None:
    """The file a path value names, or None. Never a path outside the repository."""
    if not value or pathlib.PurePath(value).is_absolute():
        return None
    root = root.resolve()
    for base in (root, root / product_dir):
        candidate = (base / value).resolve()
        try:
            candidate.relative_to(root)
        except ValueError:
            return None             # `..` out of the repository: refused, not tried
        if candidate.is_file():
            return candidate
    return None


def _read_text(path: pathlib.Path) -> str | None:
    """The file as text, or None if it is not text."""
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if b"\x00" in data[:_SNIFF]:
        return None
    return data.decode("utf-8", errors="replace")


def _find_record(bundle: dict, value: Any) -> dict | None:
    """An artifact by id, or by file name (``0016-…`` or ``KDR-0016-…`` for ``16``).

    Ids are compared as text, so ``16`` in YAML finds the record whose id is 16. A
    number also finds a file whose name's first run of digits is that number, which
    is how a numbered decision is usually named. Nothing here knows the word
    "decision".
    """
    want = str(value).strip()
    if not want:
        return None
    records = [r for recs in bundle.values() if isinstance(recs, list)
               for r in recs if isinstance(r, dict)]
    for rec in records:
        if str(rec.get("id", "")).strip() == want:
            return rec
    for rec in records:
        stem = pathlib.PurePath(str(rec.get("_file", ""))).stem
        if stem == want:
            return rec
    if want.isdigit():
        for rec in records:
            stem = pathlib.PurePath(str(rec.get("_file", ""))).stem
            digits = "".join(c if c.isdigit() else " " for c in stem).split()
            if digits and int(digits[0]) == int(want):
                return rec
    return None


def gather(config: Any, bundle: dict, record: dict | None,
           root: str | pathlib.Path) -> Gathered:
    """Read what ``record`` names under ``config.delivery.context``.

    Records first, then files, each in the order declared: a governing decision is
    short and settles more than any one source file, so it is the last thing that
    should fall off the end of a budget.
    """
    out = Gathered()
    spec = getattr(getattr(config, "delivery", None), "context", None)
    if spec is None or record is None:
        return out
    root = pathlib.Path(root)
    product_dir = getattr(config, "product_dir", "product")
    left = spec.budget
    parts: list[str] = []
    seen: set[str] = set()

    def take(label: str, kind: str, where: str, text: str) -> None:
        nonlocal left
        cap = min(spec.file_budget, left)
        if cap <= 0:
            out.omitted.append({"what": where, "why": "over the budget"})
            return
        body, cut = (text, False) if len(text) <= cap else (text[:cap], True)
        left -= len(body)
        parts.append(f"### {label}\n{body}"
                     + ("\n[... cut here: the rest is over the budget]" if cut else ""))
        entry = {"what": where, "chars": len(body), "truncated": cut}
        (out.records if kind == "record" else out.files).append(entry)

    for field in spec.records:
        for value in _values(record, field):
            target = _find_record(bundle, value)
            if target is None:
                out.omitted.append({"what": f"{field}: {value}",
                                    "why": "no artifact with that id or file name"})
                continue
            key = f"record:{target.get('id')}"
            if key in seen:
                continue
            seen.add(key)
            head = {k: v for k, v in target.items()
                    if k not in ("_file", "body") and v not in (None, "", [])}
            text = "\n".join(f"{k}: {v}" for k, v in head.items())
            if target.get("body"):
                text += "\n\n" + str(target["body"]).strip()
            take(f"{field}: {target.get('id')} ({target.get('_file', '')})", "record",
                 f"{field}: {target.get('id')}", text)

    for field in spec.files:
        for value in _values(record, field):
            path = _resolve(root, product_dir, str(value))
            if path is None:
                out.omitted.append({"what": f"{field}: {value}",
                                    "why": "not a file inside the repository"})
                continue
            rel = path.relative_to(root.resolve()).as_posix()
            if f"file:{rel}" in seen:
                continue
            seen.add(f"file:{rel}")
            text = _read_text(path)
            if text is None:
                out.omitted.append({"what": rel, "why": "not text"})
                continue
            take(f"{field}: {rel}", "file", rel, text)

    sections = []
    if parts:
        sections.append(
            "## What this artifact already names\n"
            "The code, specs and decisions below are part of the brief. What they "
            "settle is settled; do not ask about it.\n\n" + "\n\n".join(parts))
    if out.omitted:
        sections.append("## Named but not read\n"
                        + "\n".join(f"- {o['what']}: {o['why']}" for o in out.omitted))
    out.text = "\n\n".join(sections)
    return out
