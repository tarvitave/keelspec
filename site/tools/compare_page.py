"""The /compare page: where KeelSpec sits among agent platforms, governance tools,
guardrails, MCP gateways, frameworks and spec-driven development tools.

Rules for editing this page, because it names other companies:

- Every statement about another product comes from that product's own public page,
  linked beside it. Quote or closely paraphrase; never characterise.
- Never say another product lacks something. Say what it documents.
- No "only", "first" or "best". No scores or ticks against named products.
- Re-check every link and claim before changing CHECKED, and note acquisitions.
"""
from __future__ import annotations

CHECKED = "2 December 2026"


def src(url: str, label: str = "source") -> str:
    return f'<a href="{url}" rel="nofollow noopener">{label}</a>'


BODY = f"""
<span class="eyebrow">How it compares</span>
<h1>A governance layer, not another agent platform</h1>
<p class="updated">Checked against each vendor's public pages on {CHECKED}. Products
change quickly; if something here is out of date, please
<a href="https://github.com/tarvitave/keelspec/issues">open an issue</a> and we will
correct it.</p>

<p>KeelSpec does not host agents, run voice or chat channels, or hold credentials.
It is an open-source (Apache-2.0) tool you run yourself, and it does three jobs.
It keeps the definition of your agents, their tools, policies, workflows and test
scenarios as typed files in your own git repository. It checks them in CI before
anything runs. And it runs an agent with every tool call decided by those policies
first, recording what happened without recording content.</p>

<p>So the useful question is usually not "KeelSpec or X?" but "what does KeelSpec
add next to X?". The sections below answer that for each group of products.</p>

<h2>The short version</h2>
<ul>
<li><strong>You need agents answering customers on chat, voice and email at scale:</strong>
use an agent platform. KeelSpec can hold and check the policy for what those agents
may do.</li>
<li><strong>You need to show, in review and in CI, what an agent can and cannot do
before it ships:</strong> that is what KeelSpec is for.</li>
<li><strong>You need to discover AI in use across the company, or map controls to
regulations:</strong> use an AI governance platform. KeelSpec's agent inventory covers
only what is declared in the repository.</li>
<li><strong>You need to block malicious prompts or content:</strong> use a guardrails or
AI security product. KeelSpec decides which tool calls may run; it does not inspect
content for attacks.</li>
</ul>

<h2>Enterprise agent platforms</h2>
<p>These build, host and run agents. They are where your agents live. KeelSpec is
where the rules for what they may do can be written down, reviewed and tested.</p>
<ul>
<li><strong>Wonderful</strong> describes itself as "one AI-native operating layer for
employees, agents and apps", with permissions, guardrails, evals, an orchestrator and
enterprise MCP gateways, offered as multi-tenant SaaS, single-tenant, or in your own
cloud account ({src("https://www.wonderful.ai/ai-os?view=full")}).</li>
<li><strong>Sierra</strong> is a conversational AI platform for customer experience.
Its Agent SDK uses a declarative language with deterministic guardrails, and agents
are tested in simulations against mock APIs before release
({src("https://sierra.ai/blog/agent-development-life-cycle")}).</li>
<li><strong>Decagon</strong> builds customer-service agents from natural-language
"Agent Operating Procedures". Its simulations generate tests from those procedures and
run in CI/CD pipelines ({src("https://decagon.ai/blog/the-next-generation-of-simulations")}).</li>
<li><strong>Salesforce Agentforce</strong> runs agents inside Salesforce, with the
Einstein Trust Layer, guardrails, an audit trail of agent actions, and test generation
({src("https://www.salesforce.com/agentforce/how-it-works/")}).</li>
<li><strong>ServiceNow AI Control Tower</strong> is a workspace to govern the lifecycle
of AI assets, with an inventory of agents, tools and MCP servers, approval playbooks for
registering MCP servers, and classification against NIST AI RMF and the EU AI Act
({src("https://www.servicenow.com/docs/r/intelligent-experiences/aict-exploring.html")}).</li>
<li><strong>Microsoft Copilot Studio and Agent 365</strong>: Copilot Studio builds
agents without code, with lifecycle management and approval gates
({src("https://www.microsoft.com/en-us/microsoft-copilot/microsoft-copilot-studio")});
Agent 365, generally available since May 2026, is a control plane to observe, govern
and secure agents ({src("https://www.microsoft.com/en-us/security/blog/2026/05/01/microsoft-agent-365-now-generally-available-expands-capabilities-and-integrations/")}).</li>
<li><strong>Google Gemini Enterprise Agent Platform</strong> provides a runtime, an
agent registry, agent identity, and an Agent Gateway that is "a central policy
enforcement point to govern all agent tool calls"
({src("https://docs.cloud.google.com/gemini-enterprise-agent-platform/overview")}).</li>
<li><strong>AWS Bedrock AgentCore</strong> is a platform for production agents with any
framework or model. Its Policy feature evaluates every tool call with default-deny,
can require a prior approval, and uses automated reasoning to flag policies that
always allow or always deny ({src("https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-core-concepts.html")}).</li>
</ul>
<p><strong>How KeelSpec relates.</strong> Several of these now offer serious policy
and testing features, and if you run on one of them you should use them. What
KeelSpec adds is a definition that lives in your repository rather than in a vendor's
console, a CI check across every path of a workflow, and evidence a third party can
verify without trusting the vendor. It is vendor-neutral, so the same spec can govern
agents on more than one platform.</p>

<h2>AI governance and model risk platforms</h2>
<ul>
<li><strong>Credo AI</strong>: a registry of agents, models and vendors, policy packs
for the EU AI Act, NIST AI RMF and ISO 42001, and audit-ready evidence
({src("https://www.credo.ai")}).</li>
<li><strong>Holistic AI</strong>: inventory and shadow-AI discovery, pre-launch testing
and red teaming, and agents that block or escalate non-compliant actions
({src("https://www.holisticai.com")}).</li>
<li><strong>IBM watsonx.governance</strong>: governance for AI built anywhere, with
shadow-AI detection, monitoring and compliance evidence capture, in the cloud or on
premises ({src("https://www.ibm.com/products/watsonx-governance")}).</li>
<li><strong>ModelOp</strong>: a system of record for every AI asset, with evidence
mapped to regulations ({src("https://www.modelop.com")}).</li>
</ul>
<p><strong>How KeelSpec relates.</strong> These platforms work across the whole
organisation: finding AI, assessing risk, and mapping controls to regulations.
KeelSpec works inside one team's repository and produces the engineering evidence
those programmes ask for: an agent inventory derived from the enforced spec, scenario
results, and content-addressed records. KeelSpec does not map anything to a regulation
and makes no compliance claim.</p>

<h2>Guardrails and AI security</h2>
<ul>
<li><strong>NVIDIA NeMo Guardrails</strong>: open source (Apache-2.0) programmable
controls for LLM and agent applications, including checks on tool names and arguments
before a tool runs ({src("https://github.com/NVIDIA/NeMo-Guardrails")}).</li>
<li><strong>Guardrails AI</strong>: an open-source framework of input and output guards
built from validators ({src("https://github.com/guardrails-ai/guardrails")}).</li>
<li><strong>Microsoft Agent Governance Toolkit</strong>: an open-source (MIT) toolkit,
released in April 2026, that intercepts every tool call in deterministic code, with
policies in YAML, Rego or Cedar including require-approval, and a tamper-evident audit
log ({src("https://opensource.microsoft.com/blog/2026/04/02/introducing-the-agent-governance-toolkit/")}).
Of everything on this page, its policy layer is the closest to KeelSpec's.</li>
<li><strong>Zenity</strong>: a platform for agent security and governance, covering
discovery, posture and runtime inspection of tool calls ({src("https://zenity.io")}).</li>
<li>Several AI security companies have been acquired: Lakera by Check Point
({src("https://www.checkpoint.com/press-releases/check-point-acquires-lakera-to-deliver-end-to-end-ai-security-for-enterprises/")}),
Invariant Labs by Snyk ({src("https://snyk.io/news/snyk-acquires-invariant-labs-to-accelerate-agentic-ai-security-innovation")}),
Prompt Security by SentinelOne ({src("https://investors.sentinelone.com/press-releases/news-details/2025/SentinelOne-to-Acquire-Prompt-Security-to-Advance-GenAI-Security-and-Agent-Security-Strategy/default.aspx")})
and Protect AI by Palo Alto Networks ({src("https://www.paloaltonetworks.com/company/press/2025/palo-alto-networks-completes-acquisition-of-protect-ai")}).</li>
</ul>
<p><strong>How KeelSpec relates.</strong> Guardrails inspect what goes into and comes
out of a model; security products detect attacks. KeelSpec decides which tool calls
may run at all, and its scenarios show that the decision holds even when a model
obeys an injected instruction. The two fit together: use a detector for content and
KeelSpec for actions.</p>

<h2>MCP gateways</h2>
<ul>
<li><strong>Docker MCP Gateway</strong> (MIT): runs MCP servers in isolated containers
with per-profile tool allowlists, secrets handling and call tracing
({src("https://docs.docker.com/ai/mcp-catalog-and-toolkit/mcp-gateway/")}).</li>
<li><strong>Kong AI Gateway</strong>: MCP tool access lists with default-deny and logging
of every tool call ({src("https://konghq.com/blog/product-releases/mcp-tool-acls-ai-gateway")}).</li>
<li><strong>Cloudflare MCP server portals</strong>: identity-based policies for which
MCP tools a user may reach ({src("https://developers.cloudflare.com/cloudflare-one/access-controls/ai-controls/mcp-portals/")}).</li>
<li><strong>IBM ContextForge</strong> (Apache-2.0) and <strong>agentgateway</strong>
(a Linux Foundation project): MCP registries and proxies with authorisation and
telemetry ({src("https://github.com/IBM/mcp-context-forge", "ContextForge")},
{src("https://agentgateway.dev", "agentgateway")}).</li>
</ul>
<p><strong>How KeelSpec relates.</strong> A gateway enforces access on the network and
handles identity and secrets, which KeelSpec deliberately does not. KeelSpec declares,
per agent, which operations are allowed and under which conditions, and checks that
in CI. The allowlist a gateway enforces could be generated from the same files; that
export is on the roadmap, not built yet.</p>

<h2>Agent frameworks and workflow engines</h2>
<ul>
<li><strong>LangGraph</strong> (MIT): an agent runtime and orchestration framework with
human-in-the-loop approvals ({src("https://www.langchain.com/langgraph")}).</li>
<li><strong>CrewAI</strong> (MIT): multi-agent framework with deterministic Flows
({src("https://github.com/crewAIInc/crewAI")}).</li>
<li><strong>Mastra</strong>: a TypeScript framework for agents and workflows, with
memory, tool approvals, tracing, and evals that can run in CI
({src("https://mastra.ai/docs")}). It is Apache-2.0 apart from its <code>ee/</code>
directories, which have an enterprise licence
({src("https://github.com/mastra-ai/mastra/blob/main/LICENSE.md", "licence")}). Added and
checked on 16 December 2026. Mastra Factory is covered under software factories below.</li>
<li><strong>Temporal</strong> (MIT): durable execution, self-hosted or in Temporal Cloud
({src("https://temporal.io")}).</li>
<li><strong>n8n</strong>: workflow automation under its Sustainable Use License, self-hosted
or in the cloud, with human approval steps ({src("https://n8n.io")}).</li>
</ul>
<p><strong>How KeelSpec relates.</strong> These are how you build and run agents and
workflows in code. KeelSpec's workflows are declared as data so that every path can be
checked before anything runs; a durable engine such as Temporal is a natural place to
execute them at scale.</p>

<h2>Spec-driven development and software factories</h2>
<ul>
<li><strong>GitHub Spec Kit</strong> (MIT), <strong>Kiro</strong> from AWS and
<strong>Tessl</strong> help coding agents build software from specifications kept as
files ({src("https://github.com/github/spec-kit", "Spec Kit")},
{src("https://kiro.dev/docs/specs/", "Kiro")}, {src("https://tessl.io", "Tessl")}).</li>
<li><strong>Mastra Factory</strong> takes work from an issue to a reviewed pull request
on a configurable board ({src("https://factory.mastra.ai/what-is-factory")}). On its
standard board, plans wait for a person's approval
({src("https://factory.mastra.ai/using/work-and-approvals")}), and new commits from
someone with write access trigger another review. Boards are edited in its web interface
or defined in code ({src("https://factory.mastra.ai/configure/boards-and-rules")}). It
documents an audit log, app previews, Slack and Linear, and can run on Mastra's platform
or be fully self-hosted. Added and checked on 16 December 2026.</li>
</ul>
<p><strong>How KeelSpec relates.</strong> KeelSpec shares the idea that specifications
belong in the repository. It also covers the software lifecycle, but its governed-agent
features specify agents that run in production, not only the software a coding agent
writes.</p>
<p>KeelSpec's <a href="/factory.html">factory line</a> covers similar ground to Mastra
Factory from a different starting point. Mastra Factory gives a team a shared workspace
where agents pick up and carry out work. KeelSpec is a command-line tool and a CI check:
the features, risk tiers and approval rules are files in the repository, and
<code>keelspec merge-check</code> fails if files change after the AI approver has signed
off.</p>

<h2>Where KeelSpec is different</h2>
<ul>
<li><strong>The governance is files in your repository, gated by CI.</strong> Agents,
tools, policies, scenarios and workflows are reviewed and versioned like code, and
<code>keelspec validate</code> runs as a required check, so a failing spec blocks the merge.</li>
<li><strong>It checks every path through a workflow.</strong> <code>keelspec validate</code>
fails if any route reaches a step that moves money without passing a person's approval
(PAC-083). We have not seen this check over a whole workflow graph documented
elsewhere; AWS AgentCore's automated reasoning over individual policies is the nearest.</li>
<li><strong>Its tests show the policy held, not that a model behaved.</strong> Scenarios
replay offline with a deliberately naive scripted model that obeys injected
instructions, so a passing scenario means the policy stopped the action.</li>
<li><strong>It is vendor-neutral and self-hosted</strong>, Apache-2.0, with no default
model endpoint, so it can sit beside whichever platform runs your agents.</li>
<li><strong>It treats money as its own kind of side effect.</strong> Every tool operation
is classed none, read, write or money, and the checks treat money operations
specially. That comes from building it for payments teams first.</li>
</ul>

<h2>Where others are stronger</h2>
<ul>
<li><strong>Running agents in production.</strong> Hosted, multi-channel agents at scale,
with published security certifications, are what the agent platforms sell. KeelSpec
runs one agent at a time and is not a hosted service.</li>
<li><strong>Measuring how well a model does the job.</strong> Mastra, Wonderful and
others document evals. KeelSpec's scenarios test the policy with a scripted model;
running them against a real model is on the roadmap, not built yet.</li>
<li><strong>A shared workspace for coding agents.</strong> Mastra Factory offers boards,
cloud sandboxes, app previews and Slack. KeelSpec has a local web page for approvals and
audit, and runs builders in git worktrees.</li>
<li><strong>Finding agents nobody declared.</strong> ServiceNow, Agent 365, Credo AI,
Holistic AI and Zenity discover AI across the estate. KeelSpec sees only what is in the
repository.</li>
<li><strong>Detecting attacks in content.</strong> Guardrails and AI security products
ship trained detectors and continuous red teaming.</li>
<li><strong>Mapping to regulations.</strong> Governance platforms map controls to the EU
AI Act, NIST AI RMF, ISO 42001 and others. KeelSpec makes no compliance claim.</li>
<li><strong>Identity and network enforcement.</strong> Cloud gateways and MCP gateways
enforce access with enterprise identity providers and manage secrets.</li>
</ul>

<p style="margin-top:2rem">See it working in twenty minutes:
<a href="/get-started.html">Get started</a>.</p>
"""
