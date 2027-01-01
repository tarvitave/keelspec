"""Stable diagnostic codes — the validator's public API.

Every validation error carries a stable ``PAC-NNN`` code, prepended to a human
message. Codes are an API: CI, dashboards, and humans refer to a *class* of failure
without matching on prose. **Never renumber an existing code** — retire it and add a
new one. Ranges mirror the original product-as-code design:

  * ``00x`` — required-field / schema
  * ``01x`` — id & graph integrity (prefix, filename, duplicates)
  * ``02x`` — cross-reference resolution
  * ``03x`` — enum / allowed-value
  * ``06x`` — generated-bundle staleness
  * ``07x`` — governed agents (``presets: [agents]``): tools, policies, scenarios,
    and the runtime that enforces them
  * ``08x`` — governed workflows (``presets: [agents, workflows]``)
  * ``09x`` — required evidence (``delivery.evidence``, a tier's ``require_evidence``)

Who owns which numbers (the block policy, see ``BLOCKS``):

  * ``PAC-000`` to ``PAC-099`` — this library. ``090`` to ``094`` are in use.
  * ``PAC-100`` to ``PAC-899`` — official plugin packs, one block of a hundred
    each. A block is assigned here, in the core, before the pack ships a code, so
    two packs can never collide. A pack never uses a number outside its block.
  * ``PAC-900`` to ``PAC-999`` — yours. A project's own checks (see ``plugin``)
    register codes here with ``register()``; no official code will ever use them.
"""
from __future__ import annotations

import dataclasses
from dataclasses import dataclass

# ── core code registry ───────────────────────────────────────────────────────
CODES: dict[str, str] = {
    "PAC-001": "artifact is missing a required field",
    "PAC-002": "artifact leaves a recommended field empty (warning)",
    "PAC-010": "artifact id does not start with its type's id_prefix",
    "PAC-011": "artifact id does not match its filename",
    "PAC-012": "duplicate artifact id within a type",
    "PAC-020": "a reference field does not resolve to a known artifact",
    "PAC-030": "a field value is not in the type's allowed set",
    "PAC-060": "the committed generated bundle is missing or stale",
    # Governed agents. 000-099 belong to the library; consumers keep 9xx.
    "PAC-070": "an agent references a tool operation not declared on the tool",
    "PAC-071": "an agent uses a tool operation with no allow policy (would always be denied)",
    "PAC-072": "a policy when condition is malformed (unknown op, bad path)",
    "PAC-073": "an MCP server's tool list does not match the tool artifact's operations",
    "PAC-074": ("an agent with criticality: high has no require_approval or deny policy "
                "covering a money side-effect operation"),
    "PAC-075": "an agent has no scenarios",
    "PAC-076": ("an agent's status: simulated or deployed but a linked scenario has no "
                "passing simulation evidence"),
    "PAC-077": "a scenario fixture names a tool operation the agent cannot call",
    "PAC-078": "the runtime config's router concept is not in the router's published catalogue",
    "PAC-079": "a run was started against a bundle that fails validation or is stale",
    # Governed workflows (`presets: [agents, workflows]`), keelspec.workflows.
    "PAC-080": "a workflow step cannot be reached from the workflow's start",
    "PAC-081": "a workflow has a cycle with no step bounding it (max_visits)",
    "PAC-082": ("a workflow step routes to a step that does not exist, or a decision "
                "leaves a declared choice unrouted"),
    "PAC-083": ("a workflow step that moves money can be reached without passing the "
                "approved branch of a human step"),
    "PAC-084": "a workflow human step has no timeout or no escalation step",
    "PAC-085": "a workflow step reads an output that no step before it on every path produces",
    "PAC-086": ("a workflow's budget is smaller than its cheapest complete path's step "
                "budgets (warning)"),
    "PAC-087": "a workflow branch no scenario's expect.path covers (warning)",
    "PAC-088": ("a workflow step is malformed: a duplicate id, an unknown kind, or a field "
                "its kind needs"),
    "PAC-089": "a workflow scenario does not fit its workflow (path, decisions, approvals, input)",
    # 09x: required evidence (delivery.evidence and a tier's require_evidence)
    "PAC-090": "a risk tier requires an evidence source that delivery.evidence does not declare",
    "PAC-091": ("an evidence source is malformed: a duplicate id, an unknown kind, a missing "
                "command, path, check name or app id, an invalid fail_on, max_results or "
                "accept, or a waiver with no reason"),
    "PAC-092": ("a github_check evidence source names the GitHub Actions app, whose check "
                "runs a pull request's own workflows can write, without a "
                "trust_actions_app reason"),
    # 093-094: what an approver sees (approval_summary, input_fields)
    "PAC-093": ("a tool operation's approval_summary or input_fields is malformed: an "
                "argument input_schema does not declare, one that is not a scalar, or a "
                "data class the tool does not declare"),
    "PAC-094": ("a require_approval policy covers a money operation that lists no "
                "approval_summary, so its approvers see none of its arguments (warning)"),
    # 095-096: slop signals and the highest tier's mutation default (FEAT-slop-signals)
    "PAC-095": ("slop signal config is malformed: an unknown signal in limits, block or "
                "ignore, a waiver with no reason, or an invalid min_lines or limit"),
    "PAC-096": ("the highest risk tier requires no mutation evidence and does not waive it "
                "(warning; an error from the next release)"),
    # 097: a tool with nothing to run (FEAT-tool-import)
    "PAC-097": ("a tool's server is a placeholder (todo) or names no command (stdio) or url "
                "(http); an error once an agent uses the tool, a warning before"),
}

# The block policy (I-3: codes are API, so numbers are allocated before they are used).
# start -> (end, owner). Official packs get a block here before their first release.
BLOCKS: dict[int, tuple[int, str]] = {
    0: (99, "keelspec (core library)"),
    900: (999, "your project (register() your own checks here)"),
}


def block_of(code: str) -> str:
    """Who owns a code's number: the core, an official pack, or the project."""
    try:
        n = int(code.split("-", 1)[1])
    except (IndexError, ValueError):
        return "not a PAC-NNN code"
    for start, (end, owner) in BLOCKS.items():
        if start <= n <= end:
            return owner
    if 100 <= n <= 899:
        return "unassigned official-pack range (ask for a block before using it)"
    return "outside PAC-000..PAC-999"


# ── burned numbers ───────────────────────────────────────────────────────────
# A rule that is withdrawn leaves its number here, permanently, with what it used
# to mean. This is not bookkeeping: `scripts/check_code_stability.py` compares the
# table above against the last release, and a code that disappears without
# appearing here fails the build. Reassigning one fails too.
#
# Empty is the correct state. Nothing has been retired yet.
RETIRED: dict[str, str] = {}


def register(code: str, message: str) -> None:
    """Register (or re-document) a diagnostic code. A project owns its own code
    numbers — re-registering an existing code overrides its documentation, so a
    project that reuses the core numbers with its own meanings (or ships its own
    range) just works."""
    CODES[code] = message


@dataclass(frozen=True)
class Diagnostic:
    """A single finding: a stable code, a human message, and where it was found.

    ``field`` and ``value`` narrow "where" from a file to a point inside it: which
    frontmatter key the finding is about, and which of that key's values offended.
    Both are optional and empty by default, so a plugin validator written against
    the old three-argument :meth:`Report.add` keeps working unchanged.

    They exist because an editor needs to underline a range, and the alternative is
    recovering the field by pattern-matching ``message`` — which is exactly what
    stable codes exist to stop consumers doing. A structured field is cheap here and
    unreliable everywhere else.
    """

    code: str
    message: str
    where: str = ""
    severity: str = "error"  # "error" (gating) or "warning" (advisory)
    field: str = ""  # the frontmatter key this is about, when the check knows it
    value: str = ""  # the offending value within that key, when there is one

    def render(self) -> str:
        loc = f"{self.where}: " if self.where else ""
        return f"{self.code} {loc}{self.message}"


@dataclass
class Report:
    """Accumulates diagnostics from a validation run."""

    # `dataclasses.field` spelled out: `Diagnostic` above has an attribute *named*
    # `field`, and a bare `field(...)` here would read as that to anyone skimming.
    diagnostics: list[Diagnostic] = dataclasses.field(default_factory=list)

    def add(
        self,
        code: str,
        message: str,
        where: str = "",
        severity: str = "error",
        *,
        field: str = "",
        value: str = "",
    ) -> None:
        self.diagnostics.append(Diagnostic(code, message, where, severity, field, value))

    @property
    def errors(self) -> list[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == "error"]

    @property
    def warnings(self) -> list[Diagnostic]:
        return [d for d in self.diagnostics if d.severity == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors
