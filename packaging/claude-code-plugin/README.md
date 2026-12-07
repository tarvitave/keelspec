# KeelSpec for Claude Code

A Claude Code plugin that brings KeelSpec's gate into the editing loop:

- **A validate-on-edit hook.** After Claude edits a spec under your product
  directory (or `product.config.yaml`), the hook runs `keelspec validate`. Findings
  go back to Claude, which fixes the spec in its next step.
- **The product graph over MCP.** `keelspec mcp` gives Claude read access to your
  specs, the gate, agent cards, the inventory, run records, pending approvals and
  evidence. It can read; it cannot approve, edit or run anything.
- **Two skills.** `/keelspec:write-spec` writes artifacts that pass the gate.
  `/keelspec:run-line` runs features down the line and explains who must approve
  each change.

## Install

KeelSpec itself comes from PyPI. The plugin calls it, so install it first:

```bash
pip install keelspec
```

Then, in Claude Code:

```
/plugin marketplace add tarvitave/keelspec
/plugin install keelspec@keelspec
```

The hook needs `python` on your PATH. It is standard library only and never edits a
file.

## What it does not do

It does not merge, approve or sign anything, and it does not change your Claude Code
permissions. CI is still the judge: the hook is a fast echo of the same gate.
