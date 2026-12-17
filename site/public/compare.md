---
title: How KeelSpec compares — KeelSpec
description: Where KeelSpec sits beside agent platforms, AI governance tools, guardrails, MCP gateways, agent frameworks and spec-driven development tools.
url: https://keelspec.com/compare.html
---
# A governance layer, not another agent platform

Checked against each vendor's public pages on 2 December 2026. Products
change quickly; if something here is out of date, please
[open an issue](https://github.com/tarvitave/keelspec/issues) and we will
correct it.

KeelSpec does not host agents, run voice or chat channels, or hold credentials.
It is an open-source (Apache-2.0) tool you run yourself, and it does three jobs.
It keeps the definition of your agents, their tools, policies, workflows and test
scenarios as typed files in your own git repository. It checks them in CI before
anything runs. And it runs an agent with every tool call decided by those policies
first, recording what happened without recording content.

So the useful question is usually not "KeelSpec or X?" but "what does KeelSpec
add next to X?". The sections below answer that for each group of products.

## The short version

- **You need agents answering customers on chat, voice and email at scale:**
use an agent platform. KeelSpec can hold and check the policy for what those agents
may do.
- **You need to show, in review and in CI, what an agent can and cannot do
before it ships:** that is what KeelSpec is for.
- **You need to discover AI in use across the company, or map controls to
regulations:** use an AI governance platform. KeelSpec's agent inventory covers
only what is declared in the repository.
- **You need to block malicious prompts or content:** use a guardrails or
AI security product. KeelSpec decides which tool calls may run; it does not inspect
content for attacks.

## Enterprise agent platforms

These build, host and run agents. They are where your agents live. KeelSpec is
where the rules for what they may do can be written down, reviewed and tested.

- **Wonderful** describes itself as "one AI-native operating layer for
employees, agents and apps", with permissions, guardrails, evals, an orchestrator and
enterprise MCP gateways, offered as multi-tenant SaaS, single-tenant, or in your own
cloud account ([source](https://www.wonderful.ai/ai-os?view=full)).
- **Sierra** is a conversational AI platform for customer experience.
Its Agent SDK uses a declarative language with deterministic guardrails, and agents
are tested in simulations against mock APIs before release
([source](https://sierra.ai/blog/agent-development-life-cycle)).
- **Decagon** builds customer-service agents from natural-language
"Agent Operating Procedures". Its simulations generate tests from those procedures and
run in CI/CD pipelines ([source](https://decagon.ai/blog/the-next-generation-of-simulations)).
- **Salesforce Agentforce** runs agents inside Salesforce, with the
Einstein Trust Layer, guardrails, an audit trail of agent actions, and test generation
([source](https://www.salesforce.com/agentforce/how-it-works/)).
- **ServiceNow AI Control Tower** is a workspace to govern the lifecycle
of AI assets, with an inventory of agents, tools and MCP servers, approval playbooks for
registering MCP servers, and classification against NIST AI RMF and the EU AI Act
([source](https://www.servicenow.com/docs/r/intelligent-experiences/aict-exploring.html)).
- **Microsoft Copilot Studio and Agent 365**: Copilot Studio builds
agents without code, with lifecycle management and approval gates
([source](https://www.microsoft.com/en-us/microsoft-copilot/microsoft-copilot-studio));
Agent 365, generally available since May 2026, is a control plane to observe, govern
and secure agents ([source](https://www.microsoft.com/en-us/security/blog/2026/05/01/microsoft-agent-365-now-generally-available-expands-capabilities-and-integrations/)).
- **Google Gemini Enterprise Agent Platform** provides a runtime, an
agent registry, agent identity, and an Agent Gateway that is "a central policy
enforcement point to govern all agent tool calls"
([source](https://docs.cloud.google.com/gemini-enterprise-agent-platform/overview)).
- **AWS Bedrock AgentCore** is a platform for production agents with any
framework or model. Its Policy feature evaluates every tool call with default-deny,
can require a prior approval, and uses automated reasoning to flag policies that
always allow or always deny ([source](https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/policy-core-concepts.html)).

**How KeelSpec relates.** Several of these now offer serious policy
and testing features, and if you run on one of them you should use them. What
KeelSpec adds is a definition that lives in your repository rather than in a vendor's
console, a CI check across every path of a workflow, and evidence a third party can
verify without trusting the vendor. It is vendor-neutral, so the same spec can govern
agents on more than one platform.

## AI governance and model risk platforms

- **Credo AI**: a registry of agents, models and vendors, policy packs
for the EU AI Act, NIST AI RMF and ISO 42001, and audit-ready evidence
([source](https://www.credo.ai)).
- **Holistic AI**: inventory and shadow-AI discovery, pre-launch testing
and red teaming, and agents that block or escalate non-compliant actions
([source](https://www.holisticai.com)).
- **IBM watsonx.governance**: governance for AI built anywhere, with
shadow-AI detection, monitoring and compliance evidence capture, in the cloud or on
premises ([source](https://www.ibm.com/products/watsonx-governance)).
- **ModelOp**: a system of record for every AI asset, with evidence
mapped to regulations ([source](https://www.modelop.com)).

**How KeelSpec relates.** These platforms work across the whole
organisation: finding AI, assessing risk, and mapping controls to regulations.
KeelSpec works inside one team's repository and produces the engineering evidence
those programmes ask for: an agent inventory derived from the enforced spec, scenario
results, and content-addressed records. KeelSpec does not map anything to a regulation
and makes no compliance claim.

## Guardrails and AI security

- **NVIDIA NeMo Guardrails**: open source (Apache-2.0) programmable
controls for LLM and agent applications, including checks on tool names and arguments
before a tool runs ([source](https://github.com/NVIDIA/NeMo-Guardrails)).
- **Guardrails AI**: an open-source framework of input and output guards
built from validators ([source](https://github.com/guardrails-ai/guardrails)).
- **Microsoft Agent Governance Toolkit**: an open-source (MIT) toolkit,
released in April 2026, that intercepts every tool call in deterministic code, with
policies in YAML, Rego or Cedar including require-approval, and a tamper-evident audit
log ([source](https://opensource.microsoft.com/blog/2026/04/02/introducing-the-agent-governance-toolkit/)).
Of everything on this page, its policy layer is the closest to KeelSpec's.
- **Zenity**: a platform for agent security and governance, covering
discovery, posture and runtime inspection of tool calls ([source](https://zenity.io)).
- Several AI security companies have been acquired: Lakera by Check Point
([source](https://www.checkpoint.com/press-releases/check-point-acquires-lakera-to-deliver-end-to-end-ai-security-for-enterprises/)),
Invariant Labs by Snyk ([source](https://snyk.io/news/snyk-acquires-invariant-labs-to-accelerate-agentic-ai-security-innovation)),
Prompt Security by SentinelOne ([source](https://investors.sentinelone.com/press-releases/news-details/2025/SentinelOne-to-Acquire-Prompt-Security-to-Advance-GenAI-Security-and-Agent-Security-Strategy/default.aspx))
and Protect AI by Palo Alto Networks ([source](https://www.paloaltonetworks.com/company/press/2025/palo-alto-networks-completes-acquisition-of-protect-ai)).

**How KeelSpec relates.** Guardrails inspect what goes into and comes
out of a model; security products detect attacks. KeelSpec decides which tool calls
may run at all, and its scenarios show that the decision holds even when a model
obeys an injected instruction. The two fit together: use a detector for content and
KeelSpec for actions.

## MCP gateways

- **Docker MCP Gateway** (MIT): runs MCP servers in isolated containers
with per-profile tool allowlists, secrets handling and call tracing
([source](https://docs.docker.com/ai/mcp-catalog-and-toolkit/mcp-gateway/)).
- **Kong AI Gateway**: MCP tool access lists with default-deny and logging
of every tool call ([source](https://konghq.com/blog/product-releases/mcp-tool-acls-ai-gateway)).
- **Cloudflare MCP server portals**: identity-based policies for which
MCP tools a user may reach ([source](https://developers.cloudflare.com/cloudflare-one/access-controls/ai-controls/mcp-portals/)).
- **IBM ContextForge** (Apache-2.0) and **agentgateway**
(a Linux Foundation project): MCP registries and proxies with authorisation and
telemetry ([ContextForge](https://github.com/IBM/mcp-context-forge),
[agentgateway](https://agentgateway.dev)).

**How KeelSpec relates.** A gateway enforces access on the network and
handles identity and secrets, which KeelSpec deliberately does not. KeelSpec declares,
per agent, which operations are allowed and under which conditions, and checks that
in CI. The allowlist a gateway enforces could be generated from the same files; that
export is on the roadmap, not built yet.

## Agent frameworks and workflow engines

- **LangGraph** (MIT): an agent runtime and orchestration framework with
human-in-the-loop approvals ([source](https://www.langchain.com/langgraph)).
- **CrewAI** (MIT): multi-agent framework with deterministic Flows
([source](https://github.com/crewAIInc/crewAI)).
- **Mastra**: a TypeScript framework for agents and workflows, with
memory, tool approvals, tracing, and evals that can run in CI
([source](https://mastra.ai/docs)). It is Apache-2.0 apart from its `ee/`
directories, which have an enterprise licence
([licence](https://github.com/mastra-ai/mastra/blob/main/LICENSE.md)). Added and
checked on 16 December 2026. Mastra Factory is covered under software factories below.
- **Temporal** (MIT): durable execution, self-hosted or in Temporal Cloud
([source](https://temporal.io)).
- **n8n**: workflow automation under its Sustainable Use License, self-hosted
or in the cloud, with human approval steps ([source](https://n8n.io)).

**How KeelSpec relates.** These are how you build and run agents and
workflows in code. KeelSpec's workflows are declared as data so that every path can be
checked before anything runs; a durable engine such as Temporal is a natural place to
execute them at scale.

## Spec-driven development and software factories

- **GitHub Spec Kit** (MIT), **Kiro** from AWS and
**Tessl** help coding agents build software from specifications kept as
files ([Spec Kit](https://github.com/github/spec-kit),
[Kiro](https://kiro.dev/docs/specs/), [Tessl](https://tessl.io)).
- **Mastra Factory** takes work from an issue to a reviewed pull request
on a configurable board ([source](https://factory.mastra.ai/what-is-factory)). On its
standard board, plans wait for a person's approval
([source](https://factory.mastra.ai/using/work-and-approvals)), and new commits from
someone with write access trigger another review. Boards are edited in its web interface
or defined in code ([source](https://factory.mastra.ai/configure/boards-and-rules)). It
documents an audit log, app previews, Slack and Linear, and can run on Mastra's platform
or be fully self-hosted. Added and checked on 16 December 2026.

**How KeelSpec relates.** KeelSpec shares the idea that specifications
belong in the repository. It also covers the software lifecycle, but its governed-agent
features specify agents that run in production, not only the software a coding agent
writes.

KeelSpec's [factory line](/factory.html) covers similar ground to Mastra
Factory from a different starting point. Mastra Factory gives a team a shared workspace
where agents pick up and carry out work. KeelSpec is a command-line tool and a CI check:
the features, risk tiers and approval rules are files in the repository, and
`keelspec merge-check` fails if files change after the AI approver has signed
off.

## Where KeelSpec is different

- **The governance is files in your repository, gated by CI.** Agents,
tools, policies, scenarios and workflows are reviewed and versioned like code, and
`keelspec validate` runs as a required check, so a failing spec blocks the merge.
- **It checks every path through a workflow.** `keelspec validate`
fails if any route reaches a step that moves money without passing a person's approval
(PAC-083). We have not seen this check over a whole workflow graph documented
elsewhere; AWS AgentCore's automated reasoning over individual policies is the nearest.
- **Its tests show the policy held, not that a model behaved.** Scenarios
replay offline with a deliberately naive scripted model that obeys injected
instructions, so a passing scenario means the policy stopped the action.
- **It is vendor-neutral and self-hosted**, Apache-2.0, with no default
model endpoint, so it can sit beside whichever platform runs your agents.
- **It treats money as its own kind of side effect.** Every tool operation
is classed none, read, write or money, and the checks treat money operations
specially. That comes from building it for payments teams first.

## Where others are stronger

- **Running agents in production.** Hosted, multi-channel agents at scale,
with published security certifications, are what the agent platforms sell. KeelSpec
runs one agent at a time and is not a hosted service.
- **Measuring how well a model does the job.** Mastra, Wonderful and
others document evals. KeelSpec's scenarios test the policy with a scripted model;
running them against a real model is on the roadmap, not built yet.
- **A shared workspace for coding agents.** Mastra Factory offers boards,
cloud sandboxes, app previews and Slack. KeelSpec has a local web page for approvals and
audit, and runs builders in git worktrees.
- **Finding agents nobody declared.** ServiceNow, Agent 365, Credo AI,
Holistic AI and Zenity discover AI across the estate. KeelSpec sees only what is in the
repository.
- **Detecting attacks in content.** Guardrails and AI security products
ship trained detectors and continuous red teaming.
- **Mapping to regulations.** Governance platforms map controls to the EU
AI Act, NIST AI RMF, ISO 42001 and others. KeelSpec makes no compliance claim.
- **Identity and network enforcement.** Cloud gateways and MCP gateways
enforce access with enterprise identity providers and manage secrets.

See it working in twenty minutes:
[Get started](/get-started.html).

[Back to the front page](/)
