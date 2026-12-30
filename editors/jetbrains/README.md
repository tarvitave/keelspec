# KeelSpec for JetBrains IDEs

Diagnostics, completion and navigation for a [KeelSpec](https://keelspec.com)
`product/` tree in IntelliJ IDEA, PyCharm, WebStorm, GoLand and the other JetBrains
IDEs, from the same gate CI runs. More at
[keelspec.com/jetbrains.html](https://keelspec.com/jetbrains.html).

## What it does

- **Diagnostics**: every `PAC-NNN` the gate reports, on the line that caused it, when
  you save.
- **Completion**: field names, and for a field's value the ids it must reference or the
  members of its enum.
- **Quick Documentation, Go to Declaration, Find Usages, Go to Symbol** over every
  artifact id.
- **Tools | KeelSpec**: runs `validate`, `build`, `slop`, `runs` and `ui --open` in the
  Run tool window.

It is a client of `keelspec lsp`, built on JetBrains' own LSP support, and has no
validation of its own. Install the server with:

```bash
pip install 'keelspec[lsp]'
```

Settings are under **Settings | Tools | KeelSpec**: the executable (an absolute path
pins a virtualenv), the config path and the project plugin.

## Requirements

A JetBrains IDE at 2025.3 or later that includes the LSP API: IntelliJ IDEA (the free
unified edition too), PyCharm, WebStorm, GoLand, PhpStorm, RubyMine, CLion, RustRover,
Rider, DataGrip or DataSpell. Android Studio and open-source IntelliJ builds don't
include it.

The plugin uses the `LspServer*` class names, deprecated in 2026.1.4 in favour of
`LspClient*` but kept working, so one build serves 2025.3 and later. Move to the new
names when 2025.3 support is dropped.

## Building it

Needs JDK 21. The Gradle wrapper downloads Gradle and the IntelliJ platform (1 to 2 GB
the first time).

```bash
cd editors/jetbrains
./gradlew buildPlugin     # build/distributions/keelspec-jetbrains-<version>.zip
./gradlew verifyPlugin    # JetBrains' compatibility checks
./gradlew runIde          # a sandbox IDE with the plugin installed
```

Install the zip with **Settings | Plugins | ⚙ | Install Plugin from Disk…**.

Publishing reads the Marketplace token from the `JETBRAINS_MARKETPLACE_TOKEN`
environment variable (`./gradlew publishPlugin`); never put it in a file.
