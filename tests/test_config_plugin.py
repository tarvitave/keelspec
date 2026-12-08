"""`plugin:` in product.config.yaml: every command loads the project's plugin.

A project that builds with `-p product_hooks.py` used to get a false PAC-060 from
anything that ran a bare `keelspec validate`: the Claude Code hook, the MCP server.
The bundle held the plugin's fields and the check ran without them. Naming the
plugin in the config fixes that for every caller at once.
"""
from __future__ import annotations

import json
import os
import pathlib
import subprocess
import sys

import pytest

from keelspec.cli import main

REPO = pathlib.Path(__file__).resolve().parent.parent
CLI = "import sys; from keelspec.cli import main; sys.exit(main(sys.argv[1:]))"
HOOK = REPO / "packaging" / "claude-code-plugin" / "scripts" / "check_spec.py"

CONFIG = """\
product_dir: product
output: build/product.generated.json
types:
  - name: features
    dir: features
    id_prefix: "FEAT-"
    fields: [title]
"""

# Adds an index to the bundle, so a bundle built with it differs from one without.
HOOKS = '''
def register(reg):
    @reg.bundle_transformer
    def index(bundle, config, root):
        bundle["title_index"] = {f["id"]: f["title"] for f in bundle["features"]}
'''

OTHER = '''
def register(reg):
    @reg.bundle_transformer
    def index(bundle, config, root):
        bundle["title_index"] = {"something": "else"}
'''


def project(root: pathlib.Path, plugin_line: str = "plugin: tools/product_hooks.py\n"):
    (root / "product" / "features").mkdir(parents=True)
    (root / "product" / "features" / "FEAT-a.md").write_text(
        "---\nid: FEAT-a\ntitle: A feature\n---\n", encoding="utf-8")
    (root / "tools").mkdir()
    (root / "tools" / "product_hooks.py").write_text(HOOKS, encoding="utf-8")
    (root / "other_hooks.py").write_text(OTHER, encoding="utf-8")
    (root / "product.config.yaml").write_text(CONFIG + plugin_line, encoding="utf-8")
    return root


def run(root, *argv):
    return main(["-C", str(root), *argv])


def codes(root, capsys) -> list[str]:
    capsys.readouterr()
    run(root, "validate", "--json")
    return [f["code"] for f in json.loads(capsys.readouterr().out)["findings"]]


def test_a_bare_validate_loads_the_plugin_the_config_names(tmp_path, capsys):
    root = project(tmp_path)
    assert run(root, "build") == 0
    bundle = json.loads((root / "build" / "product.generated.json").read_text())
    assert bundle["title_index"] == {"FEAT-a": "A feature"}
    assert run(root, "validate") == 0
    assert "PAC-060" not in codes(root, capsys)


def test_without_plugin_in_the_config_the_bundle_looks_stale(tmp_path, capsys):
    """The bug as reported: built with -p, validated without it."""
    root = project(tmp_path, plugin_line="")
    assert run(root, "-p", str(root / "tools" / "product_hooks.py"), "build") == 0
    assert run(root, "validate") == 1
    assert "PAC-060" in codes(root, capsys)


def test_dash_p_still_wins_over_the_config(tmp_path, capsys):
    root = project(tmp_path)
    assert run(root, "build") == 0
    # a different plugin on the command line is used instead, so the bundle differs
    assert run(root, "-p", str(root / "other_hooks.py"), "validate") == 1
    # and -p rescues a config whose plugin is missing
    (root / "product.config.yaml").write_text(CONFIG + "plugin: gone.py\n", encoding="utf-8")
    assert run(root, "-p", str(root / "tools" / "product_hooks.py"), "validate") == 0


def test_the_config_path_is_relative_to_the_config_file_not_the_cwd(tmp_path, monkeypatch):
    root = project(tmp_path / "proj")
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    monkeypatch.chdir(elsewhere)
    assert run(root, "build") == 0
    assert run(root, "validate") == 0


def test_a_module_name_in_the_config_imports_from_the_config_directory(tmp_path):
    root = project(tmp_path, plugin_line="plugin: acme_keelspec_hooks_b8f1\n")
    (root / "acme_keelspec_hooks_b8f1.py").write_text(HOOKS, encoding="utf-8")
    try:
        assert run(root, "build") == 0
        bundle = json.loads((root / "build" / "product.generated.json").read_text())
        assert "title_index" in bundle
    finally:
        sys.modules.pop("acme_keelspec_hooks_b8f1", None)


@pytest.mark.parametrize("line, words", [("plugin: tools/missing.py\n", "plugin file not found"),
                                         ("plugin: no_such_module_q7\n", "plugin module not found")])
def test_a_missing_plugin_is_a_clear_error_not_a_traceback(tmp_path, line, words):
    root = project(tmp_path, plugin_line=line)
    env = {**os.environ, "PYTHONPATH": str(REPO)}
    out = subprocess.run([sys.executable, "-c", CLI, "-C", str(root), "validate"],
                         capture_output=True, text=True, env=env)
    assert out.returncode != 0
    assert words in out.stderr and "Traceback" not in out.stderr


def test_the_mcp_server_and_the_ui_use_the_config_plugin(tmp_path):
    from keelspec import mcp
    from keelspec.ui import Product
    root = project(tmp_path)
    assert run(root, "build") == 0
    cfg = root / "product.config.yaml"
    assert mcp.validate(mcp.build_index(cfg, root))["result"] == "pass"
    assert mcp.validate(Product(cfg, root).index())["result"] == "pass"
    # started with -p, the server uses that instead
    other = str(root / "other_hooks.py")
    assert mcp.validate(mcp.build_index(cfg, root, other))["result"] == "fail"


def test_the_claude_code_hook_needs_no_change(tmp_path):
    """check_spec.py runs `keelspec -C <root> validate`, so the config is enough."""
    root = project(tmp_path)
    assert run(root, "build") == 0
    event = json.dumps({"cwd": str(root),
                        "tool_input": {"file_path": str(root / "product/features/FEAT-a.md")}})
    env = {**os.environ, "PYTHONPATH": str(REPO)}
    out = subprocess.run([sys.executable, str(HOOK)], input=event, capture_output=True,
                         text=True, env=env)
    assert out.returncode == 0, out.stderr
    (root / "product.config.yaml").write_text(CONFIG, encoding="utf-8")
    out = subprocess.run([sys.executable, str(HOOK)], input=event, capture_output=True,
                         text=True, env=env)
    assert out.returncode == 2 and "PAC-060" in out.stderr


def test_the_plugin_file_is_protected_from_builders(tmp_path):
    from keelspec.config import load_config
    from keelspec.plugin import plugin_relpath, resolve_plugin
    root = project(tmp_path)
    cfg = root / "product.config.yaml"
    spec = resolve_plugin(None, load_config(cfg), cfg)
    assert plugin_relpath(spec, root) == "tools/product_hooks.py"
    assert plugin_relpath("pkg.hooks", root) == "pkg.hooks"
