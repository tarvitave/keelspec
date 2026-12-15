# Releasing KeelSpec

**Releases publish from CI again.** `.github/workflows/publish.yml` uploads to PyPI
through **Trusted Publishing (OIDC)** when a GitHub Release is published, with no
stored token. From 1.0.0 to 1.1.1 it failed with `invalid-publisher`, because GitHub
gave this repository OIDC tokens in its "immutable subject" format
(`repo:tarvitave@40346336/keelspec@1343050395:...`), which PyPI didn't match. Those
releases were built with `scripts/release_local.py` and uploaded by hand. On
2026-12-14, 1.2.0 published from CI with no change on our side, so GitHub or PyPI
changed.

One success is not a guarantee. If *Publish to PyPI* fails with
`invalid-publisher` again, the by-hand path in *Cutting a release* (steps 3 to 5)
still works, and `publish.yml` needs no change either way.

## One-time PyPI setup

Do this once, before the first release. It's the only manual step.

1. Log in at <https://pypi.org>.
2. Reserve the project name by creating a **pending publisher** (no upload needed
   first): go to <https://pypi.org/manage/account/publishing/> → *Add a pending
   publisher* and fill in:
   - **PyPI project name:** `keelspec`
   - **Owner:** `tarvitave`
   - **Repository name:** `keelspec`
   - **Workflow name:** `publish.yml`
   - **Environment name:** `pypi`
3. (Recommended) In the GitHub repo, create an **Environment** named `pypi`
   (Settings → Environments) so the publish job's `environment: pypi` resolves and
   you can add release protection rules later.

That's it — no `PYPI_API_TOKEN`, no `twine` credentials.

**Who owns what.** The PyPI project `keelspec` belongs to the `tarvitave` PyPI
account, and `tarvitave` is the copyright holder (`NOTICE`). The publisher's
**Owner** field is something else: it names the GitHub account the repository lives
under, and PyPI checks it against GitHub's signed token on every upload. The
repository lives at `tarvitave/keelspec` (it moved back from the `Tech-Res-Group`
org on 2026-12-02), so the field must say `tarvitave`. Redirects from old URLs don't
count. (The
1.0.0 failure was not this. The publisher was right; the token format was not, as
described above.)

The project already exists, so later changes go under the project's settings
(<https://pypi.org/manage/project/keelspec/settings/publishing/>), not under
pending publishers.

## Cutting a release

1. Bump the version everywhere it appears: `pyproject.toml`, `keelspec/__init__.py`,
   `action.yml`, `copier.yml`, the README and `site/public/index.{html,md}`
   (`grep -rn "X.Y.Z"` for the old version finds them). Move `[Unreleased]` in
   `CHANGELOG.md` to a dated `[X.Y.Z]` section while the reasons are still to hand.
2. Commit on a branch, tag that commit, and bring it onto `main` through a pull
   request. `main` refuses direct pushes, and its rules require a pull request whose
   tests pass on 3.10 to 3.13. **Merge it with a merge commit, not a squash or
   rebase**, which would give the tagged commit a new id that is not on `main`.
   ```bash
   git switch -c release/vX.Y.Z
   git commit -am "release: vX.Y.Z"
   git tag -a vX.Y.Z -m "KeelSpec X.Y.Z"
   git push -u origin release/vX.Y.Z vX.Y.Z
   gh pr create --base main --title "release: vX.Y.Z" --body "..."
   # once the checks pass:
   gh pr merge --merge --delete-branch
   git merge-base --is-ancestor vX.Y.Z origin/main && echo "tag is on main"
   ```
   Then publish a GitHub Release from the tag. You can do this before the pull
   request merges; the tag is what ships:
   ```bash
   gh release create vX.Y.Z --verify-tag --notes-file <the changelog section>
   ```
   The release fires `publish.yml`, which builds, checks the version, scans for
   secrets and uploads. If it **succeeds**, skip steps 3 and 4 and go to step 5. If
   it fails at *Publish to PyPI* with `invalid-publisher`, the OIDC issue above is
   back: continue with step 3.
3. Build and check the release locally (needs
   `pip install --user build hatchling twine`):
   ```bash
   python scripts/release_local.py build vX.Y.Z
   ```
   This exports the tag with `git archive`, so only committed, tagged content ships.
   It builds without network access and checks that the versions agree. It then runs
   the tag's own secret scan and `twine check`, prints the SHA-256 of both files, and
   prints the exact upload command. The build is reproducible: rebuilding 1.0.1 gave
   the same bytes PyPI holds.
4. In your own terminal, not through an assistant session:
   - create a token at <https://pypi.org/manage/account/token/>, scoped to the
     `keelspec` project
   - run the printed `python -m twine upload --username __token__ "<dist>/*"` and
     paste the token at the password prompt
   - delete the token
5. Verify that PyPI holds exactly what was built and checked. When CI uploaded, build
   locally first (step 3) so there is something to compare against:
   ```bash
   python scripts/release_local.py verify X.Y.Z --dist "<dist>" --install
   ```
   This compares PyPI's file hashes with the local build, then installs from PyPI
   into a fresh virtualenv outside the repository. The propagation note below
   applies: PyPI's JSON API can lag an upload by a minute, and pip's index can lag
   by several.

   **When CI uploaded, expect the wheel's hash to differ** while the sdist matches.
   CI builds on Linux from a checkout; the local build runs on your machine from
   `git archive`, so the zip's file metadata differs even though every file in it is
   identical (checked for 1.2.0: same files, same bytes, same hatchling). Compare the
   contents rather than accepting the mismatch on faith: download the PyPI wheel with
   `pip download --no-deps --only-binary :all: keelspec==X.Y.Z` and compare each
   member with the local one. Then run the `--install` check by hand, in a fresh
   virtualenv outside the repository.

### Verifying, and why it looks broken for a few minutes

**PyPI's JSON API updates before the index `pip` reads.** Immediately after a
successful publish, `https://pypi.org/pypi/keelspec/json` will list the new version
while `pip install` still reports *"from versions: <old>"*. That is CDN propagation,
not a failed release. It took about five minutes for 0.2.0.

Wait for the index rather than guessing:

```bash
until pip index versions keelspec 2>/dev/null | grep -q 'X\.Y\.Z'; do sleep 10; done
pip install "keelspec==X.Y.Z"
```

Two things that make a verification look like a failure when it is not:

- **Run it outside the repository.** Python puts the working directory on `sys.path`,
  so `import keelspec` from the repo root imports the local source tree, not what you
  just installed — and it will fail on a missing dependency the venv does not have.
- **Use a clean virtualenv**, so you are testing the published artifact rather than
  your editable install.

A genuinely failed CI publish shows up as a red run in
`gh run list --workflow=publish.yml`, not as a slow index. (From 1.0.0 to 1.1.1
every run was red because of the OIDC issue, and `release_local.py verify` was the
check that counted.)

**Fallback if the release event doesn't fire the workflow** (GitHub occasionally
doesn't trigger on `release`, e.g. after a delete/recreate): run it manually from
`main`, which must already carry the target version in `pyproject.toml`:

```bash
gh workflow run publish.yml -f version=X.Y.Z
gh run watch "$(gh run list --workflow=publish.yml --limit 1 --json databaseId --jq '.[0].databaseId')"
```

## Versioning

KeelSpec follows semver. Diagnostic **codes are API** — never renumber an existing
`PAC-NNN` (retire and add). Changing the JSON bundle shape, a config key, or the
plugin `Registry` surface is a breaking change → bump the major.
