# CI/CD, security and quality standard

## 1. Scope

This standard sets the rules for the CI, the releases, the dependencies and the security of a Python
package maintained by one person and published on PyPI.

- It holds rules only. Where a value depends on the product, the rule names the file that sets it.
- The specs and ADRs of the repo explain how each rule is applied, and why.
- A repo may add its own rules and checks. Any deviation from this standard is justified in an ADR or a
  spec of the repo.
- Revisit it when a second maintainer joins: several rules assume that there is only one.

## 2. Governance

- `main` is protected by a repository ruleset, never by classic branch protection. The rulesets are
  exported in `docs/rulesets/`, and the export is refreshed when a ruleset changes.
- Every change to `main` goes through a pull request. No approval is required and there is no
  `CODEOWNERS` file, since a single maintainer can't approve their own work. A change that GitHub can't
  attribute needs an extra approval.
- Every review thread is resolved before merging.
- History is linear. Rebase is the only merge method, in the ruleset and in the repo settings.
- `main` can't be deleted or force-pushed. Neither can the release tags, `v*`.
- The admin role can bypass the rulesets, so that the maintainer can't be locked out. It is for
  emergencies, not for ordinary changes.
- Auto-merge and the "Update branch" button are on, and a merged branch is deleted.

## 3. Continuous integration

- Every workflow sets `permissions: {}`. Each job raises only the permissions it needs.
- Every job has a timeout.
- `ci.yml` runs on every pull request and on every push to `main`. It has these jobs:
  - `lint`: Ruff, linter and formatter. The rule set is in `pyproject.toml`.
  - `typecheck`: mypy in strict mode, on the package. There is no list of accepted errors.
  - `test`: the whole test suite, on every supported Python version with the locked dependencies
    (`highest`), and on the oldest one with every direct dependency at its declared floor (`lowest`).
  - `build`: the package is built, then installed without its extras in a clean environment, where a
    smoke test runs. The smoke test depends on the product and is in `ci.yml`.
  - `CI status`: an aggregate that fails unless all the others succeeded.
- The required checks on `main` are `CI status`, `dependency-review`, `dco` and `commitlint`. The jobs
  behind `CI status` are not required one by one.
- A branch doesn't have to be up to date with `main` to be merged.
- A check becomes required only once it has run on a pull request, otherwise it blocks every merge. If a
  required check is renamed, the ruleset changes at the same time.

## 4. Coverage

- `pytest --cov-fail-under` in `ci.yml` is the only coverage gate. The floor is at least 90 %.
- Codecov is informational and never blocks a merge. One `test` job uploads the report, even when the
  floor is not reached. A failed upload doesn't fail the job.

## 5. Commits and pull requests

- Every commit is a Conventional Commit, checked by `commitlint`. The allowed types and the header length
  are in `commitlint.config.mjs`.
- Every commit is signed off (DCO), checked by `dco`. Commits made in the GitHub web interface are signed
  off too.
- The title of a pull request is not checked: with rebase merging, it never reaches the history.
- The commit type says whether users get a release (section 8). A change to what the package requires is
  a `feat` or a `fix`, never a `deps`, `build` or `chore`. That covers its runtime dependencies and its
  extras in `pyproject.toml`, but not its development tools or the lock file.
- The pull request template includes the checks that CI can't make for this product.

## 6. Dependencies

- Dependencies are locked in `uv.lock`, and CI installs from the lock, except in the `lowest` leg.
- Dependabot updates Python dependencies, transitive ones included, and GitHub Actions every week. A new
  version of a Python package waits a few days first. The settings are in `.github/dependabot.yml`.
- Updates are grouped: one group for development tools, one for production patches, one for production
  minors, one for Actions. A production major comes alone.
- Dependabot alerts and security updates are on.
- These updates merge by themselves once the required checks pass:
  - a patch of any dependency;
  - a minor of a development tool or of a transitive dependency.
- In a group, each dependency is judged, and a single one that is not eligible holds back the pull
  request. An unknown update type or an empty list is not eligible. The update type may be missing on a
  security update of a transitive dependency: it is then read from the title, if the pull request
  updates one dependency only.
- An update that changes what the package requires never merges by itself. The maintainer rewrites its
  commit as `feat` or `fix`.
- A pull request that is no longer eligible, or whose check failed, loses the auto-merge enabled earlier.
- Auto-merge uses a fine-grained token of the maintainer, limited to the repo and stored as the
  Dependabot secret `AUTO_MERGE_TOKEN`. A merge made with `GITHUB_TOKEN` would trigger no workflow on
  `main`.
- `pip-audit` checks the locked dependencies every week. A vulnerability opens an issue. The job fails only if the scan
  itself can't run. It also covers a transitive dependency that Dependabot can't update because its
  parent holds it back.

## 7. Security

- CodeQL runs in GitHub's default setup, on Python and GitHub Actions at least, on pull requests and
  every week. It is advisory.
- `dependency-review` blocks a pull request that adds a dependency with a vulnerability of severity
  `high` or above, or under a GPL or AGPL license. It can miss a license that GitHub reports as an `AND`
  expression.
- Secret scanning and push protection are on.
- Private vulnerability reporting is on. `SECURITY.md` points to it and promises no response time. It
  covers `main` and the latest release.
- The default permission of `GITHUB_TOKEN` is read-only.

## 8. Releases

- `release-please` prepares each release in a pull request, and merging it creates the tag. No version
  or tag is written by hand.
- A release exists for the users of the package. Only `feat`, `fix`, `perf`, `revert` and breaking
  changes trigger one and appear in the changelog. The other types are hidden in
  `release-please-config.json`. A `Release-As` footer forces an exceptional release.
- The version is read from the Git tag at build time and written nowhere else. Jobs that build or install
  the package fetch the tags.
- One workflow, `release.yml`, creates the release, builds, publishes and tests it. It can be run again
  for an existing tag if a release failed halfway.
- The build fails if the artifacts don't match the tag.
- Publishing uses PyPI Trusted Publishing: no PyPI token is stored. The `pypi` environment only accepts
  `main` and waits for the maintainer's approval, the last step before something that can't be undone.
- The actions of the publishing job are pinned by commit SHA, since that job can publish the package.
- After publishing, a smoke test installs the new version from PyPI. It is advisory, since the version is
  already out: read its result after each release.

## 9. Out of scope

- OpenSSF Scorecard.
- Pinning every action by SHA. Only the publishing job does it.
- SLSA provenance, beyond the attestations that PyPI publishing adds by itself.
