"""The keelspec.com newsletter (site/api/newsletter.py): an issue is a post on the
site whether or not anyone has subscribed yet.

Offline: the database and the webroot are temporary, and nothing is sent. The site
API needs httpx, which the site's image has and the core install may not, so the
tests skip without it.
"""
from __future__ import annotations

import pathlib
import sys

import pytest

pytest.importorskip("httpx")

REPO = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "site" / "api"))

import newsletter as nl
import store


@pytest.fixture
def site(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "DB_PATH", tmp_path / "leads.db")
    monkeypatch.setattr(nl, "PUBLIC", tmp_path / "public")
    monkeypatch.setattr(nl, "POSTMARK_TOKEN", "test-token")
    store.init()
    return tmp_path / "public"


def test_issue_is_published_when_nobody_has_subscribed(site):
    issue_id = nl.save_draft("Gates before merges", "Agents propose, gates enforce.")

    result = nl.send(issue_id)

    assert result == {"ok": True, "recipients": 0, "published_only": True}
    with store.cursor() as conn:
        row = conn.execute("SELECT * FROM newsletters WHERE id = ?", (issue_id,)).fetchone()
    assert row["status"] == "sent"
    assert row["recipients"] == 0
    assert not row["error"]

    page = site / "newsletters" / f"{row['slug']}.html"
    assert page.exists()
    assert "Gates before merges" in page.read_text(encoding="utf-8")
    index = (site / "newsletters" / "index.html").read_text(encoding="utf-8")
    assert f"/newsletters/{row['slug']}.html" in index


def test_a_published_issue_is_not_sent_again(site):
    issue_id = nl.save_draft("Once only", "Body.")
    nl.send(issue_id)

    assert nl.send(issue_id)["already_sent"] is True
