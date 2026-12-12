"""Write site/public/sitemap.xml from the pages that exist.

The sitemap was written by hand for the first landing page and never kept up: it
listed two URLs while the site grew to dozens. Now it is generated, and
check_site.py fails (SITE-060) when it falls behind.

Every HTML page is listed except print sheets, the 404 page and anything marked
noindex. No lastmod: it would change on every render and say nothing true.

    python tools/render_sitemap.py      # from site/
"""
from __future__ import annotations

import pathlib

PUBLIC = pathlib.Path(__file__).resolve().parent.parent / "public"
SITE = "https://keelspec.com"
SKIP = {"carousel.html", "og.html", "404.html"}


def urls(public: pathlib.Path = PUBLIC) -> list[str]:
    out = []
    for page in sorted(public.rglob("*.html")):
        if page.name in SKIP or 'name="robots" content="noindex' in page.read_text(
                encoding="utf-8", errors="replace"):
            continue
        rel = page.relative_to(public).as_posix()
        if rel == "index.html":
            rel = ""
        elif rel.endswith("/index.html"):
            rel = rel[: -len("index.html")]
        out.append(f"{SITE}/{rel}")
    return sorted(out, key=lambda u: (u != f"{SITE}/", u))


def render(public: pathlib.Path = PUBLIC) -> str:
    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for url in urls(public):
        lines.append(f"  <url><loc>{url}</loc></url>")
    lines.append("</urlset>")
    return "\n".join(lines) + "\n"


def main() -> int:
    text = render()
    (PUBLIC / "sitemap.xml").write_text(text, encoding="utf-8", newline="\n")
    print(f"wrote sitemap.xml ({text.count('<loc>')} URLs)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
