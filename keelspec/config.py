"""The KeelSpec config schema — ``product.config.yaml``.

A project declares its typed artifacts here. This is the seam that separates the
generic engine (loading, schema validation, cross-references, staleness) from a
project's own product model. Nothing about a specific domain lives in the engine.
"""
from __future__ import annotations

import pathlib
from typing import Any

import yaml
from pydantic import BaseModel, Field, field_validator, model_validator


class Reference(BaseModel):
    """A cross-reference edge: values of ``field`` on this type must resolve to the
    ``id`` of an artifact of type ``to``. ``field`` may be a scalar or a list.

    ``to`` may also be a list of types (``to: [rules, constraints, terms]``): a value
    then resolves if it is the id of an artifact of any of them.
    """

    field: str
    to: str | list[str]

    @property
    def targets(self) -> list[str]:
        """The type(s) a value may resolve to, always as a list."""
        return [self.to] if isinstance(self.to, str) else list(self.to)

    def describe(self) -> str:
        """The target type(s) in prose, for messages: 'rules, constraints or terms'."""
        t = self.targets
        return t[0] if len(t) == 1 else ", ".join(t[:-1]) + f" or {t[-1]}"


class ArtifactType(BaseModel):
    """One typed artifact collection — a directory of markdown-with-frontmatter files."""

    name: str  # collection name; also the key in the generated bundle
    dir: str  # subdirectory under product_dir
    # If set, every artifact id must start with this prefix AND (when
    # id_matches_filename) equal its filename stem.
    id_prefix: str | None = None
    id_matches_filename: bool = True
    # Frontmatter fields that must be present and non-empty (id is always required).
    required: list[str] = Field(default_factory=lambda: ["id"])
    # Fields that should be present but do not gate: a missing one is a PAC-002
    # warning. For the edge you want people to draw without blocking a draft --
    # a feature's link up to the outcome it serves, say.
    recommended: list[str] = Field(default_factory=list)
    # Fields captured into the bundle (beyond id/body). Unlisted fields are ignored.
    fields: list[str] = Field(default_factory=list)
    # Fields captured only when an artifact has them. Adding one to a type leaves the
    # bundle of every artifact without it byte-for-byte the same, so an upgrade that
    # adds an optional field does not make committed bundles stale.
    optional_fields: list[str] = Field(default_factory=list)
    # field -> allowed values (a closed set). A value outside it is PAC-030.
    enums: dict[str, list[str]] = Field(default_factory=dict)
    # Cross-reference edges that must resolve (PAC-020).
    references: list[Reference] = Field(default_factory=list)


class TierSlop(BaseModel):
    """What a tier does with slop signals (FEAT-slop-signals). Every signal warns;
    ``block`` lists the ones that refute in Verify when over their limit, and
    ``ignore`` waives a signal, each with the team's reason (PAC-095 without one)."""

    block: list[str] = Field(default_factory=list)
    ignore: dict[str, Any] = Field(default_factory=dict)


class Slop(BaseModel):
    """Slop signals for every change (``keelspec.slop``). ``limits`` is the count a
    signal may reach before it warns (or blocks, where a tier says); absent, 0."""

    min_lines: Any = 6                 # the shortest duplicated block that counts
    limits: dict[str, Any] = Field(default_factory=dict)


class RiskTier(BaseModel):
    """What a feature at this level of risk must go through.

    A tier is chosen by score, not by asking whether the work is "critical": the
    question that has a yes/no answer is rarely the one that predicts where a change
    hurts. Unset fields mean "the line's default", so a tier only states how it
    differs.
    """

    name: str
    min_score: int = 0
    # Roles that must each record an approval at the human gate before Design.
    approvers: list[str] = Field(default_factory=list)
    # Verify lenses to run, by name. None runs every lens.
    lenses: list[str] | None = None
    clean: bool | None = None
    max_repair: int | None = None
    # At least one critic must come from a different model vendor than the builder.
    # "Devin cannot credibly check Devin", as a rule rather than a note on the run.
    independent_critic: bool = False
    # Let the AI approver sign off a proposed change at this tier, in place of a
    # person, when the deterministic change review finds it low risk: no escalation
    # rule hit, under the diff-size limit, every critic answered and none refuted.
    # The agent can only say no on top of that; it cannot widen what qualifies.
    ai_approval: bool = False
    # Evidence sources (ids from delivery.evidence) a change at this tier must pass.
    require_evidence: list[str] = Field(default_factory=list)
    # Slop signals: which block and which are waived here. Absent, every signal warns.
    slop: TierSlop | None = None
    # The highest tier requires mutation evidence by default; this turns that off,
    # and is the reason the run record shows (FEAT-slop-signals).
    mutation_waived: str | None = None


class EvidenceSource(BaseModel):
    """A result from a tool the team already runs, required by tier (gate_evidence).

    Kinds and rules are checked by ``validate`` (PAC-091) rather than here, so a
    mistake is reported with a code and a location instead of stopping every command.
    """

    id: str
    kind: str
    # command: what to run. sarif: what writes the file in the line; absent, the
    # file is written by an earlier CI step and read by `keelspec merge-check`.
    command: str | None = None
    path: str | None = None                       # sarif: the file to read
    fail_on: str = "error"                        # error | warning | none
    max_results: dict[str, Any] = Field(default_factory=dict)   # level -> limit
    ignore_rules: dict[str, Any] = Field(default_factory=dict)  # rule id -> reason
    timeout: int = 900
    # mutation: the lowest mutation score on the changed lines that passes, 0 to 1.
    min_score: Any = 0.6
    # github_check: a check run on the pull request's head commit, accepted only
    # when the GitHub App with this numeric id wrote it (FEAT-github-check-evidence).
    name: str | None = None
    app_id: Any = None
    accept: list[Any] = Field(default_factory=lambda: ["success"])
    token_env: str = "GITHUB_TOKEN"
    # The team's reason for trusting check runs from the GitHub Actions app, which a
    # pull request's own workflow files can write. Without it, that app is PAC-092.
    trust_actions_app: str | None = None


class EscalationRule(BaseModel):
    """Paths whose change always goes to a person, whatever the tier says.

    Matched against the files the change actually touched, read from git: ``*``
    stays within one directory, ``**`` crosses them (``src/auth/**``).
    """

    name: str
    paths: list[str]
    reason: str = ""


class Checks(BaseModel):
    """Commands the line runs against a change, in the builder's worktree.

    ``fast`` runs after every edit (built-in builder) or every step (external
    builders) and its output goes back to the builder. ``full`` runs before Verify,
    as a lens: a change whose checks fail is refuted, so the builder cannot finish
    while they fail. ``e2e`` runs the app; its output and any files matching
    ``artifacts`` (screenshots, traces) are kept with the run as evidence.
    """

    fast: str | None = None
    full: str | None = None
    e2e: str | None = None
    artifacts: list[str] = Field(default_factory=list)
    timeout: int = 900


class Context(BaseModel):
    """What the line reads besides the graph before it asks anybody anything.

    The fields are the project's, named here, because the engine knows no field
    names: ``files: [links.code, links.spec]`` and ``records: [governed_by]`` are one
    project's vocabulary, not KeelSpec's. A dotted name reaches into a mapping
    (``links.code`` is ``code`` under ``links``); a value may be a scalar or a list.

    ``files`` hold paths, resolved against the repository root and then the product
    directory, and never outside the repository. ``records`` hold ids of other
    artifacts, matched by id or file name, whose full text is included -- for a
    reference the config does not declare, which the brief would otherwise carry as
    a bare number.

    The budgets are characters, not tokens, and what does not fit is listed as
    omitted rather than silently cut, so a reader can tell a short brief from a
    truncated one.
    """

    files: list[str] = Field(default_factory=list)
    records: list[str] = Field(default_factory=list)
    budget: int = Field(default=24000, ge=0)
    file_budget: int = Field(default=8000, ge=0)


class Delivery(BaseModel):
    """How the agent-built line treats a feature, decided from the feature itself.

    ``risk_factors`` maps a frontmatter field to the score each of its values adds
    (``customer_impact: {high: 3, medium: 1}``). A list-valued field adds the score
    of every value; ``true``/``false`` are matched as ``"true"``/``"false"``.
    ``tiers`` is checked highest ``min_score`` first; the first one the score
    reaches applies.
    """

    risk_factors: dict[str, dict[str, int]] = Field(default_factory=dict)
    tiers: list[RiskTier] = Field(default_factory=list)
    # Change review: what a proposed diff may touch before a person must look,
    # whatever its tier. Added to the built-in rules (dependency manifests,
    # migrations, infrastructure, agent configuration) unless defaults are off.
    escalate: list[EscalationRule] = Field(default_factory=list)
    escalate_defaults: bool = True
    # Lines added plus removed above which a change always goes to a person.
    max_diff_lines: int = 300
    # Proposals a person can review at once. `keelspec line` holds new work when
    # this many are waiting for review or running.
    review_capacity: int | None = None
    checks: Checks | None = None
    # Results from the team's own tools that a tier can require (require_evidence).
    evidence: list[EvidenceSource] = Field(default_factory=list)
    # Slop signals, counted on every change in Verify (keelspec.slop).
    slop: Slop | None = None
    # What Understand and Disambiguate read besides the graph. Absent, they read
    # only the graph, and a feature that is already built is questioned as if it
    # were not.
    context: Context | None = None

    @field_validator("risk_factors", mode="before")
    @classmethod
    def _value_keys_are_strings(cls, value):
        # YAML reads an unquoted `false:` key as a boolean. Matching is on strings,
        # so normalise here rather than make every author remember to quote it.
        if not isinstance(value, dict):
            return value
        def key(k):
            return ("true" if k else "false") if isinstance(k, bool) else str(k)
        return {field: {key(k): v for k, v in (weights or {}).items()}
                for field, weights in value.items()}


class Price(BaseModel):
    """What one model costs, in USD per million tokens. Your contract's numbers, not
    list prices: KeelSpec ships none, so a cost it reports is one you supplied."""

    input_per_mtok: float
    output_per_mtok: float
    cache_read_per_mtok: float | None = None
    cache_write_per_mtok: float | None = None


class Intake(BaseModel):
    """Where `keelspec intake` writes imported tickets, and how."""

    type: str = "features"
    # A frontmatter field to hold the ticket URL. Unset, the link lives in the body.
    link_field: str | None = None
    # The status a new draft gets. Unset: "idea" if allowed, else the first enum value.
    status: str | None = None


class Config(BaseModel):
    """A project's product-as-code configuration."""

    # Named bundles of types (``presets: [agents]``), expanded before validation.
    presets: list[str] = Field(default_factory=list)

    product_dir: str = "product"
    output: str = "build/product.generated.json"
    # Bundle key ordering. True (default) sorts keys for stable diffs; False keeps
    # insertion order — set it when a plugin's bundle_transformer builds a bespoke,
    # ordered bundle you need to reproduce byte-for-byte.
    sort_keys: bool = True
    types: list[ArtifactType]
    # Optional: the risk model `keelspec orchestrate` applies. Absent, every feature
    # runs the full line and the human gate asks for no particular role.
    delivery: Delivery | None = None
    # Optional: model id -> Price, for `keelspec runs` cost metrics. A call whose
    # model is absent (and whose vendor reported no cost) leaves its run unpriced.
    prices: dict[str, Price] = Field(default_factory=dict)
    # Optional: how `keelspec intake` maps tickets onto artifacts.
    intake: Intake | None = None
    # Optional: the project's plugin, a module name or a .py path relative to this
    # file's directory. Every command uses it unless -p names another, so the Claude
    # Code hook and the MCP server load it too.
    plugin: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _expand_presets(cls, data):
        if isinstance(data, dict) and data.get("presets"):
            from .presets import expand
            return expand(data)
        return data

    def type_by_name(self, name: str) -> ArtifactType | None:
        return next((t for t in self.types if t.name == name), None)


def load_config(path: str | pathlib.Path) -> Config:
    """Load and validate a product.config.yaml."""
    p = pathlib.Path(path)
    data = yaml.safe_load(p.read_text(encoding="utf-8")) or {}
    return Config.model_validate(data)
