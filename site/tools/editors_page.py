"""The /vscode and /jetbrains pages: the editor plugins.

Both plugins are clients of ``keelspec lsp`` and the ``keelspec`` CLI, so the two pages
share what the server does and differ in how you install and drive them. The listing
links below are the directories' standard URLs for the ids in editors/vscode/package.json
and editors/jetbrains/src/main/resources/META-INF/plugin.xml; keep them in step.
"""
from __future__ import annotations

import html


def code(text: str) -> str:
    return f"<pre><code>{html.escape(text.strip(chr(10)))}</code></pre>"


SERVER = code("pip install 'keelspec[lsp]'")

WHAT = """
<h2>What it does</h2>
<ul>
<li><strong>Diagnostics.</strong> Every <code>PAC-NNN</code> the gate reports, on the
line that caused it, as soon as you save. <code>constraints: [CON-residency-pen]</code>
turns red in the editor, not twenty minutes later in CI.</li>
<li><strong>Completion.</strong> Field names for the artifact you're in. In a field's
value, the ids of the type it must reference, or the members of its enum. Both come
from the same config the gate reads, so an accepted completion can't be a broken
reference (<code>PAC-020</code>) or an enum violation (<code>PAC-030</code>).</li>
<li><strong>Hover.</strong> What an id means, and how many artifacts point at it.</li>
<li><strong>Go to definition and find references.</strong> Jump to a rule, or see
everything that would break if you retired it.</li>
<li><strong>Symbols.</strong> Jump to any artifact id in the tree by name.</li>
<li><strong>Commands.</strong> Run <code>validate</code>, <code>build</code>,
<code>slop</code>, <code>runs</code> and <code>ui</code> without leaving the editor.
The output is the CLI's own, word for word.</li>
</ul>

<h2>One judge</h2>
<p>The plugin has no validation of its own. Everything it shows comes from
<code>keelspec lsp</code> and the <code>keelspec</code> CLI, the same Python your CI
runs, so the editor can never say green while the gate says <code>PAC-020</code>.</p>
<p>The one thing to know: diagnostics come from the files <em>on disk</em>, the same
bytes CI reads, so they refresh when you <strong>save</strong>, not on every keystroke.
Completion, hover and navigation do read your unsaved text, because they answer
"what is here?" rather than "is this allowed?".</p>
<p>The server and the CLI run on your machine. The plugin sends nothing anywhere.</p>
"""

SETTINGS_ROWS = """
<tr><td>Executable</td><td><code>keelspec</code></td><td>The command to run. An
absolute path pins a virtualenv: <code>.venv/bin/keelspec</code>, or
<code>.venv\\Scripts\\keelspec.exe</code> on Windows.</td></tr>
<tr><td>Config</td><td><code>product.config.yaml</code></td><td>Path to the config,
relative to the project root.</td></tr>
<tr><td>Plugin</td><td>empty</td><td>Your project's plugin module or <code>.py</code>
file, the <code>-p</code> flag. Or set <code>plugin:</code> in
<code>product.config.yaml</code>, which every surface reads.</td></tr>
"""


VSCODE_BODY = f"""
<span class="eyebrow">Editors</span>
<h1>KeelSpec for VS Code</h1>
<p class="lede">Your <code>product/</code> tree checked as you write it: diagnostics,
completion and navigation from the same gate CI runs. Works in VS Code, and in Cursor,
Windsurf and VSCodium through Open VSX.</p>

<h2>Install</h2>
<p><strong>1. The server.</strong> The extension is a client; the server is the Python
package, with its language-server extra:</p>
{SERVER}
<p><strong>2. The extension.</strong> In the Extensions view, search for
<strong>KeelSpec</strong> and install the one published by <code>tarvitave</code>. Or
from a terminal:</p>
{code("code --install-extension tarvitave.keelspec")}
<p>Listings: <a href="https://marketplace.visualstudio.com/items?itemName=tarvitave.keelspec">Visual Studio Marketplace</a>
and <a href="https://open-vsx.org/extension/tarvitave/keelspec">Open VSX</a> (Cursor,
Windsurf, VSCodium, Gitpod).</p>
<p>It switches on in any folder that contains a <code>product.config.yaml</code>.
The status bar shows <strong>KeelSpec</strong> with a tick once the server is running.
If <code>keelspec</code> isn't on your PATH, it tells you how to install it.</p>
{WHAT}
<h2>Commands</h2>
<p>Open the Command Palette (<code>Ctrl+Shift+P</code>, or <code>Cmd+Shift+P</code> on
a Mac) and type <strong>KeelSpec</strong>. Each command runs the CLI as a task in the
terminal panel.</p>
<table>
<thead><tr><th>Command</th><th>Runs</th></tr></thead>
<tbody>
<tr><td>Validate the product graph</td><td><code>keelspec validate</code></td></tr>
<tr><td>Rebuild the compiled bundle</td><td><code>keelspec build</code></td></tr>
<tr><td>Show slop signals for the working tree</td><td><code>keelspec slop</code></td></tr>
<tr><td>Show factory metrics (runs)</td><td><code>keelspec runs</code></td></tr>
<tr><td>Open approvals, runs and evidence</td><td><code>keelspec ui --open</code></td></tr>
<tr><td>Restart language server</td><td></td></tr>
</tbody>
</table>

<h2>Settings</h2>
<table>
<thead><tr><th>Setting</th><th>Default</th><th>What it is</th></tr></thead>
<tbody>
<tr><td><code>keelspec.enable</code></td><td><code>true</code></td><td>Run the server in
this workspace.</td></tr>
{SETTINGS_ROWS.replace("<td>Executable</td>", "<td><code>keelspec.path</code></td>")
              .replace("<td>Config</td>", "<td><code>keelspec.config</code></td>")
              .replace("<td>Plugin</td>", "<td><code>keelspec.plugin</code></td>")}
</tbody>
</table>
<p>In a multi-root workspace the server starts in the folder that holds
<code>product.config.yaml</code>.</p>

<h2>Requirements</h2>
<ul>
<li>VS Code 1.90 or later, or an editor built on it that installs from Open VSX.</li>
<li>Python 3.10 or later with <code>keelspec[lsp]</code> installed.</li>
</ul>

<p>Source: <a href="https://github.com/tarvitave/keelspec/tree/main/editors/vscode">editors/vscode</a>.
Using IntelliJ IDEA, PyCharm or another JetBrains IDE? See the
<a href="/jetbrains.html">JetBrains plugin</a>.</p>
"""


JETBRAINS_BODY = f"""
<span class="eyebrow">Editors</span>
<h1>KeelSpec for JetBrains IDEs</h1>
<p class="lede">Your <code>product/</code> tree checked as you write it, in IntelliJ
IDEA, PyCharm, WebStorm, GoLand and the other JetBrains IDEs: diagnostics, completion
and navigation from the same gate CI runs.</p>

<h2>Install</h2>
<p><strong>1. The server.</strong> The plugin is a client; the server is the Python
package, with its language-server extra:</p>
{SERVER}
<p><strong>2. The plugin.</strong> Open <strong>Settings | Plugins</strong>, choose
the <strong>Marketplace</strong> tab, search for <strong>KeelSpec</strong> and install
it. Restart the IDE if it asks.</p>
<p>It starts when you open a markdown file in a project whose root holds a
<code>product.config.yaml</code>. The <strong>Language Services</strong> widget in the
status bar shows the KeelSpec server and links to its settings.</p>
{WHAT}
<h2>Commands</h2>
<p>Under <strong>Tools | KeelSpec</strong>, or by name from <strong>Find Action</strong>
(<code>Ctrl+Shift+A</code>, or <code>Cmd+Shift+A</code> on a Mac). Each runs the CLI in
the Run tool window.</p>
<table>
<thead><tr><th>Action</th><th>Runs</th></tr></thead>
<tbody>
<tr><td>Validate the Product Graph</td><td><code>keelspec validate</code></td></tr>
<tr><td>Rebuild the Compiled Bundle</td><td><code>keelspec build</code></td></tr>
<tr><td>Show Slop Signals for the Working Tree</td><td><code>keelspec slop</code></td></tr>
<tr><td>Show Factory Metrics</td><td><code>keelspec runs</code></td></tr>
<tr><td>Open Approvals, Runs and Evidence</td><td><code>keelspec ui --open</code></td></tr>
</tbody>
</table>
<p>In the editor, the IDE's own actions use the server: <strong>Quick
Documentation</strong>, <strong>Go to Declaration</strong>, <strong>Find
Usages</strong> and <strong>Go to Symbol</strong>.</p>

<h2>Settings</h2>
<p><strong>Settings | Tools | KeelSpec</strong>, stored per project in
<code>.idea/keelspec.xml</code>.</p>
<table>
<thead><tr><th>Setting</th><th>Default</th><th>What it is</th></tr></thead>
<tbody>
<tr><td>Run the language server</td><td>on</td><td>Turn it off for this project.</td></tr>
{SETTINGS_ROWS}
</tbody>
</table>

<h2>Requirements</h2>
<ul>
<li>A JetBrains IDE at version 2025.3 or later: IntelliJ IDEA (including the free
unified edition), PyCharm, WebStorm, GoLand, PhpStorm, RubyMine, CLion, RustRover,
Rider, DataGrip or DataSpell. These include JetBrains' language-server support.</li>
<li>Not Android Studio or open-source builds of IntelliJ IDEA, which don't include it.</li>
<li>Python 3.10 or later with <code>keelspec[lsp]</code> installed.</li>
</ul>

<p>Source: <a href="https://github.com/tarvitave/keelspec/tree/main/editors/jetbrains">editors/jetbrains</a>.
Using VS Code, Cursor or Windsurf? See the <a href="/vscode.html">VS Code extension</a>.</p>
"""
