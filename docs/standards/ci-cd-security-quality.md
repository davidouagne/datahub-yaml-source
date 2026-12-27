<!--
SOURCE OF TRUTH: this copy, in datahub-yaml-source, is authoritative.
The sibling repo datahub-healthdcat-ap-exporter carries an identical copy
that points back here (tracked in that repo's issue #65) -- kept in sync
by hand, not by automation (issue #48's Out of Scope).
-->

# CI/CD, Security, and Quality Standard

What "good" looks like for a repository maintained by this single maintainer, David Ouagne. Written
to describe the state that **actually exists** in this repo as of the date below -- every claim here
was checked against live repo settings (branch protection, security settings, GitHub Environments,
workflow files) rather than copied from a design spec, so it can't have drifted from what a design
document *intended*. For the detailed *why* behind any individual decision, follow the `docs/specs/
spec-process-cicd-*.md` and `docs/adr/*.md` links inline -- this document is the map, not the
territory.

**Verified against live state on**: 2026-09-15, against `davidouagne/datahub-yaml-source` at commit
`2e7d10a` (main); §1/§2.1/§2.3/§2.4/§2.6/§2.7/§3.4 amended the same day, three times, after
re-verification triggered by direct repo-to-repo comparisons (`dependency-review` promoted to required;
`ruff`/`mypy` merged into `CI status` as `lint`/`typecheck`; `dco` added; dependabot grouping,
merge/PR/Actions settings, and GitHub Pages aligned or cleaned up — see those sections). **Re-verified
2026-09-20**: `main`'s classic branch protection was replaced by a repository ruleset (with `dco`,
`commitlint` and `pr-title` promoted to required), and §1, §2.3, §2.4, §2.7 and §4 were rewritten to match.
**Amended 2026-10-05**, aligned with the sibling repo: `main` accepts rebase merge only and `pr-title` is no
longer a check (ADR-0005), and Dependabot security updates are enabled; §1, §2.3, §2.4, §2.7, §3.1 and §4
rewritten to match.
**Originating epic**: issue #48 (tickets #49-#58); this document is the final ticket, #59, deliberately
written last so it describes the finished state rather than a moving target.

## 1. Governance

- **Protection is a repository ruleset, not classic branch protection.** `main` is covered by the
  active ruleset `main` (target `~DEFAULT_BRANCH`); `gh api repos/.../branches/main/protection` now
  returns 404 because no classic protection exists. Tags `v*` are covered by a second ruleset, `tags-v`
  (deletion and force-push blocked -- a published release tag cannot be moved or removed).
- **A PR is required, but no approval is.** The ruleset's `pull_request` rule forbids direct pushes to
  `main` (for non-bypass actors) and requires every review thread to be resolved, with
  `required_approving_review_count = 0`. No `CODEOWNERS` file exists in the repo. Zero approvals is a
  deliberate decision, not an oversight: with a single maintainer, an approval requirement would be
  self-blocking. Revisit if a second maintainer joins.
- **History is protected and linear.** The ruleset blocks deletion and non-fast-forward updates
  (force-push) of `main`, allows rebase merge only and requires linear history (ADR-0005).
- **The Admin role can bypass the ruleset (`bypass_mode: always`).** This replaces the classic
  `enforce_admins: false` and serves the same purpose: the maintainer keeps a direct-push escape hatch
  on `main` so they cannot lock themselves out. Ordinary PRs are still gated by the required checks
  (§2.3); the bypass only matters when the maintainer chooses to skip the PR flow. Both rulesets carry
  the same bypass actor.
- **DCO sign-off is checked and required.** A `dco` job (`commit-policy.yml`) verifies every non-merge
  PR commit carries a `Signed-off-by` trailer, matching the sibling repo's own `dco` job (`ADR-0002`-driven
  there). It was added (issue #48 had scoped DCO out; reversed after a direct comparison with the sibling,
  see `docs/specs/spec-process-cicd-commit-policy.md` v1.1) as advisory, then promoted to a required status
  check (`docs/specs/spec-process-cicd-commit-policy.md` v1.2). Dependabot's own commits *do* carry
  `Signed-off-by: dependabot[bot] <support@github.com>` (verified on this repo's merged Dependabot
  commits), so the required check does not block Dependabot auto-merge. Conventional Commit enforcement
  (`commitlint`, §2.4) is likewise required.
- **`allow_auto_merge`** is `true` at the repo-settings level (required for Dependabot auto-merge,
  below, to function at all -- see `docs/specs/spec-process-cicd-dependabot-auto-merge.md`).

## 2. CI/CD

### 2.1 Continuous Integration + Quality (`ci.yml`)

Triggers on push/PR to `main` and `workflow_dispatch`. One workflow file, four jobs feeding a single
aggregate gate named exactly `CI status` (the required-status-check context string in `main`'s ruleset):

- **`lint`**: `ruff check` + `ruff format --check`. Lint rule set: `E, F, W, I, UP, B, C4, SIM, RUF, ANN,
  PL` (`pyproject.toml` `[tool.ruff.lint] select`) -- `ANN`/`PL` scoped to `src/` only via
  `per-file-ignores` (tests/scripts are exempt from annotation-completeness and pylint-style rules;
  adopted issue #55).
- **`typecheck`**: `mypy`, `strict = true`, scoped to `src/` only (`pyproject.toml` `[tool.mypy] files =
  ["src"]`). The baseline was driven to **zero** when strict mode was adopted (issue #55) -- there is no
  grandfathered ignore list; every new type error fails the build.
- **`test`**: full unit + integration test suite on four legs -- `highest` (the lock) on Python 3.11, 3.12 and 3.13, and `lowest` (direct dependencies at their declared floors, `--resolution lowest-direct`) on 3.11; every leg enforces a coverage floor
  (`--cov-fail-under=90`).
- **`build`**: verifies a base-only (no optional-extras) install still registers the `yaml` DataHub
  ingestion source plugin.

**`lint`/`typecheck` used to be `ruff`/`mypy` in a separate `quality.yml` workflow, each individually
required on `main`.** Merged into this file and renamed to match the sibling repo's own job names, and
folded into the `CI status` aggregate instead of being separately required -- the maintainer asked for
this after comparing the two repos' required-check lists directly and finding they diverged for no
principled reason. Functionally identical: nothing that used to block merge stops blocking, since
`ci-status` still fails if either fails. `docs/specs/spec-process-cicd-quality.md` is now a retired redirect
stub; its full tooling rationale lives in `docs/specs/spec-process-cicd-ci.md`'s "Lint & Type-Check
Configuration" section.

Full contract: `docs/specs/spec-process-cicd-ci.md`.

### 2.2 Coverage reporting (Codecov)

Codecov uploads from one `test` leg (`highest`, 3.13), but is **informational only** -- `codecov.yml` sets both
`project` and `patch` statuses to `informational: true`. It never posts a blocking check; the actual
coverage gate is `ci.yml`'s own `--cov-fail-under=90`. Full contract: `docs/specs/spec-process-cicd-codecov.md`.

### 2.3 Branch protection on `main` (live-verified, ruleset)

```
ruleset "main"  (active, target ~DEFAULT_BRANCH)
  deletion                      = blocked
  non_fast_forward              = blocked            (no force-push)
  pull_request                  = required_approving_review_count 0,
                                  required_review_thread_resolution true,
                                  allowed_merge_methods [rebase]
  required_linear_history       = on
  required_status_checks        = ["dco", "commitlint",
                                   "dependency-review", "CI status"]
  strict_required_status_checks = false
  bypass_actors                 = RepositoryRole 5 (Admin), always

ruleset "tags-v"  (active, target refs/tags/v*)
  deletion, non_fast_forward    = blocked
  bypass_actors                 = RepositoryRole 5 (Admin), always
```

Four required checks. `CI status` is the aggregate of `lint`/`typecheck`/`test`/`build` (§2.1);
`dependency-review` is §3.4; `dco` and `commitlint` are the commit-policy jobs (§1, §2.4).
CodeQL (§3.3) is **not** in this list -- advisory at this standard's current version, by deliberate choice
recorded in its own spec, not an oversight. The list has changed three times since this document first
published: `dependency-review` was promoted from advisory (its original "matches the sibling's advisory
posture" justification went stale once the sibling's own `main` was separately protected, its companion
ticket `#65`); then `ruff`/`mypy` were folded into `CI status` (renamed `lint`/`typecheck`, `docs/specs/
spec-process-cicd-ci.md` v1.12) and dropped from the list individually -- both triggered by the maintainer
comparing the two repos' live settings directly, a concrete instance of the discipline §3.3 and the
closing section of this document both call for; finally (2026-09-20) the classic branch protection was
replaced by the ruleset above and `dco`/`commitlint`/`pr-title` were promoted to required; then
(2026-10-05) `pr-title` was dropped with the switch to rebase-only merging (ADR-0005, §2.4).

`strict_required_status_checks_policy: false` means a PR does not need to be rebased onto the latest `main`
before merging -- accepted friction trade-off for a solo maintainer (see `docs/specs/spec-process-cicd-ci.md`'s
Branch Protection section for the rationale and residual-risk discussion). `allowed_merge_methods` in the
ruleset and the repo-level settings (§2.7) both allow rebase merge only.

Renaming any required check (`CI status`, `dependency-review`, `dco`, `commitlint`) is a
breaking change: update the ruleset's required-check list (Settings -> Rules -> Rulesets -> `main`, or
`gh api repos/.../rulesets/<id>`) and this section together. Verify with
`gh api repos/.../rules/branches/main`.

### 2.4 Commit discipline (`commit-policy.yml`)

`commitlint` (via `@commitlint/config-conventional`) checks every commit message on a PR is a valid
Conventional Commit; `dco` (§1) checks every commit carries a `Signed-off-by` trailer. Both are **required
status checks** on `main` (§2.3). `commitlint` exists specifically because release-please (§2.5) parses
commit messages to compute version bumps and changelog entries -- a malformed commit message is no longer
just a style nit, it would silently mis-compute a release.

**Rebase merge only (ADR-0005).** Every branch commit lands on `main` as-is; a branch is kept free of merge
commits and updated by rebase. The PR title never reaches history, so it is not checked: the former
`pr-title` job was removed on 2026-10-05. Under merge commits, GitHub always put the PR title in the merge
commit's message and release-please parsed it on top of the branch commits, so every changelog entry from
`v0.2.0` to `v0.2.4` appears twice. Full contract: `docs/specs/spec-process-cicd-commit-policy.md`.

### 2.5 Release automation (`release.yml` + `release-please`)

Releases (version bump, changelog, PyPI publish) happen through a `release-please`-maintained release
PR, never a manually pushed tag (ADR-0001, issue #58). Mono-workflow, triggered by `push: branches:
[main]` (not a tag push -- a tag release-please's own token creates cannot trigger a separate
tag-triggered workflow) plus a `workflow_dispatch(publish_tag)` recovery path for a release whose
automated run failed after the tag was already created.

- `release-type: "simple"` (not `"python"`): this repo's `pyproject.toml` has no static `version` field
  for a `python`-type strategy to bump -- `hatch-vcs` derives the version from the git tag at build
  time, so release-please never touches `pyproject.toml`/`uv.lock` at all.
- Publish to PyPI via OIDC Trusted Publishing -- no stored API token. The `pypi` GitHub Environment
  gates the publish step behind a required-reviewer approval (the maintainer approves their own
  release) and restricts deployments to the `main` branch (live-verified:
  `deployment_branch_policies` lists exactly one policy, `{name: "main", type: "branch"}`).
- A `smoke` job (advisory, `continue-on-error: true`) installs the just-published version from PyPI
  and confirms the `yaml` plugin registers, automating what was previously only a manual check.

Full contract: `docs/specs/spec-process-cicd-release.md`.

### 2.6 Dependency updates (`dependabot.yml` + `dependabot-auto-merge.yml`)

Dependabot watches two ecosystems, weekly (Monday). Grouping (adopted from the sibling repo 2026-09-15):
on `uv`, every dev-only bump (any level, including major) groups into one PR (`dev-dependencies`);
production bumps (indirect ones included) only group at minor/patch, in two separate PRs — `prod-patch`
and `prod-minor` (a divergence from the sibling, spec v1.8, so a direct production minor bump doesn't
block patch auto-merge) — so a production major still arrives as its own PR; a 3-day `cooldown` applies. On `github-actions`, every bump of any
level groups into one PR (`actions`) — no "majors stand alone" carve-out there, unlike `uv`. Patch-level
bumps (any dependency) and minor-level bumps to dev-only and transitive (`indirect`) dependencies
**auto-merge** once required checks pass (ADR-0003, issue #51; transitives since 2026-10-26, PR #112,
aligned with the sibling); majors and minor bumps to direct production dependencies always wait for the
maintainer — evaluated per-member of a grouped PR, so one ineligible bump blocks the whole group's
auto-merge even if it's bundled alongside eligible ones. A PR that changes the runtime dependencies or an extra
in `pyproject.toml` never auto-merges (issue #317). Pitfall: for an `indirect` security update,
`dependabot/fetch-metadata` returns an empty `updateType`, so a single-dependency PR's bump type is derived
from its title's "from X to Y". Commit prefixes: `deps` for production `uv` bumps,
`build` for dev, `ci` for Actions; none of them triggers a release (ADR-0011). Auto-merge is enabled with a fine-grained PAT stored
as the Dependabot secret `AUTO_MERGE_TOKEN` (ADR-0006), not `GITHUB_TOKEN`: a merge attributed to
`GITHUB_TOKEN` triggers no workflow, so release-please never refreshed the release PR and `ci.yml` never ran
on auto-merged commits. The PAT is limited to this repo (Contents, Pull requests, Workflows read/write) and
must be rotated before it expires; without it the workflow falls back to `GITHUB_TOKEN` with a warning.
Full contract: `docs/specs/spec-process-cicd-dependabot.md` + `docs/specs/spec-process-cicd-dependabot-auto-merge.md`.

### 2.7 Repository settings (live-verified, aligned with the sibling 2026-09-15)

| Setting | Value | Note |
|---|---|---|
| `delete_branch_on_merge` | `true` | Auto-deletes a PR's head branch on merge. |
| `allow_update_branch` | `true` | Offers an "Update branch" button on a PR behind `main`. |
| `allow_rebase_merge` | `true` | The one allowed strategy since 2026-10-05 (ADR-0005), matching the sibling repo and `main`'s ruleset (§2.3). |
| `allow_merge_commit` / `allow_squash_merge` | `false` / `false` | Merge commits were the only strategy until 2026-10-05; they put the PR title into history and duplicated every changelog entry (§2.4). Squash would make the changelog depend on the PR title alone. |
| Actions: `can_approve_pull_request_reviews` | `true` | Lets a workflow's own `GITHUB_TOKEN` approve a PR review if a workflow is ever written to do so; not currently used by any workflow in this repo. |
| GitHub Pages | **disabled** | Was enabled (`build_type: workflow`) but orphaned — no workflow ever deployed it, zero builds, zero deployments recorded. Disabled rather than left as dead config once noticed during this comparison. |

## 3. Security

### 3.1 Repo-level GitHub security settings (live-verified)

| Setting | Status |
|---|---|
| Secret scanning | `enabled` |
| Secret scanning push protection | `enabled` |
| Secret scanning non-provider patterns | `disabled` |
| Secret scanning validity checks | `disabled` |
| Dependabot alerts (`vulnerability-alerts`) | `enabled` (HTTP 204 on the check endpoint) |
| Dependabot automated security-fix PRs (`automated-security-fixes`) | `enabled` (since 2026-10-05) |

Dependabot **alerts** (visibility into known vulnerabilities in the Security tab) and Dependabot
**security updates** (automatic on-demand PRs fixing them) are two independent GitHub settings --
issue #53 enabled the former. The latter was first left off on the grounds that scheduled version updates
(§2.6) and the weekly `pip-audit` scan (§3.2) already covered vulnerabilities. That only held for direct
dependencies: version updates ignore transitives, and `pip-audit` detects without fixing. Issue #90
(urllib3 2.7.0, a transitive dependency, vulnerable with 2.8.0 available and no Dependabot PR) showed the
gap, so security updates were enabled, matching the sibling repo (its ADR-0003, issue #98). They reuse
`.github/dependabot.yml`'s labels, commit-message prefix and assignee, ignore its `cooldown`, and do not
count towards `open-pull-requests-limit`. Their PRs go through the same auto-merge eligibility (§2.6): a
patch or minor bump to an indirect dependency (like urllib3 2.7 → 2.8) auto-merges (since 2026-10-26).
Known limit: a transitive dependency held back by a parent's version
constraint is not fixed; `pip-audit` remains the safety net for that case.

### 3.2 Scheduled SCA scan (`audit.yml`, `pip-audit`)

Weekly (Monday) + `workflow_dispatch`, runs `pip-audit` against the committed, locked `uv.lock`. The job
only turns red if `pip-audit` itself fails to execute -- a real finding opens (or dedupes into) a
`dependencies`-labeled GitHub issue instead of failing CI. Full contract: `docs/specs/spec-process-cicd-audit.md`.

### 3.3 Static analysis (CodeQL, default setup)

Enabled via GitHub's **default setup** (no workflow file in the repo -- configuration lives in GitHub's
own code-scanning settings, not a committed YAML file). Live-verified state:

```
state: configured
languages: actions, javascript, javascript-typescript, python, typescript
query_suite: default
threat_model: remote
schedule: weekly
```

**Note on languages**: this repo contains no JavaScript or TypeScript source (`git ls-files` matching
`*.js`/`*.ts`/`*.jsx`/`*.tsx` returns nothing) -- the `javascript`/`javascript-typescript`/`typescript`
entries reflect GitHub's own default-setup language auto-detection/analyzer bundling for repos with
GitHub Actions workflows, not actual JS/TS code in this repo. Recorded here because the spec this
standard was originally drafted against (`docs/specs/spec-process-cicd-codeql.md` v1.0) documented only
`python, actions` -- this is exactly the kind of drift issue #59 exists to catch and correct rather than
silently re-assert. `docs/specs/spec-process-cicd-codeql.md` should be refreshed to match on its own next
touch; not done as part of this document, which only records what's true, not re-derives every
consuming spec.

**Accepted baseline -- two open alerts, deliberately left untouched:**

| Rule | Severity | Location |
|---|---|---|
| `py/incomplete-url-substring-sanitization` | `high` | `src/datahub_yaml_source/yaml_source_config.py:32` (×2) |

Both are `_https_clone_url`'s `repo.startswith("github.com/")` / `.startswith("gitlab.com/")` guards on
an already-normalised (`strip()`/`rstrip("/")`) string -- `startswith` is an anchored prefix check, not
the unanchored substring pattern this rule targets, so these read as false positives. Documented and
left open rather than dismissed or fixed, per the original scoping decision (`docs/specs/
spec-process-cicd-codeql.md` v1.0's Known Baseline, reaffirmed unchanged by issue #48's own Out of
Scope). CodeQL is advisory only (§2.3) -- these alerts do not block anything.

### 3.4 PR-time dependency review (`dependency-review.yml`)

Runs on every PR to `main`: `actions/dependency-review-action@v5`, `fail-on-severity: high`, and a
`deny-licenses` list covering `GPL-2.0`/`GPL-3.0`/`AGPL-3.0` (both `-only` and `-or-later` SPDX forms) --
appropriate for this repo's own Apache-2.0 license. **A required `main` status check** (promoted from
advisory shortly after this standard first published -- see §2.3 for why: the original "advisory,
matching the sibling" framing went stale once the sibling's own branch protection changed independently,
caught by direct repo-to-repo comparison rather than by re-reading this document).

**Known, verified limitation**: `deny-licenses` reliably denies a dependency whose GitHub-reported
license is a single SPDX identifier or an `OR`-expression containing one. It does **not** reliably deny
one whose license GitHub resolves to an `AND`-combined expression -- confirmed empirically against three
different real GPL-licensed PyPI packages during verification, all of which came back as `AND`-expressions
and were not denied, and confirmed by running the action's own matching logic offline. Upstream tool
behavior (the option itself is marked deprecated upstream), not a misconfiguration here. Full detail,
including the exact reproduction: `docs/specs/spec-process-cicd-dependency-review.md`'s "Edge Cases & Known
Limitations" section.

### 3.5 Vulnerability disclosure (`SECURITY.md`)

Private GitHub "Report a vulnerability" flow only -- no public issue for a suspected vulnerability. No
contractual response SLA (single maintainer). No stable version line yet; only `main` and the latest
published tag are supported.

## 4. Pull request process

- `.github/PULL_REQUEST_TEMPLATE.md` -- a checklist covering Conventional Commit compliance, the test
  suite, the `models.py` → docs/schema regeneration trap (`AGENTS.md`'s "one rule that bites silently"),
  golden-file refresh when output intentionally changes, and lint/format/type cleanliness.
- A PR is required for `main` and its review threads must be resolved, but no approval is needed, and there
  is no `CODEOWNERS` (§1).
- Every PR is gated by four required checks: `CI status` (which since v1.12 includes `lint`/`typecheck`),
  `dependency-review`, `dco` and `commitlint` (§2.3, §2.4). Only CodeQL is advisory (§3.3).
- PRs merge by rebase only; the branch history is what lands on `main` (§2.4).

## 5. Package publishing

- **PyPI Trusted Publishing (OIDC)** -- no PyPI API token stored as a secret anywhere in this repo. Trusted
  Publisher registered against this exact repo, workflow filename (`release.yml`), and environment name
  (`pypi`); unchanged by the release-please migration (§2.5) even though the workflow's *trigger* changed.
- **Human gate**: the `pypi` Environment's required-reviewer rule (the maintainer approves their own
  publish) sits immediately before the one irreversible step.
- **Build reproducibility**: `hatch-vcs` derives the published version purely from the git tag at build
  time (no static version string anywhere to drift out of sync).

## Related documents

- `docs/specs/spec-process-cicd-ci.md`, `docs/specs/spec-process-cicd-quality.md`, `docs/specs/spec-process-cicd-codecov.md`
- `docs/specs/spec-process-cicd-commit-policy.md`, `docs/specs/spec-process-cicd-release.md`
- `docs/specs/spec-process-cicd-dependabot.md`, `docs/specs/spec-process-cicd-dependabot-auto-merge.md`
- `docs/specs/spec-process-cicd-audit.md`, `docs/specs/spec-process-cicd-dependency-review.md`, `docs/specs/spec-process-cicd-codeql.md`
- `docs/adr/0001-release-please-for-release-automation.md`, `docs/adr/0002-migrate-to-uv.md`,
  `docs/adr/0003-dependabot-auto-merge-policy.md`, `docs/adr/0004-forced-release-with-visible-infra-changelog.md`,
  `docs/adr/0005-rebase-merge-only.md`, `docs/adr/0006-pat-for-dependabot-auto-merge.md`,
  `docs/adr/0011-release-only-when-the-package-changes.md`
- `SECURITY.md`, `.github/PULL_REQUEST_TEMPLATE.md`, `CONTRIBUTING.md`, `AGENTS.md`

## Keeping this document accurate

This is a snapshot, not a live view -- re-verify against actual repo/GitHub settings (not against the
`docs/specs/*.md` files, which describe *intent* and can themselves drift) before trusting a specific claim
here for anything security-sensitive, the same discipline this document's own issue (#59) was written
under. §3.3's language-list note is a concrete example of a detail this approach caught that a
spec-only reading would have missed.
