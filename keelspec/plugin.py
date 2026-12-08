"""The extension seam — how a project layers its own rules on the generic engine.

The core engine does loading + schema/id/reference/enum/staleness checks. Real
projects need more: cross-file checks (does this ``links.code`` path exist?), derived
bundle fields (reverse edges, rollups), extra generated outputs (a runtime catalogue),
and project-specific diagnostic codes. A **plugin** registers those without forking the
engine — which is what lets a rich project (e.g. a payments platform) migrate onto
KeelSpec with **no loss of functionality**.

A plugin is a Python module exposing ``register(registry)``::

    # product_hooks.py
    from keelspec import register as register_code

    def register(reg):
        register_code("PAC-900", "links.code path does not exist on disk")

        @reg.validator
        def code_paths_exist(bundle, config, root, report):
            ...  # report.add("PAC-900", ...)

        @reg.bundle_transformer
        def add_reverse_edges(bundle, config, root):
            ...  # mutate bundle in place

        reg.extra_output("build/catalogue.json", render_catalogue)  # + staleness-gated
"""
from __future__ import annotations

import importlib
import importlib.util
import pathlib
import sys
from collections.abc import Callable
from dataclasses import dataclass, field

# A validator receives the loaded bundle, the config, the root path, and the Report
# to append diagnostics to. A bundle_transformer mutates the bundle in place before
# it is written. An extra output renders a string for a committed generated file
# (staleness-gated exactly like the main bundle).
Validator = Callable[[dict, "object", pathlib.Path, "object"], None]
BundleTransformer = Callable[[dict, "object", pathlib.Path], None]
OutputRenderer = Callable[[dict, "object", pathlib.Path], str]


@dataclass
class Registry:
    validators: list[Validator] = field(default_factory=list)
    bundle_transformers: list[BundleTransformer] = field(default_factory=list)
    extra_outputs: list[tuple[str, OutputRenderer]] = field(default_factory=list)

    def validator(self, fn: Validator) -> Validator:
        self.validators.append(fn)
        return fn

    def bundle_transformer(self, fn: BundleTransformer) -> BundleTransformer:
        self.bundle_transformers.append(fn)
        return fn

    def extra_output(self, path: str, renderer: OutputRenderer) -> None:
        """Register an additional committed generated file, staleness-gated (PAC-060)."""
        self.extra_outputs.append((path, renderer))


def _is_path(spec: str) -> bool:
    return spec.endswith(".py") or "/" in spec or "\\" in spec


def resolve_plugin(cli: str | None, config: object = None,
                   config_path: str | pathlib.Path | None = None) -> str | None:
    """The plugin to load: ``-p`` when given, otherwise the config's ``plugin:``.

    A path in the config is relative to the config file's directory and comes back
    absolute, so it loads the same from any working directory. A module name comes
    back as is, with the config's directory put on ``sys.path`` so it can be imported.
    """
    if cli:
        return cli
    spec = getattr(config, "plugin", None)
    if not spec:
        return None
    base = pathlib.Path(config_path or ".").resolve().parent
    if _is_path(spec):
        return str((base / spec).resolve())
    if str(base) not in sys.path:
        sys.path.insert(0, str(base))
    return spec


def plugin_relpath(spec: str | None, root: str | pathlib.Path) -> str | None:
    """The plugin file's path relative to the project root, for the protected paths.

    None for a module name, or for a file outside the root."""
    if not spec or not _is_path(spec):
        return spec or None
    try:
        rel = pathlib.Path(spec).resolve().relative_to(pathlib.Path(root).resolve())
    except ValueError:
        return None
    return rel.as_posix()


def load_plugin(spec: str | None) -> Registry:
    """Load a plugin by dotted module name or file path; return its populated Registry.

    An empty/None spec yields an empty Registry (the pure-core behaviour). A plugin
    that cannot be found stops with a message saying so, not a traceback."""
    reg = Registry()
    if not spec:
        return reg
    p = pathlib.Path(spec)
    if _is_path(spec):
        if not p.is_file():
            raise SystemExit(f"plugin file not found: {spec}. Set `plugin:` in the config "
                             "to a path relative to the config file, or pass -p.")
        mod_spec = importlib.util.spec_from_file_location("_keelspec_plugin", p)
        module = importlib.util.module_from_spec(mod_spec)
        mod_spec.loader.exec_module(module)  # type: ignore[union-attr]
    else:
        try:
            module = importlib.import_module(spec)
        except ModuleNotFoundError as exc:
            # Only when the plugin itself is missing; a missing import inside the
            # plugin is the plugin's own error and keeps its traceback.
            if exc.name and (spec == exc.name or spec.startswith(exc.name + ".")):
                raise SystemExit(f"plugin module not found: {spec}. Set `plugin:` in the "
                                 "config to a module or a .py path relative to the config "
                                 "file, or pass -p.") from None
            raise
    register = getattr(module, "register", None)
    if register is None:
        raise SystemExit(f"plugin '{spec}' has no register(registry) function")
    register(reg)
    return reg
