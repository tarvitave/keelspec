"""The /learn/ course and the pet store it builds on.

The course's promise is that every replay is a real run: these tests fail when the
pet store stops validating, when a recording no longer matches what its commands
print, or when the committed pages fall behind the generator.
"""
from __future__ import annotations

import contextlib
import io
import pathlib
import re
import sys

import pytest

REPO = pathlib.Path(__file__).resolve().parents[1]
EXAMPLE = REPO / "examples" / "pet-store"
TOOLS = REPO / "site" / "tools"
PUBLIC = REPO / "site" / "public"


def keelspec(*args: str) -> tuple[int, str]:
    from keelspec.cli import main
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
        try:
            code = main(["-C", str(EXAMPLE), *args])
        except SystemExit as exc:
            code = int(exc.code or 0)
    return code, buf.getvalue()


@pytest.fixture(scope="module")
def site_tools():
    sys.path.insert(0, str(TOOLS))
    try:
        yield
    finally:
        sys.path.remove(str(TOOLS))


def test_the_pet_store_validates():
    code, out = keelspec("validate")
    assert code == 0, out
    assert "0 error(s), 0 warning(s)" in out


def test_every_pet_store_scenario_passes():
    code, out = keelspec("simulate")
    assert code == 0, out
    assert "8/8 scenario(s) passed" in out


def test_the_replays_are_real_runs_and_current(site_tools):
    pytest.importorskip("mcp")          # lesson 3 starts the real MCP servers
    import learn_casts
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        code = learn_casts.main(["--check"])
    assert code == 0, buf.getvalue()[-4000:]


def test_the_course_pages_are_current(site_tools):
    import render_pages
    from render_blog import page

    for name in render_pages.learn_page.pages():
        title, desc, body = render_pages.PAGES[name]
        committed = (PUBLIC / name).read_text(encoding="utf-8")
        committed = re.sub(r"\?v=[0-9a-f]+", "", committed)
        assert committed == page(title, desc, body, "/" + name,
                                 render_pages.HEADS.get(name, "")), (
            f"site/public/{name} is stale -- run: python site/tools/render_pages.py, "
            "render_markdown.py, render_sitemap.py and fingerprint_assets.py")
        assert (PUBLIC / name).with_suffix(".md").exists()


def test_every_lesson_has_a_replay_and_a_narration_script(site_tools):
    import learn_page
    for lesson in learn_page.LESSONS:
        assert 'data-replay' in lesson["body"], lesson["slug"]
        assert lesson["narration"], lesson["slug"]
        assert (learn_page.CASTS / f"{lesson['slug']}.json").exists(), lesson["slug"]
