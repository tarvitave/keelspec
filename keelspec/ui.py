"""``keelspec ui`` — a local web page over the spec and what has happened.

For the people who do not use the command line: the payments ops lead who approves,
and the risk or audit team who asks what the agents may do. It shows

- the approvals inbox, with Approve and Reject;
- each workflow as a diagram, with the steps that move money marked;
- run history: workflow runs, agent runs, and every policy decision inside them;
- the agent inventory, and the evidence records with a Verify button;
- what the gate says now.

**It changes one thing: an approval decision.** It never edits a spec (rules change
through the repository and a pull request, so the review trail stays), never runs an
agent, and holds no model key or credential. After an approval, the run is resumed
the usual way, with ``keelspec run --resume``, by whoever runs agents.

**Local by default.** It binds to 127.0.0.1. Approve and Reject are only offered when
it does, because KeelSpec has no login of its own: on a network address anyone who can
load the page could sign. Requests must carry a token printed into the page at start,
and a Host header naming the address it serves, which stops other web pages and DNS
rebinding from using it.

Standard library only (I-4): no web framework to install.

    keelspec ui                  # http://127.0.0.1:8765
"""
from __future__ import annotations

import json
import pathlib
import secrets
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any
from urllib.parse import parse_qs, urlparse

from . import mcp as reads
from .index import ProductIndex

STATIC = pathlib.Path(__file__).resolve().parent / "ui_static"
LOOPBACK = {"127.0.0.1", "localhost", "::1"}
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
         ".css": "text/css; charset=utf-8"}


# ── the data: plain functions, testable without a server ────────────────────
class Product:
    """The spec and ``.keelspec/`` for one project, re-read on every call: the tree
    and the runs change while the page is open."""

    def __init__(self, config_path: str | pathlib.Path, root: str | pathlib.Path,
                 plugin: str | None = None):
        self.root = pathlib.Path(root).resolve()
        cfg = pathlib.Path(config_path)
        self.config_path = cfg if cfg.is_absolute() else self.root / cfg
        self.plugin = plugin

    def index(self) -> ProductIndex:
        from .config import load_config
        from .plugin import load_plugin, resolve_plugin
        config = load_config(self.config_path)
        return ProductIndex.build(config, self.root, load_plugin(
            resolve_plugin(self.plugin, config, self.config_path)))

    def bundle(self) -> dict[str, list[dict]]:
        return reads._bundle(self.index())

    # ── overview ─────────────────────────────────────────────────────────────
    def overview(self) -> dict:
        index = self.index()
        gate = reads.validate(index)
        bundle = reads._bundle(index)
        return {"project": self.root.name,
                "counts": {k: len(v) for k, v in sorted(bundle.items())},
                "gate": gate,
                "pending": len([r for r in reads.approvals_pending(self.root)
                                if "error" not in r]),
                "runs": len(self.runs()["runs"])}

    # ── workflows ────────────────────────────────────────────────────────────
    def workflows(self) -> dict:
        from .workflows import moves_money
        bundle = self.bundle()
        idx = {k: {a["id"]: a for a in bundle.get(k, []) if "id" in a}
               for k in ("tools", "agents", "policies")}
        out = []
        for wf in bundle.get("workflows", []):
            wf = json.loads(json.dumps(wf, default=str))
            for step in wf.get("steps") or []:
                if isinstance(step, dict):
                    try:
                        step["_money"] = moves_money(step, idx["tools"], idx["agents"],
                                                     idx["policies"])
                    except Exception:    # a malformed step is the gate's to report
                        step["_money"] = None
            out.append(wf)
        return {"workflows": out}

    # ── runs ─────────────────────────────────────────────────────────────────
    def runs(self) -> dict:
        from .runtime.workflow import list_runs
        rows: list[dict] = []
        inside: set[str] = set()
        for rec in list_runs(self.root):
            ids = [s.get("agent_run_id") for s in rec.get("steps", []) if s.get("agent_run_id")]
            inside.update(ids)
            rows.append({"run_id": rec.get("run_id"), "kind": "workflow",
                         "target": rec.get("workflow_id"), "outcome": rec.get("outcome"),
                         "started_at": rec.get("started_at"), "ended_at": rec.get("ended_at"),
                         "steps": len(rec.get("steps", [])), "path": rec.get("path", [])})
        for r in reads.runs_list(self.root, limit=500):
            rows.append({"run_id": r["run_id"], "kind": "agent", "target": r["agent_id"],
                         "outcome": r["outcome"], "started_at": r["started_at"],
                         "ended_at": r["ended_at"], "steps": r["steps"],
                         "inside_workflow": r["run_id"] in inside})
        rows.sort(key=lambda r: str(r.get("started_at") or ""), reverse=True)
        return {"runs": rows}

    def run(self, run_id: str) -> dict:
        from .runtime.workflow import wf_dir
        if not run_id or not all(c.isalnum() or c in "-_" for c in run_id):
            return {"error": f"{run_id!r} is not a run id"}
        path = wf_dir(self.root, run_id) / "run.json"
        if path.exists():
            rec = json.loads(path.read_text(encoding="utf-8"))
            rec["kind"] = "workflow"
            rec["agent_runs"] = {s["agent_run_id"]: reads.run_get(self.root, s["agent_run_id"])
                                 for s in rec.get("steps", []) if s.get("agent_run_id")}
            return rec
        rec = reads.run_get(self.root, run_id)
        if "error" not in rec:
            rec["kind"] = "agent"
        return rec

    # ── the line: features in flight and what became of them ────────────────
    def line(self) -> dict:
        from . import line as _line
        from .metrics import load_runs
        ledger = _line.load(self.root)
        rows = []
        for run in reversed(load_runs(self.root)[-200:]):
            change = run.get("change") or {}
            approval = run.get("approval") or {}
            rows.append({
                "run": run.get("_id"), "feature": run.get("feature"),
                "status": run.get("status"), "tier": (run.get("risk") or {}).get("tier", ""),
                "builder": (run.get("builder") or {}).get("name", "keelspec"),
                "route": approval.get("route", ""),
                "reasons": approval.get("reasons") or [],
                "approver": (approval.get("approver") or {}).get("reasoning", ""),
                "files": len(change.get("files") or {}),
                "lines": int(change.get("added", 0)) + int(change.get("removed", 0)),
                "escalations": [e.get("rule") for e in
                                (change.get("review") or {}).get("escalations") or []],
                "checks": [{"kind": c.get("kind"), "ok": c.get("ok")}
                           for c in (run.get("checks") or {}).get("results") or []],
                "artifacts": len((run.get("checks") or {}).get("artifacts") or []),
                "started_at": run.get("started_at", "")})
        return {"ledger": ledger.get("features", {}),
                "awaiting_review": _line.awaiting_review(ledger), "runs": rows}

    # ── approvals ────────────────────────────────────────────────────────────
    def approvals(self) -> dict:
        from .runtime import approvals
        try:
            every = approvals.all_requests(self.root)
        except (OSError, ValueError, KeyError) as exc:
            return {"error": f"cannot read approvals: {exc}", "pending": [], "decided": []}
        for r in every:
            if r.get("summary"):
                r["summary_text"] = approvals.summary_text(r["summary"])
        pending = [r for r in every if r.get("status") == "pending"]
        decided = sorted((r for r in every if r.get("status") != "pending"),
                         key=lambda r: str(r.get("approved_at") or ""), reverse=True)[:50]
        return {"pending": pending, "decided": decided}

    def decide(self, run_id: str, step: Any, decision: str, by: str) -> dict:
        """Approve or reject one request, signed with a person's name: the same call as
        ``keelspec approvals approve|reject``. It does not resume the run."""
        from .runtime import approvals
        if decision not in ("approve", "reject"):
            raise ValueError("decision is approve or reject")
        if not isinstance(step, int) or isinstance(step, bool):
            raise ValueError("step is a number")
        if not str(run_id) or not all(c.isalnum() or c in "-_" for c in str(run_id)):
            raise ValueError(f"{run_id!r} is not a run id")
        fn = approvals.approve if decision == "approve" else approvals.reject
        req = fn(self.root, str(run_id), step, str(by or "")[:120])
        return {"status": req["status"], "run_id": run_id, "step": step,
                "approved_by": req.get("approved_by"),
                "next": ("the client's next identical call runs it, once"
                         if str(run_id).startswith("gateway-")
                         else f"keelspec run --resume {run_id}")}

    # ── inventory and evidence ───────────────────────────────────────────────
    def inventory(self) -> dict:
        return reads.agent_inventory(self.index())

    def evidence(self) -> dict:
        return {"records": reads.evidence_list(self.root)}

    def verify(self, file: str) -> dict:
        return reads.evidence_verify(self.root, file)


# ── the server ───────────────────────────────────────────────────────────────
def make_handler(product: Product, token: str, hosts: set[str] | None, can_decide: bool):
    page = (STATIC / "index.html").read_text(encoding="utf-8") \
        .replace("__KEELSPEC_TOKEN__", token) \
        .replace("__KEELSPEC_CAN_DECIDE__", "true" if can_decide else "false")

    class Handler(BaseHTTPRequestHandler):
        server_version = "keelspec-ui"

        def log_message(self, fmt, *args):  # quiet: one line per request is noise here
            pass

        # ── plumbing ─────────────────────────────────────────────────────────
        def _send(self, status: int, body: bytes, ctype: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("Content-Security-Policy",
                             "default-src 'self'; style-src 'self'; script-src 'self'; "
                             "connect-src 'self'; frame-ancestors 'none'")
            self.end_headers()
            self.wfile.write(body)

        def _json(self, data: Any, status: int = 200) -> None:
            self._send(status, json.dumps(data, default=str).encode("utf-8"),
                       "application/json")

        def _host_ok(self) -> bool:
            if hosts is None:            # a network bind: read-only, any name
                return True
            host = (self.headers.get("Host") or "").strip().lower()
            return host in hosts

        # ── GET ──────────────────────────────────────────────────────────────
        def do_GET(self):
            if not self._host_ok():
                return self._json({"error": "unexpected Host header"}, 421)
            url = urlparse(self.path)
            path = url.path
            if path in ("/", "/index.html"):
                return self._send(200, page.encode("utf-8"), TYPES[".html"])
            if path in ("/ui.js", "/ui.css"):
                f = STATIC / path.lstrip("/")
                return self._send(200, f.read_bytes(), TYPES[f.suffix])
            if not path.startswith("/api/"):
                return self._json({"error": "not found"}, 404)
            if self.headers.get("X-KeelSpec-Token") != token:
                return self._json({"error": "missing or wrong token"}, 403)
            q = parse_qs(url.query)
            try:
                if path == "/api/overview":
                    return self._json(product.overview())
                if path == "/api/workflows":
                    return self._json(product.workflows())
                if path == "/api/runs":
                    return self._json(product.runs())
                if path == "/api/line":
                    return self._json(product.line())
                if path.startswith("/api/runs/"):
                    return self._json(product.run(path.rsplit("/", 1)[1]))
                if path == "/api/approvals":
                    return self._json(product.approvals())
                if path == "/api/inventory":
                    return self._json(product.inventory())
                if path == "/api/evidence":
                    return self._json(product.evidence())
                if path == "/api/evidence/verify":
                    return self._json(product.verify((q.get("file") or [""])[0]))
            except Exception as exc:    # show the page an error, keep serving
                return self._json({"error": f"{type(exc).__name__}: {exc}"}, 500)
            return self._json({"error": "not found"}, 404)

        # ── POST: approvals only ─────────────────────────────────────────────
        def do_POST(self):
            # Read the body first, whatever the answer: a server that replies and
            # closes with the body unread makes some clients see a reset connection.
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                length = 0
            if length > 10_000:
                self.close_connection = True
                return self._json({"error": "request too large"}, 413)
            raw = self.rfile.read(length) if length > 0 else b""
            if not self._host_ok():
                return self._json({"error": "unexpected Host header"}, 421)
            if self.headers.get("X-KeelSpec-Token") != token:
                return self._json({"error": "missing or wrong token"}, 403)
            if urlparse(self.path).path != "/api/approvals/decide":
                return self._json({"error": "not found"}, 404)
            if not can_decide:
                return self._json({"error": "approvals are signed from a local session "
                                            "(keelspec ui on 127.0.0.1) or the CLI"}, 403)
            if "application/json" not in (self.headers.get("Content-Type") or ""):
                return self._json({"error": "send JSON"}, 415)
            try:
                body = json.loads(raw or b"{}")
                if not isinstance(body, dict):
                    raise ValueError("send a JSON object")
                return self._json(product.decide(body.get("run_id"), body.get("step"),
                                                 body.get("decision"), body.get("by")))
            except (KeyError, ValueError, TypeError) as exc:
                return self._json({"error": str(exc).strip("'\"")}, 409)

    return Handler


def serve(config_path: str = "product.config.yaml", root: str = ".", plugin: str | None = None,
          host: str = "127.0.0.1", port: int = 8765, open_browser: bool = False) -> int:
    product = Product(config_path, root, plugin)
    product.index()                       # fail now, not on the first page load
    token = secrets.token_urlsafe(24)
    can_decide = host in LOOPBACK
    hosts = ({f"{n}:{port}" for n in (host, "localhost", "127.0.0.1", "[::1]")}
             if can_decide else None)
    server = ThreadingHTTPServer((host, port), make_handler(product, token, hosts, can_decide))
    shown = "127.0.0.1" if host in ("", "0.0.0.0") else host
    url = f"http://{shown}:{server.server_address[1]}/"
    print(f"keelspec ui: {url}  (Ctrl+C to stop)", file=sys.stderr)
    if not can_decide:
        print("keelspec ui: on a network address the page is read-only; approvals are "
              "signed on 127.0.0.1 or with keelspec approvals", file=sys.stderr)
    if open_browser:
        import webbrowser
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
