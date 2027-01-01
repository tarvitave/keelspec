# Changelog

## 1.0.0 - 2026-12-30

- First Marketplace and Open VSX release.
- Commands that run `keelspec validate`, `build`, `slop`, `runs` and `ui --open` as
  tasks, so their output is the CLI's own.
- A status bar item that shows whether the language server is running.
- In a multi-root workspace, the server starts in the folder that holds
  `product.config.yaml`, not just the first folder.
- Bundled with esbuild, so every runtime dependency ships inside the extension.
- Requires VS Code 1.90 or later.

## 0.1.0

- The language server client: diagnostics, completion, hover, go-to-definition,
  find-references and workspace symbols over `keelspec lsp`. Never published.
