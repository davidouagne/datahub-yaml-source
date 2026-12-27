---
title: CI/CD Process Specification - Dependency Updates (Dependabot)
version: 1.15
date_created: 2026-09-07
last_updated: 2026-12-27
owner: David Ouagne
tags: [process, cicd, github, automation, dependencies, dependabot, supply-chain]
---

## Process Overview

**Purpose**: Keep the project's Python dependencies and GitHub Actions pins current with low manual
overhead. Dependabot opens the PRs; low-risk ones (patch-level, any dependency; minor-level, dev-only
and transitive dependencies) auto-merge once required checks are green (`docs/specs/spec-process-cicd-dependabot-auto-merge.md`,
ADR-0003); everything else — majors, minor bumps to direct production dependencies, and any bump that
changes what the package requires in `pyproject.toml` — still waits for a
human to review and merge it by hand.

**Trigger**: Dependabot's own weekly schedule (Mondays). Not a GitHub Actions workflow — this is the
native Dependabot service, configured by `.github/dependabot.yml`. There is no file under
`.github/workflows/` for it, so this document is the design contract for `.github/dependabot.yml`
directly (same arrangement as `docs/specs/spec-process-cicd-codeql.md`).

**Target Environments**: None. Produces pull requests only.

> **Status**: Implemented at `.github/dependabot.yml`. Changes to either that file or this document
> should keep the other in sync, per Change Management below.

## Execution Flow Diagram

```mermaid
graph TD
    A[Dependabot weekly scan - Monday] --> B{uv: dev-only bump?}
    B -->|yes, any level incl. major| C[dev-dependencies group PR]
    B -->|no, production or indirect, patch| D[prod-patch group PR]
    B -->|no, production or indirect, minor| D2[prod-minor group PR]
    B -->|no, production, major| E[Individual PR]
    A --> F{github-actions: any bump}
    F --> G[actions group PR, any level incl. major]
    C --> H[ci.yml + dependency-review.yml run on the PR]
    D --> H
    D2 --> H
    E --> H
    G --> H
    H --> I{dependabot-auto-merge.yml classifies<br/>every member of the PR independently}
    I -->|all members: patch, any dependency<br/>or minor, dev-only or transitive dependency,<br/>package requirements unchanged| J[gh pr merge --auto<br/>merges once required checks pass]
    I -->|any member: major<br/>or minor, production dependency,<br/>or package requirements changed| K[Maintainer reviews & merges by hand]

    style A fill:#e1f5fe
    style K fill:#fff3e0
    style J fill:#e8f5e8
```

## Configuration (authoritative pointer: `.github/dependabot.yml`)

This section records the decisions and their rationale; the file is the source of truth.

| Setting | Value | Rationale |
|---------|-------|-----------|
| `version` | `2` | Current Dependabot config schema. |
| Ecosystems | `uv` (`/`) and `github-actions` (`/`) | `uv` covers `pyproject.toml` + `uv.lock` at the repo root (project dependencies, optional-dependencies, and the `dev` dependency group). `github-actions` covers the `uses:` pins in `.github/workflows/*.yml`. |
| `schedule.interval` | `weekly` | One batch a week is enough churn for a solo maintainer; `daily` would just lengthen the manual queue. |
| `schedule.day` | `monday` | Predictable — the maintainer knows when to expect the PRs. |
| `cooldown` (`uv` only) | `default-days: 3` | A newly-published version must be at least 3 days old before Dependabot proposes it — lets a bad release get yanked/patched upstream before it ever reaches a PR here. Matches the sibling repo; not applied to `github-actions` (neither repo applies it there). |
| `allow` (`uv` only) | `dependency-type: all` | Dependabot's default is direct dependencies only, which never touches a transitive pin in `uv.lock`. Issue #96: `multidict` 6.8.0 (via `aiohttp`) carried GHSA-54p9-h82j-f925 for a week; GitHub never raised a Dependabot alert for it (advisory reviewed, version in the dependency graph, cause unknown), so no security update fired either, and only `pip-audit` caught it. With `all`, the weekly run bumps indirect deps too, without depending on the alert pipeline. **Deliberate divergence from the sibling repo**, which keeps the default. Auto-merge eligibility: indirect patch and minor bumps both auto-merge (minor since v1.9; `dependabot-auto-merge.yml` spec v1.6). Dependabot files indirect bumps under `dependency-type: production` for grouping (observed on PR #107), which is why production patch and minor bumps are split into separate groups (v1.8). |
| `groups` — `uv` | `dev-dependencies`: `dependency-type: development`, `patterns: ["*"]` (**every** dev bump, any level including major); `prod-patch`: `dependency-type: production`, `update-types: ["patch"]`; `prod-minor`: `dependency-type: production`, `update-types: ["minor"]` (production majors excluded from both, arrive individually) | `dev-dependencies` matches the sibling repo (adopted 2026-09-15). The production side **diverges from the sibling** (v1.8), which keeps a single `prod-minor-patch` group: with `allow: all`, that group almost always held at least one minor bump that was then ineligible, and since auto-merge eligibility is all-or-nothing per PR (see below), the whole group waited for review — the patches included (PR #107). Splitting by update type lets `prod-patch` auto-merge on its own; `prod-minor` auto-merges only when it holds no direct production dependency (indirect minors are eligible since v1.9). A grouped PR that bundles a major dev bump alongside an eligible patch is still correctly refused auto-merge as a whole: `dependabot-auto-merge.yml` evaluates every member independently (its VLD-007), so one ineligible entry blocks the entire group. |
| `groups` — `github-actions` | `actions`: `patterns: ["*"]` (every bump, any level including major — no update-types filter) | Also matches the sibling exactly. Unlike `uv`, there is no "majors stand alone" carve-out for this ecosystem in either repo. |
| `open-pull-requests-limit` | `5` per ecosystem | With grouping, steady state is ~1-2 grouped PRs; 5 is headroom without letting the queue balloon. |
| `labels` | `uv`: `["dependencies"]`. `github-actions`: `["dependencies", "github-actions"]` | The `dependencies` label is also used by `.github/workflows/audit.yml`'s weekly `pip-audit` scan (`docs/specs/spec-process-cicd-audit.md`) to open/dedupe its own findings under the same label. Both labels are created in the repo, not left to Dependabot's implicit creation (`github-actions` added 2026-09-15, matching the sibling). As of issue #58, release notes are grouped by Conventional Commit type via `release-please` rather than by PR label — neither label feeds a changelog category (see `docs/specs/spec-process-cicd-release.md` v2.0). |
| `assignees` | `["davidouagne"]`, both ecosystems | Matches the sibling repo; makes every Dependabot PR show up assigned rather than unowned, no functional gating effect (single maintainer). |
| `commit-message.prefix` | `deps` (uv production, transitives included), `prefix-development: build` (uv dev), `ci` (github-actions); no `include: scope` | `deps` since v1.9, matching the sibling: the type alone tells production from dev, so the `deps`/`deps-dev` scope is dropped. Since v1.13 none of these prefixes triggers a release or appears in the changelog (ADR-0011): the bumps change `uv.lock`, the dev tooling or the workflows, not the published package. A bump that needs a new range in `pyproject.toml` is the exception: see `CONTRIBUTING.md`, "Changing the client requirement". `ci:` for workflow/tooling. **Deliberately not** matching the sibling here, which uses `build` for both ecosystems — see `docs/specs/spec-process-cicd-commit-policy.md` REQ-007 for why this repo's own commit-type conventions (`ci:` for workflow/tooling) take precedence over sibling parity on this one setting. |
| `ignore` | **none** | See below. |
| Auto-merge | Patch-level bumps (any dependency) and minor-level bumps to dev-only dependencies, via `.github/workflows/dependabot-auto-merge.yml` | ADR-0003 / issue #51, superseding the original no-auto-merge decision on wayfinder map issue #1. Majors, minor bumps to production dependencies, and any PR that changes the runtime dependencies or an extra in `pyproject.toml` still require manual review; see `docs/specs/spec-process-cicd-dependabot-auto-merge.md` for the workflow's own contract. |

### No `ignore` for `acryl-datahub` majors

`pyproject.toml` caps the `acryl-datahub` client below the next minor on purpose (`<1.11` as of
v1.12) — a client minor can bring undeprecated breaks in the experimental `datahub.sdk.*` surface this
connector builds on (documented inline in `pyproject.toml`). Dependabot will open a PR proposing to
lift that ceiling. That PR is **wanted**: the by-hand review it gets (like every dependency PR), on
green `highest` legs, is the gate ("Changing the client requirement" in `CONTRIBUTING.md`). It doesn't
change the supported servers, which are declared on their own (ADR-0007 §1, §7), so it needs no Version
check. An `ignore` rule would only suppress a signal the maintainer wants queued.

A client minor already under the cap (1.10, issue #232),
is an ordinary production minor: it can arrive inside `prod-minor`, is never auto-merged, and is
reviewed by hand on green `test (highest, …)` legs, with no new Version check (ADR-0007 §7).

### Actions pinned by SHA

The two actions of `release.yml`'s `pypi-publish` job are pinned by commit SHA, with the version in a
comment on the same line. Dependabot's `github-actions` updater bumps the SHA and the comment together.
No action is pinned to a branch, which Dependabot would not update.

## Requirements Matrix

### Functional Requirements

| ID | Requirement | Priority | Acceptance Criteria |
|----|-------------|----------|---------------------|
| REQ-001 | Python deps are monitored. | High | A `uv` update block with `directory: "/"` exists; Dependabot's "Last checked" for uv is current on the repo's Insights > Dependency graph > Dependabot tab. |
| REQ-002 | Workflow action pins are monitored. | High | A `github-actions` update block with `directory: "/"` exists and is shown as active. |
| REQ-003 | Non-breaking bumps do not flood the queue. | High | On `uv`: dev-only bumps (any level) group into `dev-dependencies`; production (and indirect) patch bumps group into `prod-patch`, production (and indirect) minor bumps into `prod-minor`. On `github-actions`: every bump (any level) groups into `actions`. Not one PR per package. |
| REQ-004 | Production breaking bumps are individually reviewable. | Medium | A major-version update to a **production** `uv` dependency appears as its own PR, outside any group — `prod-patch` and `prod-minor` exclude majors by their `update-types` filters. **Does not hold for `uv` dev-dependency majors or any `github-actions` major** (both group unconditionally, matching the sibling repo, adopted 2026-09-15) — a major there can arrive bundled inside an otherwise-routine group PR; REQ-005's auto-merge eligibility check still catches this per-member (see Configuration table). |
| REQ-005 | Only low-risk dependency changes merge unreviewed. | High | Patch-level bumps (any dependency) and minor-level bumps to dev-only dependencies auto-merge once required checks pass (`docs/specs/spec-process-cicd-dependabot-auto-merge.md`); majors, minor bumps to production dependencies, and any PR that changes the runtime dependencies or an extra in `pyproject.toml` still require a human to merge. |
| REQ-006 | ~~Dependabot PRs are categorised in release notes.~~ **Superseded (issue #58).** | — | Previously: Dependabot PRs carried the `dependencies` label, routed to a `⬆️ Dependencies` release-notes category by `.github/release.yml`. `release-please` (`docs/specs/spec-process-cicd-release.md` v2.0) now groups release notes by Conventional Commit type instead; `.github/release.yml` was removed. Dependabot's own `deps:`/`build:`/`ci:` commit-message prefixes (this spec's own config table) are hidden from the changelog since v1.13 (ADR-0011). |

### Security Requirements

| ID | Requirement | Implementation Constraint |
|----|-------------|---------------------------|
| SEC-001 | Dependabot security updates stay enabled. | Repo setting "Dependabot security updates" is on; a `dependabot.yml` presence does not disable it. Security PRs bypass the weekly schedule by design. |
| SEC-002 | No secret is exposed to Dependabot. | The config declares no `registries`; all indexes are public (PyPI, GitHub). The Dependabot secret `AUTO_MERGE_TOKEN` (ADR-0006) is unrelated: Dependabot's updater never uses it; only the `auto-merge` job of `dependabot-auto-merge.yml` reads it. |

## Error Handling Strategy

| Situation | Response | Recovery Action |
|-----------|----------|------------------|
| Grouped PR's CI fails (`ci.yml`) | PR stays open, red | Inspect which member bump broke it; comment `@dependabot recreate` after splitting, or bump the offending package's constraint by hand and close the PR. |
| A major bump PR is unwanted right now | Leave open or close | Closing tells Dependabot to stop re-opening that exact version; it will re-propose on the next major. Add a scoped `ignore` only if a bump must be suppressed long-term (spec update required). |
| `dependabot.yml` is itself malformed | Dependabot posts an error on the repo's Dependabot tab; no PRs are opened | Fix per the error; validate against GitHub's `dependabot.yml` schema. |

## Quality Gates

| Gate | Criteria | Bypass Conditions |
|------|----------|---------------------|
| CI on Dependabot PRs | `ci.yml` (`CI status`, which since v1.12 includes lint/typecheck), `dependency-review.yml` (`dependency-review`) and `commit-policy.yml` (`dco`, `commitlint`) pass before merge | None — Dependabot PRs go through the same required checks as any PR to `main` (enforced by its repository ruleset), including the ones auto-merged; `gh pr merge --auto` queues the merge, it does not bypass the ruleset. Dependabot's commits carry a `Signed-off-by` trailer, so `dco` passes. |
| Human review | Every non-low-risk Dependabot PR is read and merged by a maintainer | Patch-level bumps (any dependency) and minor-level bumps to dev-only dependencies skip this gate, unless the PR changes what the package requires — see `docs/specs/spec-process-cicd-dependabot-auto-merge.md` (ADR-0003 / issue #51). |

## Integration Points

| Component | Relationship | Mechanism |
|-----------|---------------|-----------|
| `docs/specs/spec-process-cicd-ci.md` (CI) | Gates Dependabot PRs (`CI status`, including `lint`/`typecheck` since v1.12) | `ci.yml` triggers on `pull_request` to `main` |
| `docs/specs/spec-process-cicd-dependency-review.md` | Gates Dependabot PRs (`dependency-review`, required since v1.2) | `dependency-review.yml` triggers on `pull_request` to `main` |
| `.github/workflows/audit.yml` (`docs/specs/spec-process-cicd-audit.md`) | Reuses the `dependencies` label this config creates/relies on, for its own weekly `pip-audit` findings | `gh issue create --label dependencies` |
| `docs/specs/spec-process-cicd-release.md` | **No longer** consumes the `dependencies` label (superseded, issue #58 — see REQ-006) | `release-please` groups by Conventional Commit type instead |
| Repo "Dependabot security updates" setting | Complementary — this file governs scheduled *version* updates; the setting governs on-demand *security* updates | GitHub repo setting, not this file |
| `docs/specs/spec-process-cicd-dependabot-auto-merge.md` (`.github/workflows/dependabot-auto-merge.yml`) | Downstream — classifies each Dependabot PR opened under this config and auto-merges the low-risk ones | Triggers on `pull_request`, filtered to `github.actor == 'dependabot[bot]'` |

## Validation Criteria

- **VLD-001**: `.github/dependabot.yml` parses (no error banner on the repo's Dependabot tab) and lists
  both a `uv` and a `github-actions` update block, each `directory: "/"`, `interval: weekly`.
- **VLD-002**: The first weekly run (or a manual "Check for updates") produces at most three grouped PRs
  on `uv` (`dev-dependencies`, `prod-patch`, `prod-minor`) and at most one on `github-actions` (`actions`), plus
  any individual PR for a `uv` production major.
- **VLD-003**: Every Dependabot PR carries the `dependencies` label and runs `CI status` + `dependency-review`.
- **VLD-004**: The only auto-merge mechanism in the repo is `.github/workflows/dependabot-auto-merge.yml`,
  and it enables auto-merge exclusively for patch-level bumps (any dependency) and minor-level bumps to
  dev-only dependencies, never for a PR that changes what the package requires — see
  `docs/specs/spec-process-cicd-dependabot-auto-merge.md` Validation Criteria for
  the classification's own tests.
- **VLD-005**: The `dependencies` label exists in the repo independently of Dependabot having run.

## Change Management

### Update Process

1. **Specification Update**: Modify this document first.
2. **Implementation**: Apply to `.github/dependabot.yml`.
3. **Verification**: Confirm the Validation Criteria (use the repo's "Check for updates" button to
   force a run rather than waiting for Monday).
4. **Deployment**: Merge; Dependabot picks up the new config on its next run.

Adding a private `registries` block or adding an `ignore` rule are each material changes: update this
spec. Changing the auto-merge *policy* (which bump types qualify) is a material change too, but lives
in `docs/specs/spec-process-cicd-dependabot-auto-merge.md` — update that spec first, this one only if the
Configuration table's summary of the policy goes stale.

### Version History

| Version | Date | Changes | Author |
|---------|------|---------|--------|
| 1.0 | 2026-09-07 | Initial specification. `.github/dependabot.yml` added: `pip` + `github-actions`, weekly (Monday), minor/patch grouped one-PR-per-ecosystem, majors individual, limit 5, `dependencies` label, `build`/`ci` commit prefixes. No `ignore` (acryl-datahub cap left visible), no auto-merge. `dependencies` label created (`#0366d6`). Pointer added to `docs/specs/spec-process-cicd-ci.md` Dependent Workflows. | David Ouagne |
| 1.1 | 2026-09-14 | Migrated from `pip`/`setup.py` to `uv`/`pyproject.toml` (`datahub-yaml-source`#49): the Python ecosystem block's `package-ecosystem` changed from `pip` to `uv` (now tracks `pyproject.toml` + `uv.lock`), and its group renamed `pip-minor-patch` → `uv-minor-patch`. Corrected a stale reference in the "No `ignore`" note: the actual `acryl-datahub` cap is `<1.8`, not the `<1.7.0.5` this document had drifted to. No change to schedule, grouping philosophy, labels, or the no-auto-merge decision. | David Ouagne |
| 1.2 | 2026-09-15 | Superseded the map-issue-#1 no-auto-merge decision with ADR-0003 (issue #51, part of the `#48` standardization epic): added `.github/workflows/dependabot-auto-merge.yml`, which auto-merges patch-level bumps (any dependency) and minor-level bumps to dev-only dependencies once required checks pass. Majors and minor bumps to production dependencies are unaffected — still manual. Its own contract now lives in the new `docs/specs/spec-process-cicd-dependabot-auto-merge.md`; this document's Configuration/REQ-005/Quality-Gates/VLD-004 sections were updated to summarize rather than assert "no auto-merge". `.github/dependabot.yml`'s header comment updated to match. No change to schedule, grouping, ecosystems, or labels. | David Ouagne |
| 1.3 | 2026-09-15 | Cross-reference update, no config change: `docs/specs/spec-process-cicd-release.md` reached v2.0 (issue #58), replacing the manual-tag release flow with `release-please`, which removed `.github/release.yml` and its label-based release-notes categorisation. Updated every reference to that file (Configuration table's `labels` row, REQ-006 marked superseded, Integration Points, Related Specifications) — the `dependencies` label itself is unaffected and still created/used here, just no longer consumed for release notes. Added a Related Specifications / Integration Points cross-reference to `docs/specs/spec-process-cicd-audit.md`, which reuses the same label for its own findings. | David Ouagne |
| 1.4 | 2026-09-15 | Cross-reference update, no config change: `docs/specs/spec-process-cicd-quality.md` was retired and merged into `docs/specs/spec-process-cicd-ci.md` v1.12 (`ruff`/`mypy` renamed `lint`/`typecheck`, folded into `CI status`); `docs/specs/spec-process-cicd-dependency-review.md` reached v1.2, promoting `dependency-review` to a required check. Every stale `quality.yml`/`ruff`-as-required-check reference here replaced with the current `ci.yml`/`CI status` (lint/typecheck folded in) and `dependency-review.yml`/`dependency-review`. | David Ouagne |
| 1.5 | 2026-09-15 | **`.github/dependabot.yml` grouping strategy replaced to match the sibling repo exactly**, after the maintainer compared the two configs directly (part of a broader repo-settings comparison that day). `uv-minor-patch`/`actions-minor-patch` (minor+patch only, majors always individual) replaced with `dev-dependencies` (all `uv` dev-type bumps, any level including major) + `prod-minor-patch` (production minor/patch only, majors still individual) on `uv`, and `actions` (all bumps, any level including major, no carve-out) on `github-actions`. Real behavior change, not cosmetic: a major bump to a dev-only `uv` dependency or to any `github-actions` action now arrives bundled in a group PR rather than standing alone — `dependabot-auto-merge.yml`'s per-member eligibility check (already verified, VLD-007 in that spec) still correctly refuses to auto-merge a group containing an ineligible major. Also added, matching the sibling: `cooldown: default-days: 3` on `uv` only; `assignees: ["davidouagne"]` on both ecosystems; a new `github-actions` label (created in the repo) added alongside `dependencies` on the `github-actions` block. **Not** changed, by deliberate choice: `commit-message.prefix` stays `ci` for `github-actions` (sibling uses `build` for both ecosystems) — this repo's own commit-type conventions take precedence, per `docs/specs/spec-process-cicd-commit-policy.md` REQ-007's established reasoning for the same divergence. REQ-003/REQ-004, the Execution Flow Diagram, and VLD-002 updated to describe the new grouping precisely. | David Ouagne |
| 1.6 | 2026-09-20 | Documentation-accuracy correction, no `dependabot.yml` change: the CI-on-Dependabot-PRs gate now lists all five checks required by `main`'s ruleset (`docs/specs/spec-process-cicd-ci.md` v1.13). | David Ouagne |
| 1.7 | 2026-10-13 | Added `allow: [{dependency-type: all}]` to the `uv` block (issue #96) so scheduled version updates also cover transitive dependencies. Real behavior change: indirect deps in `uv.lock` now get weekly bump PRs, which means more PR volume. Deliberate divergence from the sibling repo (see the Configuration table's `allow` row). Not yet verified: which `uv` group (`dev-dependencies` / `prod-minor-patch`) Dependabot puts indirect bumps in. Check this on the first run after merge (VLD-002). | David Ouagne |
| 1.8 | 2026-10-19 | Split the `uv` `prod-minor-patch` group into `prod-patch` (`update-types: ["patch"]`) and `prod-minor` (`update-types: ["minor"]`). Answers v1.7's open question: the first run after merge (PR #107) put indirect bumps in `prod-minor-patch`, so Dependabot groups them as `production`. That PR bundled 5 patch bumps with 5 indirect minor bumps; `dependabot-auto-merge.yml` refused it as a whole (indirect minors are ineligible), so the patches waited for review too. With the split, the patch group auto-merges on its own and only minors need review. No auto-merge policy change. Deliberate divergence from the sibling repo, which keeps `prod-minor-patch`. | David Ouagne |
| 1.9 | 2026-10-26 | Aligned with the sibling repo. (1) `uv` commit prefix: `deps` for production (transitives included), `build` for dev, `include: scope` dropped; `deps` added to `commitlint.config.mjs`'s `type-enum` and to `release-please-config.json` as a `Dependencies` changelog section. (2) Cross-reference: `dependabot-auto-merge.yml` (its spec v1.6) now auto-merges minor bumps to `indirect` dependencies too (PR #112), so the `allow` and `groups` rows no longer describe indirect minors as ineligible. | David Ouagne |
| 1.10 | 2026-11-23 | Refreshed the "No `ignore` for `acryl-datahub` majors" note after the 1.8 / 1.9 widening (issues #168, #169): the cap is now `<1.10`, and lifting it follows the widening procedure in `CONTRIBUTING.md` rather than an unnamed migration task. No `dependabot.yml` behaviour change (its comment no longer names a concrete cap). | David Ouagne |
| 1.11 | 2026-12-21 | Refreshed the "No `ignore` for `acryl-datahub` majors" note after the 1.10 widening (issue #232): the cap is now `<1.11`. The 1.10 server entered before its client, so the coming 1.10 client bump stays within the cap: reviewed by hand, no new Version check (ADR-0007 §7). `dependabot.yml`: comment only, no behaviour change. | David Ouagne |
| 1.12 | 2026-12-24 | The "No `ignore` for `acryl-datahub` majors" note no longer ties the client cap to the supported servers, now declared on their own (issue #257, ADR-0007 §1). Lifting the cap needs green `highest` legs, not a Version check. No `dependabot.yml` behaviour change. | David Ouagne |
| 1.13 | 2026-12-27 | `deps`, `build` and `ci` are hidden in `release-please-config.json` (issue #308, ADR-0011): Dependabot bumps no longer trigger a release or appear in the changelog. No `dependabot.yml` behaviour change. | David Ouagne |
| 1.14 | 2026-12-27 | "What Dependabot will not touch" replaced: `release.yml` no longer pins an action to a branch (issue #309). No `dependabot.yml` change. | David Ouagne |
| 1.15 | 2026-12-27 | Cross-reference: `dependabot-auto-merge.yml` (its spec v1.8) no longer auto-merges a PR that changes the runtime dependencies or an extra in `pyproject.toml` (issue #317). `dependabot.yml`: comment only, no behaviour change. | David Ouagne |

## Related Specifications

- `docs/specs/spec-process-cicd-dependabot-auto-merge.md` — the auto-merge workflow's own contract: bump
  classification, `gh pr merge --auto`, ADR-0003.
- `docs/specs/spec-process-cicd-ci.md` — CI; gates every Dependabot PR (`CI status` required on `main`).
- `docs/specs/spec-process-cicd-quality.md` — Ruff/mypy; `ruff` required on `main`, also gates Dependabot PRs.
- `docs/specs/spec-process-cicd-release.md` — release automation; no longer consumes the `dependencies` label
  as of v2.0 (issue #58) — see REQ-006.
- `docs/specs/spec-process-cicd-audit.md` — reuses the `dependencies` label for its own weekly findings.
- `docs/specs/spec-process-cicd-dependency-review.md` — `dependency-review`; required on `main` as of v1.2, also gates Dependabot PRs.
- `docs/specs/spec-process-cicd-codeql.md` — the other GitHub-native (non-workflow-file) process in this repo.
