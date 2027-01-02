"""FEAT-slop-signals: duplication, hidden failures and hollow tests, counted per change.

Units for each signal on a real git repository, the limits and tier rules, the
mutation evidence kind and its binding, the trends, and the line end to end with the
fake builder and stub critics from test_factory.py. Nothing here calls a model or a
real mutation tool.
"""
# ruff: noqa: F811  (the shared fixtures from test_factory are parameters here)
from __future__ import annotations

import json
import subprocess

import pytest
from test_factory import CLEAN_OK, _git, _orchestrate, agent, line_env, repo  # noqa: F401

from keelspec import gate_evidence as G
from keelspec import metrics, slop
from keelspec.config import Delivery, EvidenceSource, RiskTier, Slop, TierSlop
from keelspec.orchestration import LENS_NAMES

BLOCK = """\
def reconcile(ledger, payouts):
    settled = [p for p in payouts if p.status == "settled"]
    totals = {}
    for p in settled:
        totals[p.merchant] = totals.get(p.merchant, 0) + p.amount
    missing = [m for m in totals if m not in ledger]
    return totals, missing
"""


def _repo(tmp_path, files: dict[str, str]):
    root = tmp_path / "r"
    root.mkdir()
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    _git(root, "init", "-q")
    _git(root, "add", "-A")
    _git(root, "commit", "-qm", "base")
    return root


def _change(root, files: dict[str, str | None]):
    for rel, text in files.items():
        path = root / rel
        if text is None:
            path.unlink()
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return slop.analyse(root)


def _hits(analysis, signal):
    return [(h["file"], h["line"]) for h in analysis["findings"] if h["signal"] == signal]


# ── the diff ─────────────────────────────────────────────────────────────────
def test_the_diff_is_read_with_line_numbers():
    text = ("diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -3,2 +3,3 @@\n"
            "-old\n-gone\n+new\n+more\n+again\n"
            "diff --git a/n.py b/n.py\nnew file mode 100644\n--- /dev/null\n+++ b/n.py\n"
            "@@ -0,0 +1 @@\n+hello\n")
    x, n = slop.parse_diff(text)
    assert x.path == "x.py" and x.removed == [(3, "old"), (4, "gone")]
    assert x.added == [(3, "new"), (4, "more"), (5, "again")]
    assert n.old_path is None and n.added == [(1, "hello")]


# ── the signals ──────────────────────────────────────────────────────────────
def test_a_copied_block_is_duplication_and_a_header_or_imports_are_not(tmp_path):
    header = "# Copyright Acme. All rights reserved.\n# Licensed under the Acme licence.\n"
    imports = "import os\nimport sys\nimport json\nimport re\nimport time\nimport math\n"
    root = _repo(tmp_path, {"src/a.py": header + imports + BLOCK, "src/b.py": "X = 1\n"})
    out = _change(root, {"src/c.py": header + imports + "\n\nY = 2\n"})
    assert out["counts"]["duplicate_blocks"] == 0
    out = _change(root, {"src/c.py": header + imports + BLOCK.replace("reconcile", "again")
                         .replace("    ", "        ")})
    assert out["counts"]["duplicate_blocks"] == 1           # whitespace does not hide it
    assert _hits(out, "duplicate_blocks")[0][0] == "src/c.py"


def test_a_block_added_twice_in_one_change_counts_once(tmp_path):
    root = _repo(tmp_path, {"src/a.py": "X = 1\n"})
    out = _change(root, {"src/b.py": BLOCK, "src/c.py": BLOCK.replace("reconcile", "r2")})
    assert out["counts"]["duplicate_blocks"] == 1
    assert _hits(out, "duplicate_blocks") == [("src/c.py", 2)]


def test_a_short_repeat_is_not_a_block(tmp_path):
    root = _repo(tmp_path, {"src/a.py": BLOCK})
    out = _change(root, {"src/b.py": "\n".join(BLOCK.splitlines()[1:4]) + "\n"})
    assert out["counts"]["duplicate_blocks"] == 0


@pytest.mark.parametrize("handler,hit", [
    ("    except Exception:\n        pass\n", True),
    ("    except:\n        return None\n", True),
    ("    except Exception as exc:\n        log.warning('x %s', exc)\n", True),
    ("    except Exception: pass\n", True),
    ("    except Exception as exc:\n        log.error('x')\n        raise\n", False),
    ("    except ValueError:\n        return None\n", False),
    ("    except Exception as exc:\n        return fallback(exc)\n", False),
])
def test_python_catch_alls_that_hide_a_failure(tmp_path, handler, hit):
    root = _repo(tmp_path, {"src/a.py": "X = 1\n"})
    out = _change(root, {"src/a.py": "def f():\n    try:\n        go()\n" + handler})
    assert out["counts"]["error_masking"] == (1 if hit else 0), handler


def test_suppress_and_javascript_catches(tmp_path):
    root = _repo(tmp_path, {"src/a.py": "X = 1\n", "web/a.ts": "export const x = 1;\n"})
    out = _change(root, {
        "src/a.py": "import contextlib\nwith contextlib.suppress(Exception):\n    go()\n",
        "web/a.ts": ("try { go(); } catch (e) {}\n"
                     "try {\n  go();\n} catch (err) {\n  console.log(err);\n}\n"
                     "try {\n  go();\n} catch (err) {\n  throw new Wrapped(err);\n}\n"
                     "load().catch(() => {});\n"),
    })
    assert out["counts"]["error_masking"] == 4
    assert ("web/a.ts", 7) not in _hits(out, "error_masking")


def test_stubs_and_markers(tmp_path):
    root = _repo(tmp_path, {"src/a.py": "X = 1\n"})
    out = _change(root, {"src/a.py": (
        "import abc\n"
        "def todo():\n    pass\n"
        "def later():\n    raise NotImplementedError\n"
        "class Base(abc.ABC):\n    @abc.abstractmethod\n    def run(self):\n        ...\n"
        "def real():\n    return 1  # TODO: cache this\n"
        "def doc():\n    \"\"\"Explains the TODO convention and NotImplementedError.\"\"\"\n"
        "    return 2\n")})
    assert sorted(line for _, line in _hits(out, "stubs")) == [2, 5, 11]


def test_deleted_tests_but_not_moved_ones(tmp_path):
    tests = ("def test_one():\n    assert f() == 1\n\n"
             "def test_two():\n    assert f() == 2\n\n"
             "def test_three():\n    assert f() == 3\n")
    root = _repo(tmp_path, {"tests/test_a.py": tests})
    out = _change(root, {
        "tests/test_a.py": "def test_one():\n    assert f() == 1\n",
        "tests/test_b.py": "def test_two():\n    assert f() == 2\n",
    })
    assert out["counts"]["tests_deleted"] == 1
    assert _hits(out, "tests_deleted") == [("tests/test_a.py", 7)]


def test_assertions_weakened_in_an_existing_test(tmp_path):
    root = _repo(tmp_path, {"tests/test_a.py": (
        "def test_total():\n    r = total([1, 2])\n    assert r == 3\n    assert r > 0\n")})
    out = _change(root, {"tests/test_a.py": (
        "def test_total():\n    r = total([1, 2])\n    assert r is not None\n    assert r > 0\n")})
    assert out["counts"]["assertions_weakened"] == 1
    # Rewording an assertion at the same strength is not weakening.
    out = _change(root, {"tests/test_a.py": (
        "def test_total():\n    r = total([1, 2])\n    assert 3 == r\n    assert r > 0\n")})
    assert out["counts"]["assertions_weakened"] == 0


@pytest.mark.parametrize("body,hollow", [
    ("    r = total([1])\n    assert r is not None\n", True),
    ("    total([1])\n", True),
    ("    r = total([1])\n    assert r\n", True),
    ("    r = total([1])\n    assert r == 1\n", False),
    ("    with pytest.raises(ValueError):\n        total(None)\n", False),
    ("    check_total(total([1]))\n", False),
    ("    assert is_valid(total([1]))\n", False),
])
def test_hollow_new_tests(tmp_path, body, hollow):
    root = _repo(tmp_path, {"tests/test_a.py": "X = 1\n"})
    out = _change(root, {"tests/test_a.py": "def test_new():\n" + body})
    assert out["counts"]["hollow_tests"] == (1 if hollow else 0), body


def test_hollow_javascript_tests(tmp_path):
    root = _repo(tmp_path, {"web/a.test.ts": "export {};\n"})
    out = _change(root, {"web/a.test.ts": (
        "it('loads', () => {\n  expect(load()).toBeDefined();\n});\n"
        "it('totals', () => {\n  expect(total([1])).toBe(1);\n});\n")})
    assert _hits(out, "hollow_tests") == [("web/a.test.ts", 1)]


@pytest.mark.parametrize("path,test_file", [
    ("supabase/functions/_shared/ai_test.ts", True),          # Deno
    ("lib/parse_test.js", True),
    ("ios/AppTests/CampaignTests.swift", True),               # XCTest
    ("ios/App/Campaign.swift", False),
    ("src/latest.ts", False),
    ("src/contest.ts", False),
])
def test_deno_and_swift_test_files(path, test_file):
    assert slop.is_test_file(path) is test_file


DENO = """\
import { assertEquals } from "jsr:@std/assert";
Deno.test("totals add up", () => {
  assertEquals(total([1, 2]), 3);
});
Deno.test("an empty list is zero", () => {
  assertEquals(total([]), 0);
});
"""


def test_a_deleted_deno_test_and_a_weakened_deno_assertion(tmp_path):
    root = _repo(tmp_path, {"fn/total_test.ts": DENO})
    out = _change(root, {"fn/total_test.ts": DENO.split('Deno.test("an empty')[0]})
    assert _hits(out, "tests_deleted") == [("fn/total_test.ts", 5)]
    out = _change(root, {"fn/total_test.ts": DENO.replace(
        "assertEquals(total([1, 2]), 3);", "assertExists(total([1, 2]));")})
    assert out["counts"]["assertions_weakened"] == 1
    out = _change(root, {"fn/total_test.ts": DENO.replace(
        "assertEquals(total([1, 2]), 3);", "assertEquals(3, total([1, 2]));")})
    assert out["counts"]["assertions_weakened"] == 0


@pytest.mark.parametrize("body,hollow", [
    ('  assertEquals(total([1]), 1);\n', False),
    ('  await assertRejects(() => load("x"));\n', False),
    ('  assertExists(total([1]));\n', True),
    ('  assert(total);\n', True),
    ('  total([1]);\n', True),
])
def test_hollow_deno_tests(tmp_path, body, hollow):
    root = _repo(tmp_path, {"fn/a_test.ts": "export {};\n"})
    out = _change(root, {"fn/a_test.ts": 'Deno.test("new", async () => {\n' + body + "});\n"})
    assert out["counts"]["hollow_tests"] == (1 if hollow else 0), body


SWIFT = """\
import XCTest
final class TotalTests: XCTestCase {
    func testTotals() {
        XCTAssertEqual(total([1, 2]), 3)
    }
    func testEmpty() {
        XCTAssertEqual(total([]), 0)
    }
}
"""


def test_a_deleted_xctest_and_a_weakened_swift_assertion(tmp_path):
    root = _repo(tmp_path, {"ios/AppTests/TotalTests.swift": SWIFT})
    out = _change(root, {"ios/AppTests/TotalTests.swift": SWIFT.replace(
        "    func testEmpty() {\n        XCTAssertEqual(total([]), 0)\n    }\n", "")})
    assert _hits(out, "tests_deleted") == [("ios/AppTests/TotalTests.swift", 6)]
    out = _change(root, {"ios/AppTests/TotalTests.swift": SWIFT.replace(
        "XCTAssertEqual(total([1, 2]), 3)", "XCTAssertNotNil(total([1, 2]))")})
    assert out["counts"]["assertions_weakened"] == 1


@pytest.mark.parametrize("test,hollow", [
    ("    func testNew() {\n        XCTAssertEqual(total([1]), 1)\n    }\n", False),
    ("    func testNew() {\n        XCTAssertNotNil(total([1]))\n    }\n", True),
    ("    func testNew() {\n        XCTAssertTrue(ok)\n    }\n", True),
    ("    func testNew() {\n        XCTAssertTrue(total([1]) == 1)\n    }\n", False),
    ("    func testNew() throws {\n        _ = try load()\n    }\n", True),
    ("    @Test func totals() {\n        #expect(total([1]) == 1)\n    }\n", False),
    ("    @Test func loads() {\n        #expect(load() != nil)\n    }\n", True),
    ("    func helper() {\n        print(1)\n    }\n", False),
])
def test_hollow_swift_tests(tmp_path, test, hollow):
    root = _repo(tmp_path, {"ios/AppTests/NewTests.swift": "import XCTest\n"})
    out = _change(root, {"ios/AppTests/NewTests.swift": (
        "import XCTest\nfinal class NewTests: XCTestCase {\n" + test + "}\n")})
    assert out["counts"]["hollow_tests"] == (1 if hollow else 0), test


@pytest.mark.parametrize("handler,hit", [
    ("} catch {\n}\n", True),
    ("} catch {\n    print(error)\n}\n", True),
    ("} catch let err {\n    return nil\n}\n", True),
    ("} catch {\n    throw Wrapped(error)\n}\n", False),
    ("} catch {\n    lastError = error.localizedDescription\n}\n", False),
    ("} catch is CancellationError {\n    return nil\n}\n", False),
])
def test_swift_catch_alls_that_hide_a_failure(tmp_path, handler, hit):
    root = _repo(tmp_path, {"ios/App/Load.swift": "let x = 1\n"})
    out = _change(root, {"ios/App/Load.swift": "func f() -> Int? {\ndo {\n    try go()\n"
                                                + handler + "return 1\n}\n"})
    assert out["counts"]["error_masking"] == (1 if hit else 0), handler


def test_moved_and_churned_lines(tmp_path):
    root = _repo(tmp_path, {"src/a.py": BLOCK, "src/b.py": "X = 1\n"})
    out = _change(root, {"src/a.py": "X = 2\n", "src/b.py": "X = 1\n" + BLOCK})
    st = out["stats"]
    assert st["moved_lines"] == 7 and st["removed_lines"] == 7
    assert st["churned_lines"] == 7               # the base commit is from today
    assert out["counts"]["duplicate_blocks"] == 0   # moved, not copied


def test_the_record_holds_locations_not_code(tmp_path):
    root = _repo(tmp_path, {"src/a.py": "X = 1\n"})
    out = _change(root, {"src/a.py": "def f():\n    try:\n        go('SECRET-CODE')\n"
                                     "    except Exception:\n        pass\n"})
    assert "SECRET-CODE" not in json.dumps(out)
    assert out["findings"] == [{"signal": "error_masking", "file": "src/a.py", "line": 4}]


def test_without_git_history_there_is_nothing_to_compare(tmp_path):
    with pytest.raises(ValueError, match="no git history"):
        slop.analyse(tmp_path)


# ── limits and tiers ─────────────────────────────────────────────────────────
def _analysis(**counts):
    return {"counts": {**dict.fromkeys(slop.SIGNALS, 0), **counts}, "findings": [],
            "stats": {}}


def test_every_signal_warns_unless_the_tier_blocks_it():
    out = slop.judge(_analysis(stubs=2, hollow_tests=1))
    assert out["warned"] == ["stubs", "hollow_tests"] and out["blocked"] == []
    tier = RiskTier(name="high", slop=TierSlop(block=["stubs"],
                                               ignore={"hollow_tests": "legacy suite"}))
    out = slop.judge(_analysis(stubs=2, hollow_tests=1), Slop(limits={"stubs": 1}), tier)
    assert out["blocked"] == ["stubs"] and out["warned"] == []
    assert out["signals"]["hollow_tests"] == {"count": 1, "limit": 0, "over": True,
                                              "action": "waived", "reason": "legacy suite"}
    out = slop.judge(_analysis(stubs=1), Slop(limits={"stubs": 1}), tier)
    assert out["blocked"] == []                   # at the limit is not over it


def test_config_problems_name_each_mistake():
    delivery = Delivery(
        slop=Slop(min_lines=1, limits={"nonsense": 1, "stubs": -1}),
        tiers=[RiskTier(name="high", min_score=5,
                        slop=TierSlop(block=["nope"], ignore={"stubs": "", "zzz": "x"}),
                        mutation_waived=" "),
               RiskTier(name="low")])
    codes = [(c, f) for c, _, f in slop.config_problems(delivery)]
    assert ("PAC-095", "delivery.slop.min_lines") in codes
    assert codes.count(("PAC-095", "delivery.slop.limits")) == 2
    assert ("PAC-095", "delivery.tiers[high].slop.block") in codes
    assert codes.count(("PAC-095", "delivery.tiers[high].slop.ignore")) == 2
    assert ("PAC-095", "delivery.tiers[high].mutation_waived") in codes
    assert ("PAC-096", "delivery.tiers[high].require_evidence") in codes


def test_the_highest_tier_needs_mutation_evidence_or_a_reason():
    mut = EvidenceSource(id="mut", kind="mutation", path="reports/mutation.json")
    low, high = RiskTier(name="low"), RiskTier(name="high", min_score=5)
    assert any(c == "PAC-096" for c, _, _ in slop.config_problems(Delivery(tiers=[low, high])))
    assert slop.mutation_default(Delivery(tiers=[low, high]), high)["result"] == "missing"
    assert slop.mutation_default(Delivery(tiers=[low, high]), low) is None
    waived = RiskTier(name="high", min_score=5, mutation_waived="no test suite yet")
    d = Delivery(tiers=[low, waived])
    assert not slop.config_problems(d)
    assert slop.mutation_default(d, waived) == {"id": "mutation", "kind": "mutation",
                                                "result": "waived", "reason": "no test suite yet"}
    req = RiskTier(name="high", min_score=5, require_evidence=["mut"])
    d = Delivery(tiers=[low, req], evidence=[mut])
    assert not slop.config_problems(d) and slop.mutation_default(d, req) is None


def _without_waiver(repo):
    """The shared repo waives mutation evidence at the highest tier; these tests need
    the tier without it."""
    cfg = repo / "product.config.yaml"
    cfg.write_text(cfg.read_text().replace(
        "      mutation_waived: no mutation tool in this fixture\n", ""))
    _git(repo, "commit", "-qam", "no mutation waiver")


def test_validate_fails_on_pac096(repo, capsys):
    from keelspec.cli import main
    _without_waiver(repo)
    capsys.readouterr()
    assert main(["-C", str(repo), "validate"]) == 1            # an error from 1.10.0
    out = capsys.readouterr()
    assert "ERROR PAC-096" in out.out + out.err


# ── mutation evidence ────────────────────────────────────────────────────────
def _mutant(line, status):
    return {"id": f"{line}{status}", "mutatorName": "x", "status": status,
            "location": {"start": {"line": line, "column": 1}, "end": {"line": line, "column": 2}}}


def _report(*mutants, path="src/app.py", source=None):
    entry = {"language": "python", "mutants": list(mutants)}
    if source is not None:
        entry["source"] = source
    return {"schemaVersion": "1", "thresholds": {"high": 80, "low": 60},
            "files": {path: entry}}


def test_the_score_counts_only_the_changed_lines(tmp_path):
    src = EvidenceSource(id="mut", kind="mutation", path="m.json", min_score=0.6)
    data = _report(_mutant(2, "Killed"), _mutant(2, "Survived"), _mutant(3, "Timeout"),
                   _mutant(9, "Survived"), _mutant(9, "Survived"), _mutant(3, "CompileError"))
    res = G.read_mutation(data, src, {"src/app.py": {2, 3}}, tmp_path)
    assert res.result == "pass" and res.counts == {"killed": 2, "survived": 1,
                                                  "not_counted": 1, "score": 0.667}
    res = G.read_mutation(data, EvidenceSource(id="mut", kind="mutation", path="m.json",
                                               min_score=0.9), {"src/app.py": {2, 3}}, tmp_path)
    assert res.result == "fail" and "below 90%" in res.reason
    res = G.read_mutation(data, src, {"src/other.py": {1}}, tmp_path)
    assert res.result == "pass" and res.reason == "no mutants on the changed lines"
    assert G.read_mutation({"nope": 1}, src, {}, tmp_path).result == "fail"


def test_mutation_config_problems():
    delivery = Delivery(evidence=[EvidenceSource(id="m", kind="mutation", min_score=2),
                                  EvidenceSource(id="n", kind="mutation", path="x",
                                                 min_score=True)])
    problems = [(c, f) for c, _, f in G.config_problems(delivery)]
    assert ("PAC-091", "delivery.evidence[0].path") in problems
    assert ("PAC-091", "delivery.evidence[0].min_score") in problems
    assert ("PAC-091", "delivery.evidence[1].min_score") in problems


MUTATE = """\
import json, pathlib, sys
src = pathlib.Path("src/app.py").read_text()
status = sys.argv[1]
json.dump({"schemaVersion": "1", "files": {"src/app.py": {"language": "python",
    "source": src, "mutants": [{"id": "1", "mutatorName": "x", "status": status,
    "location": {"start": {"line": 2, "column": 5}, "end": {"line": 2, "column": 9}}}]}}},
    open("reports/mutation.json", "w"))
"""


def test_in_the_line_the_report_is_produced_after_the_change(tmp_path):
    root = _repo(tmp_path, {"src/app.py": "def total(xs):\n    return sum(xs)\n",
                            "mutate.py": MUTATE, ".gitignore": "reports/\n"})
    (root / "reports").mkdir()
    (root / "src/app.py").write_text("def total(xs):\n    return sum(xs or [])\n")
    src = EvidenceSource(id="mut", kind="mutation", path="reports/mutation.json",
                         command="python mutate.py Killed")
    [res] = G.evaluate([src], root, mode="line")
    assert res.result == "pass" and res.bound["tree"] and res.counts["score"] == 1.0
    assert not (root / "reports/mutation.json").exists()        # never part of the diff
    (root / "reports/mutation.json").write_text("{}")
    [res] = G.evaluate([src], root, mode="line")
    assert res.result == "fail" and "existed before the mutation tool ran" in res.reason
    [res] = G.evaluate([EvidenceSource(id="mut", kind="mutation", path="r.json")], root,
                       mode="line")
    assert res.result == "pending"


def test_in_ci_the_report_must_match_head_and_not_be_committed(tmp_path):
    root = _repo(tmp_path, {"src/app.py": "def total(xs):\n    return sum(xs)\n",
                            "mutate.py": MUTATE, ".gitignore": "reports/\n"})
    _git(root, "branch", "-M", "main")
    _git(root, "switch", "-qc", "feature")
    (root / "src/app.py").write_text("def total(xs):\n    return sum(xs or [])\n")
    _git(root, "commit", "-qam", "change")
    (root / "reports").mkdir()
    src = EvidenceSource(id="mut", kind="mutation", path="reports/mutation.json")
    subprocess.run(["python", "mutate.py", "Survived"], cwd=root, check=True)
    [res] = G.evaluate([src], root, mode="ci", base="main")
    assert res.result == "fail" and "below 60%" in res.reason
    subprocess.run(["python", "mutate.py", "Killed"], cwd=root, check=True)
    [res] = G.evaluate([src], root, mode="ci", base="main")
    head = _git(root, "rev-parse", "HEAD").strip()
    assert res.result == "pass" and res.bound == {"commit": head}

    (root / "src/app.py").write_text("def total(xs):\n    return sum(xs or ())\n")
    _git(root, "commit", "-qam", "later")                     # the report is now stale
    [res] = G.evaluate([src], root, mode="ci", base="main")
    assert res.result == "fail" and res.reason.startswith("unbound")
    [res] = G.evaluate([src], root, mode="ci", base=None)
    assert res.result == "fail" and "no base branch" in res.reason

    _git(root, "add", "-f", "reports/mutation.json")
    _git(root, "commit", "-qm", "commit the report")
    [res] = G.evaluate([src], root, mode="ci", base="main")
    assert res.result == "fail" and "committed in git" in res.reason


# ── the lens ─────────────────────────────────────────────────────────────────
def test_the_lens_warns_or_refutes(tmp_path):
    root = _repo(tmp_path, {"src/a.py": "X = 1\n"})
    (root / "src/a.py").write_text("def f():\n    raise NotImplementedError\n")
    warn = slop.LineSlop(None, RiskTier(name="low"), lambda: root).lens()
    assert not warn["refuted"] and "stubs 1 (warn)" in warn["reason"]
    tier = RiskTier(name="high", slop=TierSlop(block=["stubs"]))
    line = slop.LineSlop(None, tier, lambda: root)
    block = line.lens()
    assert block["refuted"] and block["severity"] == "major"
    assert block["failing_case"] == "stubs at src/a.py:2"
    assert line.record["blocked"] == ["stubs"]
    # Nowhere to read the change: fails closed only where the tier blocks something.
    assert not slop.LineSlop(None, RiskTier(name="low"), None).lens()["refuted"]
    assert slop.LineSlop(None, tier, None).lens()["refuted"]


def test_the_slop_critic_is_a_sixth_default_lens():
    assert LENS_NAMES[-1] == "slop" and len(LENS_NAMES) == 6


# ── the line ─────────────────────────────────────────────────────────────────
HOLLOW = {"write": {"src/app.py": "def total(xs):\n    return sum(xs or [])\n",
                    "tests/test_app.py": "def test_total():\n    assert total([]) is not None\n"}}


def test_the_line_records_signals_and_the_mutation_default(repo, agent, line_env, capsys):
    line_env(agent(HOLLOW, CLEAN_OK))
    code, report, _ = _orchestrate(repo, capsys)
    assert code == 0 and report["status"] == "proposed"
    lens = next(v for v in report["verdicts"] if v["lens"] == "slop-signals")
    assert not lens["refuted"] and "hollow_tests 1 (warn)" in lens["reason"]
    assert report["slop"]["warned"] == ["hollow_tests"]
    assert report["slop"]["findings"] == [{"signal": "hollow_tests",
                                           "file": "tests/test_app.py", "line": 1}]
    assert any("slop signals (warn)" in n for n in report["notes"])
    # FEAT-x is in the light tier, so the highest tier's mutation default is not its.
    assert not any(e["id"] == "mutation" for e in report.get("evidence") or [])


def test_a_blocked_signal_is_repaired_or_refutes(repo, agent, line_env, capsys):
    cfg = repo / "product.config.yaml"
    cfg.write_text(cfg.read_text().replace(
        "      ai_approval: true\n",
        "      ai_approval: true\n      slop:\n        block: [hollow_tests]\n"))
    _git(repo, "commit", "-qam", "block hollow tests")
    line_env(agent(HOLLOW, CLEAN_OK, HOLLOW, HOLLOW, HOLLOW))
    code, report, _ = _orchestrate(repo, capsys, "--max-repair", "1")
    assert code == 1 and report["status"] != "proposed"
    lens = next(v for v in report["verdicts"] if v["lens"] == "slop-signals")
    assert lens["refuted"] and "hollow_tests" in lens["reason"]


def test_the_highest_tier_refuses_without_mutation_evidence(repo, agent, line_env, capsys):
    from keelspec.cli import main
    _without_waiver(repo)
    line_env(agent(HOLLOW, CLEAN_OK))
    capsys.readouterr()
    assert main(["-C", str(repo), "orchestrate", "FEAT-risky", "--builder", "claude-code",
                 "--approve", "x=y"]) == 2
    out = capsys.readouterr()
    assert "PAC-096" in out.err and not out.out.strip()


def test_the_highest_tier_records_a_mutation_waiver(repo, agent, line_env, capsys):
    from keelspec.cli import main
    cfg = repo / "product.config.yaml"
    text = cfg.read_text()
    old = "mutation_waived: no mutation tool in this fixture"
    assert old in text
    cfg.write_text(text.replace(old, "mutation_waived: no suite yet"))
    _git(repo, "commit", "-qam", "waive mutation evidence")
    line_env(agent(HOLLOW, CLEAN_OK))
    capsys.readouterr()
    main(["-C", str(repo), "orchestrate", "FEAT-risky", "--builder", "claude-code",
          "--approve", "x=y"])
    report = json.loads(capsys.readouterr().out)
    entry = next(e for e in report["evidence"] if e["id"] == "mutation")
    assert entry == {"id": "mutation", "kind": "mutation", "result": "waived",
                     "reason": "no suite yet"}


def test_keelspec_slop_and_the_evidence_record(repo, agent, line_env, capsys):
    from keelspec.cli import main
    (repo / "src" / "app.py").write_text("def total(xs):\n    pass\n")
    capsys.readouterr()
    assert main(["-C", str(repo), "slop", "--json"]) == 0
    rec = json.loads(capsys.readouterr().out)
    assert rec["signals"]["stubs"]["count"] == 1 and rec["warned"] == ["stubs"]
    cfg = repo / "product.config.yaml"
    cfg.write_text(cfg.read_text().replace(
        "      ai_approval: true\n", "      ai_approval: true\n      slop: {block: [stubs]}\n"))
    assert main(["-C", str(repo), "slop", "--feature", "FEAT-x"]) == 1
    assert "blocked in this tier: stubs" in capsys.readouterr().out
    # A repository with no feature for the change names the tier directly.
    tier = next(t["name"] for t in __import__("yaml").safe_load(cfg.read_text())
                ["delivery"]["tiers"] if t.get("slop"))
    assert main(["-C", str(repo), "slop", "--tier", tier]) == 1
    assert "blocked in this tier: stubs" in capsys.readouterr().out
    assert main(["-C", str(repo), "slop", "--tier", "nope"]) == 2
    assert "no tier named 'nope'" in capsys.readouterr().err
    assert main(["-C", str(repo), "slop", "--tier", tier, "--feature", "FEAT-x"]) == 2
    capsys.readouterr()

    _git(repo, "checkout", "--", ".")
    line_env(agent(HOLLOW, CLEAN_OK))
    _orchestrate(repo, capsys, "--write")
    main(["-C", str(repo), "evidence", "-o", "ev.json"])
    [entry] = json.loads((repo / "ev.json").read_text())["slop_signals"]
    assert entry["feature"] == "FEAT-x" and entry["warned"] == ["hollow_tests"]


# ── trends ───────────────────────────────────────────────────────────────────
def _run(i, *, dup=0, added=10, removed=10, moved=2, churn=1, score=None, status="proposed"):
    run = {"_id": f"r{i}", "feature": f"F{i}", "status": status,
           "started_at": f"2026-12-{10 + i:02d}T00:00:00Z",
           "slop": {"signals": {"duplicate_blocks": {"count": dup}}, "warned": ["stubs"],
                    "blocked": [], "stats": {"added_lines": added, "removed_lines": removed,
                                             "moved_lines": moved, "churned_lines": churn}}}
    if score is not None:
        run["evidence"] = [{"id": "mut", "kind": "mutation", "counts": {"score": score}}]
    return run


def test_trends_prefer_merged_changes_and_keep_the_window():
    runs = [_run(0, dup=9), _run(1, dup=2, score=0.5), _run(2, dup=0, score=0.9),
            _run(3, dup=4, status="refuted")]
    out = metrics.summarise(runs, merged={"r1", "r2"}, window_days=30)
    assert out["schema"] == "keelspec-metrics/3"
    t = out["slop"]
    assert t["basis"] == "merged" and t["changes"] == 2
    assert t["duplicate_blocks_per_change"] == 1.0 and t["moved_share"] == 0.2
    assert t["churn_share"] == 0.1 and t["mutation_score"] == 0.7
    assert t["warned_by_signal"] == {"stubs": 2}
    t = metrics.summarise(runs, merged=set(), window_days=1)["slop"]
    assert t["basis"] == "proposed" and t["changes"] == 1     # only r2 is within a day
    assert "slop: 2 merged change(s)" in metrics.render_text(
        metrics.summarise(runs, merged={"r1", "r2"}))
    assert metrics.summarise([])["slop"]["changes"] == 0
