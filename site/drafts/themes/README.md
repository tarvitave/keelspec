# Theme review (backlog)

**Question.** Is the current neo-brutalist theme right for a governance product
sold on rigor, and what would an alternative look like?

**Status.** Options drafted 2026-12-26, waiting on a decision. Nothing here is
deployed: `site/drafts/` is not synced to the server.

Open `index.html` in a browser (or serve this folder with
`python -m http.server 8765`) to compare the three home page mockups side by
side with the pros, cons and cost of each:

- `a-refined.html`: the current brand with the comic weight taken out (lowest risk).
- `b-engineering.html`: cool neutrals and a product diagram (best for enterprise and regulated buyers).
- `c-console.html`: dark, with the run ledger as the hero (best for developers and platform teams).

Each uses the live home page's real headline and copy, so only the theme differs.

**Next step once a direction is chosen:** apply it to `styles.css` and the
generator templates (`render_blog.py`, `render_pages.py`, `learn_page.py`), redo
the social image and the carousel, and check every page type, including the
newsletter archive and `/admin`.
