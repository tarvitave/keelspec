---
name: write-spec
description: Write or change a KeelSpec artifact (feature, policy, agent, workflow, tool, scenario) so it passes the gate. Use when editing files under the product directory of a repository with product.config.yaml.
argument-hint: "[artifact id or what to specify]"
---

You are editing product-as-code in a KeelSpec repository. The specs under the
product directory (see `product_dir` in `product.config.yaml`, usually `product/`)
are the source of truth: the gate validates them, agents are judged against them,
and people approve changes to them by pull request.

Before you write:

1. Read `product.config.yaml` for the artifact types, their required fields, the
   closed sets of allowed values (`enums`) and the references that must resolve.
   The `keelspec` MCP tools answer the same questions: `product_schema`,
   `product_allowed_values`, `product_get`, `product_references_to`.
2. Look at one existing artifact of the same type and follow its shape.

When you write:

- One artifact per file, markdown with YAML frontmatter. The `id` must start with
  the type's prefix and match the file name (`FEAT-refunds` in `FEAT-refunds.md`).
- Use only allowed values for enum fields, and reference only ids that exist.
- Acceptance criteria are testable statements, each one something a test can fail.
- Do not edit the compiled bundle (`build/…generated.json`) by hand; run
  `keelspec build`.

After every edit the plugin's hook runs `keelspec validate`. If it reports findings,
fix them before doing anything else. Each finding has a stable code (PAC-0xx);
`keelspec validate --json` gives them structured.

Never weaken a policy, a ceiling, an approver or a risk tier to make something pass.
That is a decision for a person, made in a pull request they review.

$ARGUMENTS
