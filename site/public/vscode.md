---
title: KeelSpec for VS Code — KeelSpec
description: Diagnostics, completion and navigation for your product/ tree in VS Code, Cursor and Windsurf, from the same gate CI runs. Install, commands and settings.
url: https://keelspec.com/vscode.html
---
# KeelSpec for VS Code

Your `product/` tree checked as you write it: diagnostics,
completion and navigation from the same gate CI runs. Works in VS Code, and in Cursor,
Windsurf and VSCodium through Open VSX.

## Install

**1. The server.** The extension is a client; the server is the Python
package, with its language-server extra:

```
pip install 'keelspec[lsp]'
```

**2. The extension.** In the Extensions view, search for
**KeelSpec** and install the one published by `tarvitave`. Or
from a terminal:

```
code --install-extension tarvitave.keelspec
```

Listings: [Visual Studio Marketplace](https://marketplace.visualstudio.com/items?itemName=tarvitave.keelspec)
and [Open VSX](https://open-vsx.org/extension/tarvitave/keelspec) (Cursor,
Windsurf, VSCodium, Gitpod).

It switches on in any folder that contains a `product.config.yaml`.
The status bar shows **KeelSpec** with a tick once the server is running.
If `keelspec` isn't on your PATH, it tells you how to install it.

## What it does

- **Diagnostics.** Every `PAC-NNN` the gate reports, on the
line that caused it, as soon as you save. `constraints: [CON-residency-pen]`
turns red in the editor, not twenty minutes later in CI.
- **Completion.** Field names for the artifact you're in. In a field's
value, the ids of the type it must reference, or the members of its enum. Both come
from the same config the gate reads, so an accepted completion can't be a broken
reference (`PAC-020`) or an enum violation (`PAC-030`).
- **Hover.** What an id means, and how many artifacts point at it.
- **Go to definition and find references.** Jump to a rule, or see
everything that would break if you retired it.
- **Symbols.** Jump to any artifact id in the tree by name.
- **Commands.** Run `validate`, `build`,
`slop`, `runs` and `ui` without leaving the editor.
The output is the CLI's own, word for word.

## One judge

The plugin has no validation of its own. Everything it shows comes from
`keelspec lsp` and the `keelspec` CLI, the same Python your CI
runs, so the editor can never say green while the gate says `PAC-020`.

The one thing to know: diagnostics come from the files *on disk*, the same
bytes CI reads, so they refresh when you **save**, not on every keystroke.
Completion, hover and navigation do read your unsaved text, because they answer
"what is here?" rather than "is this allowed?".

The server and the CLI run on your machine. The plugin sends nothing anywhere.

## Commands

Open the Command Palette (`Ctrl+Shift+P`, or `Cmd+Shift+P` on
a Mac) and type **KeelSpec**. Each command runs the CLI as a task in the
terminal panel.

## Settings

In a multi-root workspace the server starts in the folder that holds
`product.config.yaml`.

## Requirements

- VS Code 1.90 or later, or an editor built on it that installs from Open VSX.
- Python 3.10 or later with `keelspec[lsp]` installed.

Source: [editors/vscode](https://github.com/tarvitave/keelspec/tree/main/editors/vscode).
Using IntelliJ IDEA, PyCharm or another JetBrains IDE? See the
[JetBrains plugin](/jetbrains.html).

[Back to the front page](/)
