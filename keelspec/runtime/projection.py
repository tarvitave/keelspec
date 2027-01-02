"""Response projection: a caller names the result fields it needs and gets nothing
else (FEAT-response-projection).

Every operation whose result may be projected is offered with an optional
``_fields`` argument: a list of dotted paths such as ``customer.id`` or
``items[].amount_minor``. ``[]`` and ``*`` match every element of a list or every key
of a mapping, and a list is also crossed without them, so ``items.amount_minor``
means the same as ``items[].amount_minor``.

``_fields`` belongs to KeelSpec, not to the tool. ``split`` takes it out of the
arguments before the call is decided, matched against an approval or sent, so the
tool server never sees it, and the policy engine and the approval digest see the
same arguments with or without it. Projection runs on the tool's result before
redaction and the size limit, so it can only remove data: every field that remains
is still redacted.

An operation is not offered ``_fields`` when its TOOL- file says ``projection:
false`` (a result that must be read whole, such as a document or a signed payload),
or when its own ``input_schema`` already declares a ``_fields`` argument, which then
belongs to the tool and is passed through untouched.
"""
from __future__ import annotations

import copy
import json
from typing import Any

FIELDS_ARG = "_fields"
MAX_PATHS = 100
MAX_PATH_LENGTH = 200

SCHEMA = {
    "type": "array", "items": {"type": "string"},
    "description": ("Optional. The result fields you need, as dotted paths such as "
                    "customer.id or items[].amount_minor. Everything else is dropped "
                    "from the result. Leave it out to get the whole result."),
}


def _schema_declares(op_spec: dict) -> bool:
    props = (op_spec.get("input_schema") or {}).get("properties")
    return isinstance(props, dict) and FIELDS_ARG in props


def enabled(op_spec: dict) -> bool:
    """Whether this operation is offered ``_fields``."""
    return op_spec.get("projection") is not False and not _schema_declares(op_spec)


def offered_schema(op_spec: dict) -> dict:
    """The input schema a caller is shown for one operation: the TOOL- file's own,
    with ``_fields`` added when projection is enabled. The bundle is not changed."""
    schema = dict(op_spec.get("input_schema") or {})
    schema.setdefault("type", "object")
    props = dict(schema.get("properties") or {})
    if enabled(op_spec):
        props[FIELDS_ARG] = dict(SCHEMA)
    schema["properties"] = props
    return schema


class Request:
    """What the caller asked for. ``paths`` is None when it asked for no projection;
    ``note`` says why a ``_fields`` it sent is not applied."""

    def __init__(self, paths: list[str] | None = None, note: str = "",
                 error: str = ""):
        self.paths = paths
        self.note = note
        self.error = error

    @property
    def asked(self) -> bool:
        return self.paths is not None


def split(op_spec: dict, args: dict) -> tuple[dict, Request]:
    """The arguments without ``_fields``, and the projection they asked for.

    A ``_fields`` the operation declares itself is left in the arguments. On an
    operation with ``projection: false`` it is still taken out, so the tool never
    sees it, and the request notes that it was ignored. A malformed value is an
    ``error``: the caller gets it back and the call is not run.
    """
    if FIELDS_ARG not in args or _schema_declares(op_spec):
        return args, Request()
    rest = {k: v for k, v in args.items() if k != FIELDS_ARG}
    raw = args[FIELDS_ARG]
    if op_spec.get("projection") is False:
        return rest, Request(note="_fields was ignored: this operation returns its "
                                  "result whole")
    if raw is None:
        return rest, Request()
    if isinstance(raw, str):
        raw = [raw]
    if not isinstance(raw, list) or not all(isinstance(p, str) for p in raw):
        return rest, Request(error="_fields must be a list of dotted paths (strings)")
    paths = [p.strip() for p in raw if p.strip()]
    if len(paths) > MAX_PATHS:
        return rest, Request(error=f"_fields lists {len(paths)} paths; the most is "
                                   f"{MAX_PATHS}")
    long = [p for p in paths if len(p) > MAX_PATH_LENGTH]
    if long:
        return rest, Request(error=f"a _fields path is longer than {MAX_PATH_LENGTH} "
                                   "characters")
    if not paths:
        return rest, Request()
    return rest, Request(paths=list(dict.fromkeys(paths)))


def parts(path: str) -> list[str]:
    """``items[].amount`` → ``["items", "*", "amount"]``."""
    out = []
    for piece in path.replace("[]", ".*").split("."):
        piece = piece.strip()
        if piece:
            out.append(piece)
    return out


def _tree(paths: list[str]) -> dict:
    """A nested keep-tree: a leaf (``True``) keeps the whole value below it."""
    tree: dict = {}
    for path in paths:
        node = tree
        steps = parts(path)
        for i, step in enumerate(steps):
            if node.get(step) is True:
                break
            if i == len(steps) - 1:
                node[step] = True
            else:
                node = node.setdefault(step, {})
    return tree


def _merge(a: Any, b: Any) -> Any:
    if a is True or b is True:
        return True
    out = dict(a)
    for k, v in b.items():
        out[k] = _merge(out[k], v) if k in out else v
    return out


_NOTHING = object()


def _apply(value: Any, tree: Any) -> Any:
    """The part of ``value`` the tree keeps, or ``_NOTHING``."""
    if tree is True:
        return copy.deepcopy(value)
    if isinstance(value, list):
        # A list is crossed: ``*`` and the keys beside it all apply to each element.
        others = {k: v for k, v in tree.items() if k != "*"}
        node = _merge(tree["*"], others) if "*" in tree and others else tree.get("*", tree)
        kept = [_apply(v, node) for v in value]
        return [v for v in kept if v is not _NOTHING]
    if isinstance(value, dict):
        out: dict = {}
        for key, sub in value.items():
            node = None
            if "*" in tree:
                node = tree["*"]
            if key in tree:
                node = tree[key] if node is None else _merge(node, tree[key])
            if node is None:
                continue
            kept = _apply(sub, node)
            if kept is not _NOTHING:
                out[key] = kept
        return out
    return _NOTHING


def _found(value: Any, steps: list[str]) -> bool:
    if not steps:
        return True
    if isinstance(value, list):
        rest = steps[1:] if steps[0] == "*" else steps
        return any(_found(v, rest) for v in value)
    if isinstance(value, dict):
        head, rest = steps[0], steps[1:]
        if head == "*":
            return any(_found(v, rest) for v in value.values())
        return head in value and _found(value[head], rest)
    return False


def project(result: Any, request: Request) -> tuple[Any, dict | None]:
    """The projected result and the note the caller is given (None when no
    projection was asked and nothing needs saying)."""
    if request.note:
        return result, {"ignored": request.note}
    if not request.asked:
        return result, None
    if not isinstance(result, (dict, list)):
        return result, {"ignored": "_fields was ignored: the result is not JSON with "
                                   "fields"}
    kept = _apply(result, _tree(request.paths or []))
    if kept is _NOTHING:
        kept = {} if isinstance(result, dict) else []
    missing = [p for p in request.paths or [] if not _found(result, parts(p))]
    note: dict = {"fields": len(request.paths or [])}
    if missing:
        note["not_found"] = missing
    return kept, note


def size(value: Any) -> int:
    """A result's size in bytes, as the size limit measures it."""
    return len(json.dumps(value, default=str).encode())


def narrow(result: Any, request: Request) -> tuple[Any, dict | None, dict]:
    """``project`` plus what the run record keeps: the number of fields asked for and
    the sizes before and after (empty when nothing was asked)."""
    kept, note = project(result, request)
    if not request.asked:
        return kept, note, {}
    return kept, note, {"projection_fields": len(request.paths or []),
                        "result_bytes": size(result), "projected_bytes": size(kept)}
