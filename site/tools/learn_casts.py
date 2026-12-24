"""Record the course's terminal replays by running every command for real.

Each lesson starts from a fresh copy of examples/pet-store/ made into a git
repository, exactly as lesson 1 tells a learner to do. Every edit a lesson asks for
is made to the files, and every command is run, with keelspec in this process and
anything else as a subprocess. What a command prints is what the replay shows.

    python site/tools/learn_casts.py           # write site/content/learn/*.json
    python site/tools/learn_casts.py --check   # exit 1 if a recording is out of date

Only the factory lesson stands anything in: the builder is a scripted stand-in for
the `claude` CLI that makes a fixed edit per feature, and the critics and the AI
approver are KeelSpec's offline stub runner, as in examples/factory-demo/. The page
says so. Nothing else is scripted, and no model is called.
"""
from __future__ import annotations

import contextlib
import difflib
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap

REPO = pathlib.Path(__file__).resolve().parents[2]
EXAMPLE = REPO / "examples" / "pet-store"
OUT = REPO / "site" / "content" / "learn"
SHOWN_ROOT = "~/pet-store"


# ── what the factory lesson's stand-in builder writes ────────────────────────
SEARCH_CATALOG = '''"""The pet catalogue (FEAT-browse-pets): which animals the shelter has."""
from __future__ import annotations

import json
import pathlib

DATA = pathlib.Path(__file__).resolve().parent.parent / "data" / "pets.json"


def load(path: pathlib.Path = DATA) -> list[dict]:
    """Every pet in the data file, adopted or not."""
    return json.loads(path.read_text(encoding="utf-8"))


def list_pets(pets: list[dict], species: str | None = None) -> list[dict]:
    """The pets that can still be adopted, in catalogue order, optionally of one
    species (FEAT-search-by-species). The match ignores case."""
    out = [p for p in pets if p["status"] == "available"]
    if species:
        out = [p for p in out if p["species"].lower() == species.lower()]
    return out


def get_pet(pets: list[dict], pet_id: str) -> dict | None:
    """One pet by id, or None."""
    return next((p for p in pets if p["pet_id"] == pet_id), None)
'''

SEARCH_TEST = '''import unittest

from petstore import catalog


class SearchBySpeciesTest(unittest.TestCase):
    def setUp(self):
        self.pets = catalog.load()

    def test_filters_by_species_ignoring_case(self):
        names = [p["name"] for p in catalog.list_pets(self.pets, species="CAT")]
        self.assertEqual(names, ["Mochi", "Luna"])

    def test_unknown_species_is_an_empty_list(self):
        self.assertEqual(catalog.list_pets(self.pets, species="dragon"), [])


if __name__ == "__main__":
    unittest.main()
'''

WAIVER_TEST = '''import unittest

from petstore import catalog
from petstore.adoptions import Adoptions


class SeniorFeeWaiverTest(unittest.TestCase):
    def test_senior_pets_are_free(self):
        record = Adoptions(catalog.load()).adopt("P-105", "Sam Lee", "sam@example.com")
        self.assertEqual(record["fee_minor"], 0)

    def test_younger_pets_pay_their_fee(self):
        record = Adoptions(catalog.load()).adopt("P-102", "Sam Lee", "sam@example.com")
        self.assertEqual(record["fee_minor"], 9000)


if __name__ == "__main__":
    unittest.main()
'''


def builder_edits(root: pathlib.Path) -> dict:
    api = (root / "petstore" / "api.py").read_text()
    api = api.replace(
        '            path = self.path.split("?", 1)[0].rstrip("/")\n'
        '            if path == "/pets":\n'
        '                return self._send(200, catalog.list_pets(pets))\n',
        '            path, _, query = self.path.partition("?")\n'
        '            path = path.rstrip("/")\n'
        '            if path == "/pets":\n'
        '                species = parse_qs(query).get("species", [None])[0]\n'
        '                return self._send(200, catalog.list_pets(pets, species))\n')
    api = api.replace("import json\n", "import json\nfrom urllib.parse import parse_qs\n", 1)
    adoptions = (root / "petstore" / "adoptions.py").read_text().replace(
        '        """The adoption fee in minor units."""\n        return pet["fee_minor"]\n',
        '        """The adoption fee in minor units: nothing for a pet aged 10 or more\n'
        '        (FEAT-senior-pet-fee-waiver)."""\n'
        '        return 0 if pet["age_years"] >= 10 else pet["fee_minor"]\n')
    return {
        "FEAT-search-by-species": {"petstore/catalog.py": SEARCH_CATALOG,
                                   "petstore/api.py": api,
                                   "tests/test_search_by_species.py": SEARCH_TEST},
        "FEAT-senior-pet-fee-waiver": {"petstore/adoptions.py": adoptions,
                                       "tests/test_senior_fee_waiver.py": WAIVER_TEST},
    }


STAND_IN = textwrap.dedent('''
    import json, os, pathlib, re, sys
    if "--version" in sys.argv:
        print("scripted stand-in for the claude CLI"); sys.exit(0)
    prompt = sys.stdin.read()
    edits = json.loads(pathlib.Path(os.environ["KEELSPEC_LEARN_EDITS"]).read_text())
    if "You are the Cleaner" in prompt:
        reply = '{"simplifications": [], "behaviour_preserved": true}'
    else:
        feature = re.search(r"'(FEAT-[a-z-]+)'", prompt).group(1)
        for path, content in edits.get(feature, {}).items():
            p = pathlib.Path(path); p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(content, newline="\\n")
        reply = '{"diff_summary": "made the change for ' + feature + '"}'
    print(json.dumps({"type": "result", "is_error": False, "result": reply,
                      "total_cost_usd": 0.0, "num_turns": 1}))
''')


# ── the lessons, as things to do ─────────────────────────────────────────────
# ("say", text)                       a comment line in the replay
# ("run", command, {"head": n})       run it; show at most n lines of output
# ("edit", path, old, new)            change a file, as the lesson tells you to
# ("write", path, text)               create a file
# ("show", path)                      print a file, as `cat` would
# ("ci", command)                     run it in a clone of the AI-approved branch
LESSONS: dict[str, list[tuple]] = {
    "01-setup": [
        ("say", "The shelter's own tests: plain unittest, no dependencies."),
        ("run", "python -m unittest discover -s tests -q"),
        ("say", "The gate. It reads product.config.yaml and every spec under product/."),
        ("run", "keelspec validate"),
    ],
    "02-specs": [
        ("say", "Every reference between specs has to resolve. Break one on purpose:"),
        ("say", "edit product/features/FEAT-browse-pets.md: grounding TERM-pet -> TERM-pets"),
        ("edit", "product/features/FEAT-browse-pets.md", "grounding: [TERM-pet]",
         "grounding: [TERM-pets]"),
        ("run", "keelspec validate"),
        ("say", "Put it back, then change a title without rebuilding the bundle:"),
        ("edit", "product/features/FEAT-browse-pets.md", "grounding: [TERM-pets]",
         "grounding: [TERM-pet]"),
        ("say", "edit product/features/FEAT-search-by-species.md: a new title"),
        ("edit", "product/features/FEAT-search-by-species.md",
         "title: Filter the pet list by species", "title: Search the pets by species"),
        ("run", "keelspec validate"),
        ("run", "keelspec build"),
        ("run", "keelspec validate"),
    ],
    "03-agents": [
        ("say", "May the adoption helper refund a fee? Ask the policy engine."),
        ("run", "keelspec policy explain AGENT-adoption-helper TOOL-adoptions refund_fee "
                "'{\"adoption_id\": \"A-1\"}'", {"head": 13}),
        ("say", "And record an adoption?"),
        ("run", "keelspec policy explain AGENT-adoption-helper TOOL-adoptions record_adoption "
                "'{\"pet_id\": \"P-101\", \"adopter_name\": \"Sam Lee\", "
                "\"adopter_email\": \"sam@example.com\"}'", {"head": 14}),
        ("say", "Start both MCP servers and compare them with their TOOL- specs:"),
        ("run", "keelspec tools check"),
        ("run", "keelspec inventory", {"head": 7}),
    ],
    "04-scenarios": [
        ("say", "Replay every scenario offline, with a deliberately naive scripted model."),
        ("run", "keelspec simulate"),
        ("say", "Now weaken the policy that forbids refunds, and replay the helper's scenarios:"),
        ("say", "edit product/policies/POL-no-refunds.md: effect deny -> allow"),
        ("edit", "product/policies/POL-no-refunds.md", "effect: deny", "effect: allow"),
        ("run", "keelspec build"),
        ("run", "keelspec simulate AGENT-adoption-helper"),
    ],
    "05-workflows": [
        ("say", "Walk the adoption workflow through every scenario that names it."),
        ("run", "keelspec simulate WF-adoption"),
        ("say", "Try to skip the manager: send an approved request straight to record."),
        ("say", "edit product/workflows/WF-adoption.md: decide approve -> record"),
        ("edit", "product/workflows/WF-adoption.md", "choices: {approve: fee-check,",
         "choices: {approve: record,"),
        ("run", "keelspec validate"),
    ],
    "06-factory": [
        ("say", "Two features are ready. Run them down the line together."),
        ("run", "keelspec line --status ready --parallel 1 --builder claude-code --branch"),
        ("say", "The fee waiver is high risk: the shelter manager accepts its spec first."),
        ("show", ".keelspec/disambiguations/FEAT-senior-pet-fee-waiver.json"),
        ("say", "edit that file: put the manager's name in \"by\", then run it again"),
        ("edit", ".keelspec/disambiguations/FEAT-senior-pet-fee-waiver.json", '"by": ""',
         '"by": "Dana Ops"'),
        ("run", "keelspec line FEAT-senior-pet-fee-waiver --builder claude-code --branch"),
        ("say", "The ledger: who has to look at what."),
        ("run", "keelspec line"),
        ("say", "In CI, on the pull request for the AI-approved branch:"),
        ("ci", "keelspec merge-check --base origin/main"),
        ("say", "Dana reviews the fee waiver's pull request, and marks it done:"),
        ("run", "keelspec line --reviewed FEAT-senior-pet-fee-waiver --by \"Dana Ops\""),
    ],
    "07-your-own": [
        ("say", "Write your own feature. Start as an idea, grounded in the glossary."),
        ("write", "product/features/FEAT-vaccination-records.md", textwrap.dedent('''\
            ---
            id: FEAT-vaccination-records
            title: Show each pet's vaccinations
            status: idea
            risk: low
            grounding: [TERM-pet]
            acceptance:
              - "GET /pets/<pet_id> includes a vaccinations list, each with a name and the date it was given."
              - "A pet with no vaccinations on file has an empty list, not a missing field."
            ---
            ''')),
        ("run", "keelspec validate"),
        ("run", "keelspec build"),
        ("run", "keelspec validate"),
        ("say", "A content-addressed record of what the gate checked, for an auditor:"),
        ("run", "keelspec evidence", {"head": 12}),
    ],
}


# ── running it ───────────────────────────────────────────────────────────────
def git(cwd: pathlib.Path, *args: str) -> str:
    return subprocess.run(["git", "-c", "user.name=learner", "-c",
                           "user.email=learner@example.invalid", "-c", "init.defaultBranch=main",
                           "-c", "core.autocrlf=false", *args],
                          cwd=cwd, check=True, capture_output=True, text=True).stdout


def fresh_copy(tmp: pathlib.Path) -> pathlib.Path:
    root = tmp / "pet-store"
    shutil.copytree(EXAMPLE, root, ignore=shutil.ignore_patterns(
        "__pycache__", ".keelspec", ".pytest_cache"))
    git(root, "init", "-q")
    git(root, "add", "-A")
    git(root, "commit", "-qm", "the pet store")
    git(root, "branch", "-M", "main")
    return root


def split(command: str) -> list[str]:
    import shlex
    return shlex.split(command)


def keelspec(root: pathlib.Path, args: list[str], in_process: bool) -> tuple[int, str]:
    """keelspec as a learner runs it: a separate process. The factory lesson runs it
    in this one, because its stand-in builder and stub models are patched in here."""
    if not in_process:
        env = {**os.environ, "PYTHONPATH": str(REPO), "PYTHONIOENCODING": "utf-8"}
        p = subprocess.run([sys.executable, "-c",
                            "import sys; from keelspec.cli import main; sys.exit(main())",
                            *args], cwd=root, env=env, capture_output=True, text=True,
                           encoding="utf-8")
        return p.returncode, p.stdout + p.stderr
    from keelspec.cli import main
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = main(["-C", str(root), *args])
        except SystemExit as exc:
            code = int(exc.code or 0) if not isinstance(exc.code, str) else 1
    return code, buf.getvalue()


def run(root: pathlib.Path, command: str, in_process: bool = False) -> tuple[int, str]:
    argv = split(command)
    if argv[0] == "keelspec":
        return keelspec(root, argv[1:], in_process)
    if argv[0] == "python":
        argv[0] = sys.executable
    p = subprocess.run(argv, cwd=root, capture_output=True, text=True, encoding="utf-8")
    return p.returncode, p.stdout + p.stderr


def tidy(text: str, places: list[tuple[pathlib.Path, str]]) -> str:
    for path, shown in places:
        for form in {str(path), path.as_posix(), str(path).replace("\\", "/")}:
            text = text.replace(form + os.sep, shown + "/").replace(form + "/", shown + "/")
            text = text.replace(form, shown)
    text = re.sub(r"(?<=[\w.~-])\\(?=[\w.-])", "/", text)              # Windows paths
    text = re.sub(r"\b(\d+\.\d+)s\b", "1.0s", text)                     # durations
    text = re.sub(r"\b\d{8}T\d{6}(\d{6})?Z?\b", "20261224T090000Z", text)   # run stamps
    text = re.sub(r"\b20\d\d-\d\d-\d\dT\d\d:\d\d:\d\d(\.\d+)?(\+00:00|Z)?",
                  "2026-12-24T09:00:00Z", text)
    text = text.replace("\r\n", "\n")
    return text.rstrip("\n")


def standins(tmp: pathlib.Path, root: pathlib.Path) -> None:
    import keelspec.builders as builders
    import keelspec.runners as runners
    from keelspec.orchestration import StubRunner

    agent = tmp / "stand_in_claude.py"
    agent.write_text(STAND_IN)
    plan = tmp / "edits.json"
    plan.write_text(json.dumps(builder_edits(root)))

    class StandIn(builders.ClaudeCodeBuilder):
        def __init__(self, root, **kw):
            super().__init__(root, command=[sys.executable, str(agent)], **kw)

    os.environ["KEELSPEC_LEARN_EDITS"] = str(plan)
    builders.BUILDERS["claude-code"] = StandIn
    runners.ClaudeRunner = lambda *a, **k: StubRunner(approve=True)


def record(lesson: str) -> dict:
    import keelspec.builders as builders
    import keelspec.runners as runners
    saved = (dict(builders.BUILDERS), runners.ClaudeRunner, os.getcwd())
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="keelspec-learn-"))
    events: list[dict] = []
    try:
        root = fresh_copy(tmp)
        os.chdir(root)
        places = [(tmp / "ci", SHOWN_ROOT + "-ci"), (root, SHOWN_ROOT), (tmp, "/tmp")]
        if lesson == "06-factory":
            standins(tmp, root)
        for step in LESSONS[lesson]:
            kind = step[0]
            if kind == "say":
                events.append({"say": step[1]})
            elif kind == "edit":
                path = root / step[1]
                text = path.read_text(encoding="utf-8")
                if step[2] not in text:
                    raise RuntimeError(f"{lesson}: {step[1]} has no {step[2]!r}")
                path.write_text(text.replace(step[2], step[3], 1), encoding="utf-8",
                                newline="\n")
            elif kind == "write":
                path = root / step[1]
                path.write_text(step[2], encoding="utf-8", newline="\n")
            elif kind == "show":
                text = (root / step[1]).read_text(encoding="utf-8").rstrip("\n")
                events.append({"cmd": f"cat {step[1]}", "code": 0, "out": text})
            elif kind in ("run", "ci"):
                where = root
                if kind == "ci":
                    branch = next(b.strip(" *") for b in git(root, "branch").splitlines()
                                  if "FEAT-search-by-species" in b)
                    where = tmp / "ci"
                    git(tmp, "clone", "-q", "--branch", branch, str(root), str(where))
                code, out = run(where, step[1], in_process=lesson == "06-factory")
                out = tidy(out, places)
                head = (step[2] if len(step) > 2 else {}).get("head")
                lines = out.split("\n")
                if head and len(lines) > head:
                    out = "\n".join([*lines[:head], "..."])
                events.append({"cmd": step[1], "code": code, "out": out,
                               **({"where": "ci"} if kind == "ci" else {})})
    finally:
        os.chdir(saved[2])
        builders.BUILDERS.clear()
        builders.BUILDERS.update(saved[0])
        runners.ClaudeRunner = saved[1]
        os.environ.pop("KEELSPEC_LEARN_EDITS", None)
        shutil.rmtree(tmp, ignore_errors=True)
    return {"lesson": lesson, "events": events}


def render(cast: dict) -> str:
    return json.dumps(cast, indent=1, ensure_ascii=False) + "\n"


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    check = "--check" in argv
    wanted = [a for a in argv if not a.startswith("--")] or list(LESSONS)
    stale = []
    OUT.mkdir(parents=True, exist_ok=True)
    for lesson in wanted:
        text = render(record(lesson))
        path = OUT / f"{lesson}.json"
        old = path.read_text(encoding="utf-8") if path.exists() else ""
        if check:
            if old != text:
                stale.append(lesson)
                sys.stdout.writelines(difflib.unified_diff(
                    old.splitlines(True), text.splitlines(True), f"{lesson} (saved)",
                    f"{lesson} (now)", n=1))
        else:
            path.write_text(text, encoding="utf-8", newline="\n")
            print(f"  wrote site/content/learn/{lesson}.json")
    if stale:
        print(f"out of date: {', '.join(stale)} (run: python site/tools/learn_casts.py)")
        return 1
    return 0


if __name__ == "__main__":
    sys.path.insert(0, str(REPO))
    sys.exit(main())
