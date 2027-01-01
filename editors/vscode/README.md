# KeelSpec for VS Code

Diagnostics, completion and navigation for a [KeelSpec](https://github.com/tarvitave/keelspec)
`product/` tree — the glossary, the constraints, the rules, the features and the
decisions that CI already gates.

## What it does

- **Diagnostics** — every `PAC-NNN` the gate reports, underlined on the line that
  caused it. `constraints: [CON-residency-pen]` is red as soon as you save, not when
  the pipeline goes red.
- **Completion** — field names for the artifact type you are in, and for a field's
  value: the ids of the type it must resolve to, or the members of its enum. Every
  offer comes from the same config the validator reads, so an accepted completion
  cannot be a `PAC-020` or a `PAC-030`.
- **Hover** — what an id means, and how many artifacts point at it.
- **Go to definition / Find all references** — jump to a rule; see everything that
  would break if you retired it.
- **Workspace symbols** — `Ctrl+T` over every artifact id in the tree.
- **Commands** — from the Command Palette, each runs the real `keelspec` CLI as a
  task, so what you read is exactly what CI would print:

  | Command | Runs |
  |---|---|
  | KeelSpec: Validate the product graph | `keelspec validate` |
  | KeelSpec: Rebuild the compiled bundle | `keelspec build` |
  | KeelSpec: Show slop signals for the working tree | `keelspec slop` |
  | KeelSpec: Show factory metrics (runs) | `keelspec runs` |
  | KeelSpec: Open approvals, runs and evidence | `keelspec ui --open` |

- **Status bar** — shows whether the language server is running; click it for the
  server's output.

## Requirements

The extension is a client. The server is the Python package:

```bash
pip install 'keelspec[lsp]'
```

It activates in any workspace containing a `product.config.yaml`. The server and the
CLI run on your machine; the extension sends nothing anywhere.

## Settings

| Setting | Default | What it is |
|---|---|---|
| `keelspec.enable` | `true` | Run the server in this workspace. |
| `keelspec.path` | `keelspec` | The executable. Set an absolute path to pin a virtualenv. |
| `keelspec.config` | `product.config.yaml` | Config path, relative to the workspace root. |
| `keelspec.plugin` | `""` | Project plugin module or file (the `-p` flag). |

Using a virtualenv? Point `keelspec.path` at it — `.venv/bin/keelspec`, or
`.venv/Scripts/keelspec.exe` on Windows.

## One judge

Diagnostics come from `keelspec validate` itself, run over the files **on disk** —
the same bytes CI will read. Nothing is re-implemented in TypeScript, so the editor
cannot tell you something is fine when the gate disagrees. The consequence worth
knowing: underlines refresh on **save**, not on every keystroke. That is the trade,
and it is deliberate — a project whose whole claim is a deterministic gate cannot
afford a second opinion about what passes.

Completion, hover and navigation do read your unsaved buffer, because they answer
"what is here?" rather than "is this allowed?".

## Building it

```bash
cd editors/vscode
npm ci
npm run typecheck
npm run package      # bundles with esbuild and writes keelspec-<version>.vsix
```

Install the `.vsix` with **Extensions: Install from VSIX…**, or press `F5` in this
folder for an Extension Development Host.

More at [keelspec.com/vscode.html](https://keelspec.com/vscode.html).
