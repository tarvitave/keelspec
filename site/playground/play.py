"""The keelspec.com playground: the payments example, editable, validated, simulated
and run for real.

Reachable only from the site API (keelspec-api), over a private network. The API
holds the email gate and tells this service, in headers, a hash of the visitor's
email and IP. This service never sees an address, and holds no secret but the
model key.

Each visitor gets a session: a private copy of the example in a directory. Edits
go into that copy, and only into allowlisted files: policies, agents, workflows and
scenarios. TOOL- files, the config and the servers are never editable, because a
TOOL- file names a program the runtime starts.

Every action runs worker.py as a separate process with a time limit.
"""
from __future__ import annotations

import json
import os
import pathlib
import re
import secrets
import shutil
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import asynccontextmanager

import yaml
from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

HERE = pathlib.Path(__file__).resolve().parent
EXAMPLE = pathlib.Path(os.getenv("PLAYGROUND_EXAMPLE", "/app/example"))
DATA = pathlib.Path(os.getenv("PLAYGROUND_DATA", "/data"))
SESSIONS = DATA / "sessions"
DB = DATA / "play.db"

RUN_ENABLED = bool(os.getenv("PLAYGROUND_FIFEROUTER_API_KEY", "").strip())
RUNS_PER_DAY = int(os.getenv("PLAYGROUND_RUNS_PER_DAY", "2"))
MAX_LIVE = int(os.getenv("PLAYGROUND_MAX_LIVE", "4"))
RUN_SECONDS = int(os.getenv("PLAYGROUND_RUN_SECONDS", "150"))
ACTION_SECONDS = int(os.getenv("PLAYGROUND_ACTION_SECONDS", "40"))
FACTORY_SECONDS = int(os.getenv("PLAYGROUND_FACTORY_SECONDS", "55"))   # the API proxy waits 60 s
FACTORY_PER_DAY = int(os.getenv("PLAYGROUND_FACTORY_PER_DAY", "30"))
FACTORY_LIVE = int(os.getenv("PLAYGROUND_FACTORY_LIVE", "2"))
SESSION_HOURS = 24
MAX_SESSIONS = int(os.getenv("PLAYGROUND_MAX_SESSIONS", "400"))
MAX_FILE_BYTES = 32 * 1024
MAX_FILES = 60
CASES = {"88121": "AC04, closed account: Halden Tooling GmbH",
         "88140": "AM05, possible duplicate: Okafor Logistics Ltd"}

# The only files a visitor may write. The prefix must match the folder.
EDITABLE = re.compile(
    r"^product/(?:policies/POL|agents/AGENT|workflows/WF|scenarios/SCN)-[A-Za-z0-9][A-Za-z0-9_-]{0,80}\.md$")
SID = re.compile(r"^[A-Za-z0-9_-]{20,40}$")
RUN_ID = re.compile(r"^wf-[a-f0-9]{12}$")
AGENT_RUN = re.compile(r"^[A-Za-z0-9_-]{6,64}$")
COOKIE = "play_sid"

_lock = threading.Lock()
_factory_slots = threading.BoundedSemaphore(FACTORY_LIVE)
_live: dict[str, dict] = {}       # run id -> {proc, session, started}


# ── storage: daily run counts ────────────────────────────────────────────────
def _db() -> sqlite3.Connection:
    DATA.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB, timeout=10)
    conn.execute("CREATE TABLE IF NOT EXISTS runs (day TEXT, who TEXT, n INTEGER,"
                 " PRIMARY KEY (day, who))")
    return conn


def _today() -> str:
    return time.strftime("%Y-%m-%d", time.gmtime())


def runs_left(who: list[str], per_day: int = RUNS_PER_DAY) -> int:
    with _db() as conn:
        used = [conn.execute("SELECT n FROM runs WHERE day=? AND who=?", (_today(), w)).fetchone()
                for w in who]
    return max(0, per_day - max([u[0] if u else 0 for u in used] or [0]))


def count_run(who: list[str]) -> None:
    with _db() as conn:
        for w in who:
            conn.execute("INSERT INTO runs (day, who, n) VALUES (?, ?, 1)"
                         " ON CONFLICT(day, who) DO UPDATE SET n = n + 1", (_today(), w))


# ── sessions ─────────────────────────────────────────────────────────────────
def new_session() -> str:
    SESSIONS.mkdir(parents=True, exist_ok=True)
    if sum(1 for _ in SESSIONS.iterdir()) >= MAX_SESSIONS:
        cleanup(max_age=3600)
        if sum(1 for _ in SESSIONS.iterdir()) >= MAX_SESSIONS:
            raise HTTPException(503, "the playground is full; try again in a little while")
    sid = secrets.token_urlsafe(24)
    shutil.copytree(EXAMPLE, SESSIONS / sid,
                    ignore=shutil.ignore_patterns("__pycache__", ".keelspec", "test_*.py"))
    return sid


def session_dir(sid: str | None) -> pathlib.Path:
    if not sid or not SID.match(sid) or not (SESSIONS / sid).is_dir():
        raise HTTPException(401, "no playground session; reload the page to start one")
    return SESSIONS / sid


def cleanup(max_age: int = SESSION_HOURS * 3600) -> int:
    """Delete sessions untouched for max_age seconds. Returns how many went."""
    if not SESSIONS.exists():
        return 0
    gone, now = 0, time.time()
    busy = {v["session"] for v in _live.values()}
    for d in SESSIONS.iterdir():
        if d.name in busy:
            continue
        try:
            if now - d.stat().st_mtime > max_age:
                shutil.rmtree(d, ignore_errors=True)
                gone += 1
        except OSError:
            continue
    return gone


def editable_files(root: pathlib.Path) -> list[dict]:
    out = []
    for p in sorted((root / "product").rglob("*.md")):
        rel = p.relative_to(root).as_posix()
        out.append({"path": rel, "editable": bool(EDITABLE.match(rel)),
                    "text": p.read_text(encoding="utf-8")})
    return out


def check_edit(path: str, text: str) -> str | None:
    """Why this edit is refused, or None."""
    if not EDITABLE.match(path):
        return ("only policies, agents, workflows and scenarios can be edited here "
                "(TOOL- files name programs the server runs)")
    if len(text.encode("utf-8")) > MAX_FILE_BYTES:
        return f"files are limited to {MAX_FILE_BYTES // 1024} KB here"
    if not text.startswith("---"):
        return "a spec file starts with YAML frontmatter between --- lines"
    parts = text.split("---", 2)
    if len(parts) < 3:
        return "the frontmatter has no closing --- line"
    try:
        meta = yaml.safe_load(parts[1])
    except yaml.YAMLError as exc:
        return f"the frontmatter is not valid YAML: {str(exc)[:300]}"
    if not isinstance(meta, dict):
        return "the frontmatter must be a YAML mapping"
    stem = path.rsplit("/", 1)[1][:-3]
    if meta.get("id") != stem:
        return f"the id in the frontmatter must match the file name ({stem})"
    return None


# ── workers ──────────────────────────────────────────────────────────────────
def _env(with_key: bool) -> dict:
    env = {"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
           "HOME": os.environ.get("HOME", "/tmp"), "PYTHONUNBUFFERED": "1",
           "PYTHONDONTWRITEBYTECODE": "1"}
    # Operating-system basics, plus the model settings. Nothing else of this
    # process's environment reaches a worker.
    for key in ("PLAYGROUND_ROUTER_URL", "PLAYGROUND_MODEL", "PYTHONPATH", "LANG",
                "SYSTEMROOT", "APPDATA", "LOCALAPPDATA", "TEMP", "TMP", "USERPROFILE"):
        if os.environ.get(key):
            env[key] = os.environ[key]
    if with_key:
        env["PLAYGROUND_FIFEROUTER_API_KEY"] = os.environ.get("PLAYGROUND_FIFEROUTER_API_KEY", "")
    return env


def action(root: pathlib.Path, name: str) -> dict:
    try:
        done = subprocess.run([sys.executable, str(HERE / "worker.py"), name, str(root)],
                              capture_output=True, text=True, timeout=ACTION_SECONDS,
                              env=_env(False), cwd=root)
    except subprocess.TimeoutExpired:
        raise HTTPException(504, f"{name} took longer than {ACTION_SECONDS} s") from None
    try:
        return json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise HTTPException(500, f"{name} failed: {done.stderr.strip()[-600:]}") from None


def start_worker(root: pathlib.Path, run_id: str, argv: list[str]) -> None:
    log = open(root / ".keelspec-worker.log", "ab")  # noqa: SIM115 (owned by the process)
    proc = subprocess.Popen([sys.executable, str(HERE / "worker.py"), *argv],
                            stdout=log, stderr=log, env=_env(True), cwd=root)
    _live[run_id] = {"proc": proc, "session": root.name, "started": time.time(), "log": log}


def reap() -> None:
    """Forget finished workers, and kill any past the time limit."""
    with _lock:
        for run_id, w in list(_live.items()):
            if w["proc"].poll() is None and time.time() - w["started"] > RUN_SECONDS:
                w["proc"].kill()
                w["proc"].wait(5)
                _mark_killed(SESSIONS / w["session"], run_id)
            if w["proc"].poll() is not None:
                w["log"].close()
                _live.pop(run_id, None)


def _mark_killed(root: pathlib.Path, run_id: str) -> None:
    path = root / ".keelspec" / "workflows" / run_id / "run.json"
    try:
        rec = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        rec = {"run_id": run_id, "steps": [], "path": []}
    rec["outcome"] = "stopped:playground_time_limit"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rec, indent=2), encoding="utf-8")


def busy(session: str) -> bool:
    return any(w["session"] == session and w["proc"].poll() is None for w in _live.values())


def _loop() -> None:
    last_clean = 0.0
    while True:
        time.sleep(3)
        try:
            reap()
            if time.time() - last_clean > 3600:
                cleanup()
                last_clean = time.time()
        except Exception as exc:     # the loop must outlive any one failure
            print(f"[playground] housekeeping: {exc}", flush=True)


# ── the API ──────────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    SESSIONS.mkdir(parents=True, exist_ok=True)
    threading.Thread(target=_loop, daemon=True).start()
    print(f"[playground] runs {'enabled' if RUN_ENABLED else 'disabled (no model key)'}",
          flush=True)
    yield


app = FastAPI(title="keelspec playground", docs_url=None, redoc_url=None, lifespan=lifespan)


def _who(email: str, ip: str) -> list[str]:
    return [w for w in (f"e:{email}" if email else "", f"i:{ip}" if ip else "") if w]


@app.get("/api/play/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/api/play/config")
def config(request: Request, x_play_email: str = Header(default=""),
           x_play_ip: str = Header(default="")) -> dict:
    sid = request.cookies.get(COOKIE)
    return {"run_enabled": RUN_ENABLED, "cases": CASES, "runs_per_day": RUNS_PER_DAY,
            "unlocked": bool(x_play_email), "runs_left": runs_left(_who(x_play_email, x_play_ip)),
            "session": bool(sid and SID.match(sid) and (SESSIONS / sid).is_dir())}


@app.post("/api/play/session")
def session(request: Request) -> JSONResponse:
    sid = request.cookies.get(COOKIE)
    if sid and SID.match(sid) and (SESSIONS / sid).is_dir():
        return JSONResponse({"ok": True, "new": False})
    sid = new_session()
    resp = JSONResponse({"ok": True, "new": True})
    resp.set_cookie(COOKIE, sid, max_age=SESSION_HOURS * 3600, httponly=True, secure=True,
                    samesite="lax", path="/api/play")
    return resp


@app.post("/api/play/reset")
def reset(request: Request) -> JSONResponse:
    root = session_dir(request.cookies.get(COOKIE))
    if busy(root.name):
        raise HTTPException(409, "a run is in progress")
    shutil.rmtree(root, ignore_errors=True)
    shutil.copytree(EXAMPLE, root,
                    ignore=shutil.ignore_patterns("__pycache__", ".keelspec", "test_*.py"))
    return JSONResponse({"ok": True})


@app.get("/api/play/files")
def files(request: Request) -> dict:
    root = session_dir(request.cookies.get(COOKIE))
    root.touch()
    return {"files": editable_files(root)}


class Edit(BaseModel):
    path: str = Field(max_length=200)
    text: str = Field(max_length=MAX_FILE_BYTES * 2)


@app.put("/api/play/files")
def save(body: Edit, request: Request) -> dict:
    root = session_dir(request.cookies.get(COOKIE))
    why = check_edit(body.path, body.text)
    if why:
        raise HTTPException(422, why)
    target = root / body.path
    if not target.exists() and sum(1 for _ in (root / "product").rglob("*.md")) >= MAX_FILES:
        raise HTTPException(422, f"a session holds at most {MAX_FILES} files")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(body.text, encoding="utf-8", newline="\n")
    root.touch()
    return {"ok": True}


@app.delete("/api/play/files")
def delete(path: str, request: Request) -> dict:
    root = session_dir(request.cookies.get(COOKIE))
    if not EDITABLE.match(path):
        raise HTTPException(422, "only policies, agents, workflows and scenarios can be deleted")
    (root / path).unlink(missing_ok=True)
    return {"ok": True}


@app.post("/api/play/validate")
def validate(request: Request) -> dict:
    return action(session_dir(request.cookies.get(COOKIE)), "validate")


@app.post("/api/play/simulate")
def simulate(request: Request) -> dict:
    return action(session_dir(request.cookies.get(COOKIE)), "simulate")


@app.get("/api/play/inventory")
def inventory(request: Request) -> dict:
    return action(session_dir(request.cookies.get(COOKIE)), "inventory")


@app.get("/api/play/workflow")
def workflow(request: Request) -> dict:
    return action(session_dir(request.cookies.get(COOKIE)), "workflow")


@app.post("/api/play/evidence")
def evidence(request: Request) -> dict:
    return action(session_dir(request.cookies.get(COOKIE)), "evidence")


class Run(BaseModel):
    case_id: str = Field(max_length=20)


def _gate(email: str) -> None:
    if not RUN_ENABLED:
        raise HTTPException(503, "live runs are not switched on yet; validate and simulate work")
    if not email:
        raise HTTPException(403, "email_required")


@app.post("/api/play/run")
def run(body: Run, request: Request, x_play_email: str = Header(default=""),
        x_play_ip: str = Header(default="")) -> dict:
    _gate(x_play_email)
    root = session_dir(request.cookies.get(COOKIE))
    if body.case_id not in CASES:
        raise HTTPException(422, f"pick one of the example cases: {', '.join(CASES)}")
    who = _who(x_play_email, x_play_ip)
    with _lock:
        if busy(root.name):
            raise HTTPException(409, "your last run is still going")
        if sum(1 for w in _live.values() if w["proc"].poll() is None) >= MAX_LIVE:
            raise HTTPException(503, "the playground is busy; try again in a minute")
        if runs_left(who) <= 0:
            raise HTTPException(429, f"that is today's {RUNS_PER_DAY} runs; come back tomorrow")
        count_run(who)
        run_id = f"wf-{secrets.token_hex(6)}"
        start_worker(root, run_id, ["run", str(root), run_id, body.case_id])
    return {"run_id": run_id, "runs_left": runs_left(who)}


@app.get("/api/play/runs")
def runs(request: Request) -> dict:
    root = session_dir(request.cookies.get(COOKIE))
    base = root / ".keelspec" / "workflows"
    out = []
    for p in sorted(base.glob("wf-*/run.json")):
        try:
            rec = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        out.append({k: rec.get(k) for k in ("run_id", "outcome", "started_at", "path")})
    return {"runs": out}


@app.get("/api/play/runs/{run_id}")
def run_status(run_id: str, request: Request) -> dict:
    root = session_dir(request.cookies.get(COOKIE))
    if not RUN_ID.match(run_id):
        raise HTTPException(404, "no such run")
    sys.path.insert(0, str(HERE))
    import worker
    w = _live.get(run_id)
    running = bool(w and w["proc"].poll() is None)
    rec = worker.status(root, run_id)
    if not running and rec.get("outcome") in ("starting", "running") and             run_id not in _live and time.time() - _started_at(root, run_id) > 5:
        # The worker died without finishing its record.
        rec["outcome"] = "error"
        rec["error"] = "the run stopped unexpectedly; try again"
    rec["running"] = running
    return rec


def _started_at(root: pathlib.Path, run_id: str) -> float:
    marker = root / ".keelspec" / "workflows" / run_id
    try:
        return marker.stat().st_mtime
    except OSError:
        return (root / ".keelspec-worker.log").stat().st_mtime             if (root / ".keelspec-worker.log").exists() else 0.0


class Decision(BaseModel):
    approval_run: str = Field(max_length=64)
    step: int
    decision: str = Field(pattern="^(approve|reject)$")


@app.post("/api/play/runs/{run_id}/decide")
def decide(run_id: str, body: Decision, request: Request,
           x_play_email: str = Header(default="")) -> dict:
    _gate(x_play_email)
    root = session_dir(request.cookies.get(COOKIE))
    if not RUN_ID.match(run_id) or not AGENT_RUN.match(body.approval_run):
        raise HTTPException(404, "no such run")
    if not (root / ".keelspec" / "workflows" / run_id / "run.json").exists():
        raise HTTPException(404, "no such run")
    sys.path.insert(0, str(HERE))
    import worker
    with _lock:
        if busy(root.name):
            raise HTTPException(409, "the run is still going")
        if sum(1 for w in _live.values() if w["proc"].poll() is None) >= MAX_LIVE:
            raise HTTPException(503, "the playground is busy; try again in a minute")
        try:
            req = worker.decide(root, body.approval_run, body.step, body.decision)
        except (KeyError, ValueError) as exc:
            raise HTTPException(409, str(exc).strip("'\"")) from None
        start_worker(root, run_id, ["resume", str(root), run_id])
    return {"ok": True, "status": req["status"]}


# ── the factory ──────────────────────────────────────────────────────────────
# The factory line over a throwaway repository, with the visitor's settings. It
# needs no session and no email: no model is called. Each run takes a CPU for
# several seconds, so runs are capped per IP per day and at FACTORY_LIVE at once.
class FactoryRun(BaseModel):
    settings: dict = Field(default_factory=dict)


@app.post("/api/play/factory")
def factory(body: FactoryRun, x_play_ip: str = Header(default="")) -> dict:
    settings = json.dumps(body.settings)
    if len(settings) > 4000:
        raise HTTPException(422, "those settings are too long")
    who = [f"f:{x_play_ip}"] if x_play_ip else ["f:unknown"]
    if runs_left(who, FACTORY_PER_DAY) <= 0:
        raise HTTPException(429, f"that is today's {FACTORY_PER_DAY} factory runs; "
                                 "come back tomorrow")
    if not _factory_slots.acquire(blocking=False):
        raise HTTPException(503, "the factory is busy; try again in a few seconds")
    try:
        count_run(who)
        DATA.mkdir(parents=True, exist_ok=True)
        try:
            done = subprocess.run([sys.executable, str(HERE / "worker.py"), "factory",
                                   str(DATA), settings], capture_output=True, text=True,
                                  timeout=FACTORY_SECONDS, env=_env(False), cwd=DATA)
        except subprocess.TimeoutExpired:
            raise HTTPException(504, f"the line took longer than {FACTORY_SECONDS} s") from None
    finally:
        _factory_slots.release()
    try:
        out = json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise HTTPException(500, f"the factory failed: {done.stderr.strip()[-600:]}") from None
    if "refused" in out:
        raise HTTPException(422, out["refused"])
    out["runs_left"] = runs_left(who, FACTORY_PER_DAY)
    return out
