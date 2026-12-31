---
title: KeelSpec for JetBrains IDEs — KeelSpec
description: Diagnostics, completion and navigation for your product/ tree in IntelliJ IDEA, PyCharm and other JetBrains IDEs, from the same gate CI runs.
url: https://keelspec.com/jetbrains.html
---
# KeelSpec for JetBrains IDEs

Your `product/` tree checked as you write it, in IntelliJ
IDEA, PyCharm, WebStorm, GoLand and the other JetBrains IDEs: diagnostics, completion
and navigation from the same gate CI runs.

## Install

**1. The server.** The plugin is a client; the server is the Python
package, with its language-server extra:

```
pip install 'keelspec[lsp]'
```

**2. The plugin.** Open **Settings | Plugins**, choose
the **Marketplace** tab, search for **KeelSpec** and install
it. Restart the IDE if it asks.

It starts when you open a markdown file in a project whose root holds a
`product.config.yaml`. The **Language Services** widget in the
status bar shows the KeelSpec server and links to its settings.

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

Under **Tools | KeelSpec**, or by name from **Find Action**
(`Ctrl+Shift+A`, or `Cmd+Shift+A` on a Mac). Each runs the CLI in
the Run tool window.

In the editor, the IDE's own actions use the server: **Quick
Documentation**, **Go to Declaration**, **Find
Usages** and **Go to Symbol**.

## Settings

**Settings | Tools | KeelSpec**, stored per project in
`.idea/keelspec.xml`.

## Requirements

- A JetBrains IDE at version 2025.3 or later: IntelliJ IDEA (including the free
unified edition), PyCharm, WebStorm, GoLand, PhpStorm, RubyMine, CLion, RustRover,
Rider, DataGrip or DataSpell. These include JetBrains' language-server support.
- Not Android Studio or open-source builds of IntelliJ IDEA, which don't include it.
- Python 3.10 or later with `keelspec[lsp]` installed.

Source: [editors/jetbrains](https://github.com/tarvitave/keelspec/tree/main/editors/jetbrains).
Using VS Code, Cursor or Windsurf? See the [VS Code extension](/vscode.html).

[Back to the front page](/)
