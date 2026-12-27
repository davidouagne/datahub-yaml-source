# The two copies of the CI/CD, security and quality standard: comparison and proposal

Research date: 2026-12-27, for issue
[#150](https://github.com/davidouagne/datahub-yaml-source/issues/150).

**Status: proposal.** Nothing here is applied. Neither standard document, no setting and no file
of the exporter repo was changed. The maintainer chooses the option (section 6).

## Summary

- The two files are not copies of one document. This repo's copy is a **record of its live state**
  (336 lines). The exporter's copy is a **list of rules** for both repos (155 lines).
- The two repos themselves agree on almost everything: same ruleset, same merge settings, same
  security settings. What drifted is the text.
- There are four contradictions between the copies: which one is authoritative, whether this repo
  enforces DCO, whether Dependabot security updates may stay off, and which auto-merge policy this
  repo has. Live state settles the last three, each time in favour of this repo's copy.
- Both copies are also out of date about **their own** repo. The exporter's says the coverage floor
  is 80 % (it is 90 %). This repo's lists two open CodeQL alerts (both were fixed on 2026-09-17), and says
  that version updates ignore transitive dependencies (they have covered them since 2026-10-13).
- **Recommendation**: one short shared core, hosted once in `datahub-yaml-source`, plus one local
  profile per repo that links to it. With no second copy, no copy-drift check is needed.

## Sources and notation

| Ref | Meaning | Commit |
|---|---|---|
| `Y:` | `docs/standards/ci-cd-security-quality.md` in `datahub-yaml-source` | [`fb0a236`](https://github.com/davidouagne/datahub-yaml-source/blob/fb0a236a9dd9b4b85618f033411faf78aa76027e/docs/standards/ci-cd-security-quality.md) |
| `E:` | the same path in `datahub-healthdcat-ap-exporter` | [`8c345b4`](https://github.com/davidouagne/datahub-healthdcat-ap-exporter/blob/8c345b4e347bf9ea0770e4e8fcdb099c0c75ec9f/docs/standards/ci-cd-security-quality.md) |
| `yaml/<file>`, `exp/<file>` | another file of either repo | same commits |
| `api <path>` | `gh api repos/davidouagne/<repo>/<path>`, read-only | read on 2026-12-27 |

A number after a colon is a line number. **[Inferred]** marks a conclusion that no source states.

Classification used in the tables:

- **Shared**: a shared standard, which should read the same for both repos.
- **Specific**: a legitimate difference between a connector and an exporter.

## 1. What both copies state

| Practice | `Y:` | `E:` | Do they agree? | Class |
|---|---|---|---|---|
| No required approval, no `CODEOWNERS`, single maintainer | 37-41 | 26-28 | Yes. Live: `required_approving_review_count: 0` in both (`api rules/branches/main`) | Shared |
| `main` protected by a ruleset only, never with classic protection | 33-36 | 48-49 | Yes. Live: `api branches/main/protection` is 404 in both | Shared |
| Required checks: `CI status`, `dependency-review`, `dco`, `commitlint`; not strict | 106-108 | 50-52 | Yes. `E:` is conditional ("where the repo has them"), `Y:` is an exact list. Live: the same four in both | Shared |
| Admin bypass, force-push and deletion blocked | 44-48, 100-101 | 53-54 | Yes, and live in both | Shared |
| Aggregate `CI status` over `lint`, `typecheck`, `test`, `build` | 64-77 | 44-47 | Yes (`yaml/ci.yml:240-254`, `exp/ci.yml:160-174`) | Shared |
| `mypy` strict on `src` | 71-73 | 41-42 | Yes (`yaml/pyproject.toml:218-220`, `exp/pyproject.toml:80-81`) | Shared |
| Coverage gate is `pytest --cov-fail-under`, floor 80 | 74-75, 92-94 | 67-68 | The texts agree, but the exporter runs at 90 (section 4) | Rule shared, value specific |
| Codecov informational only | 92-93 | 69-72 | Yes (`yaml/codecov.yml:17,20`, `exp/codecov.yml:12,16`) | Shared |
| `dependency-review` at `high`, GPL/AGPL deny-list | 276-278 | 61-63 | Yes, the same six SPDX identifiers | Shared |
| CodeQL default setup, weekly, advisory | 238-249 | 80-85 | Yes, except the language list (section 4) | Shared |
| Weekly `pip-audit` that opens an issue and does not fail on a finding | 232-236 | 107-111 | Yes | Shared |
| Secret scanning, push protection, Dependabot alerts | 212-216 | 115-118 | Yes, and live in both | Shared |
| `SECURITY.md`: private report, no SLA, `main` and latest tag | 292-296 | 119-121 | Yes | Shared |
| Conventional Commits through `commitlint` | 141-145 | 125-126 | Yes on the rule. The allowed types and header length differ (section 2) | Rule shared, config specific |
| No PR-title check under rebase-only merging | 147-151 | 127-133 | Compatible. `E:` names only the exporter as rebase-only; both repos are | Shared |
| Dependabot weekly on `uv` and `github-actions`, grouped | 175-180 | 89-91 | Yes on the rule. The groups differ (section 2) | Rule shared, groups specific |
| Auto-merge through a PAT in the Dependabot secret `AUTO_MERGE_TOKEN` | 188-192 | 102-106 | Yes. Live: the secret exists in both (`api dependabot/secrets`) | Shared |
| Empty `update-type` pitfall for `indirect` security updates | 185-187 | 98-101 | Yes | Shared |
| PR template with repo-specific checks | 300-302 | 137-138 | Yes | Rule shared, checks specific |
| `release-please` in manifest mode | 155-163 | 142-144 | Yes on the rule. The release type differs (section 2) | Rule shared, type specific |
| PyPI Trusted Publishing, `pypi` environment with a required reviewer | 164-167, 311-315 | 145-147 | Yes. Live: one reviewer, deployment from `main` only, in both | Shared |

## 2. What only one copy covers

### Only in this repo's copy

| Topic | `Y:` | State of the exporter | Class |
|---|---|---|---|
| Linear history and rebase merge only, in the ruleset | 42-43, 104-105 | Same live | Shared |
| Review threads must be resolved | 38, 103 | Same live | Shared |
| `tags-v` ruleset protecting `v*` tags | 35-36, 111-113 | Same live | Shared |
| Repo settings: auto-merge, delete branch on merge, update branch, rebase only | 57-58, 199-202 | Same live (`api .`) | Shared |
| `can_approve_pull_request_reviews: true` | 203 | Same live (`api actions/permissions/workflow`) | Shared |
| Minor bumps of transitive dependencies auto-merge | 181-183 | Same (`exp/dependabot-auto-merge.yml:68-72`), but `E:` presents it as exporter-only (section 3) | Shared |
| `lowest` test leg at the declared floors | 74 | Same (`exp/ci.yml:81`) | Shared |
| Coverage floor on the `highest` legs only | 74-75, 92 | On all four legs: the `pytest` step has no condition (`exp/ci.yml:106-107`) | Specific |
| 3-day Dependabot `cooldown` on `uv` | 179 | Same (`exp/dependabot.yml:9-10`) | Shared |
| `deps` for production `uv` bumps, `build` for dev | 187-188 | Same (`exp/dependabot.yml:15-16`) | Shared |
| Prefix for Actions bumps: `ci` | 188 | `build` with scope (`exp/dependabot.yml:34-35`) | Specific: `ci` is not an allowed type there (`exp/commitlint.config.mjs:7`) |
| Production bumps in two groups, `prod-patch` and `prod-minor` | 177-179 | One group, `prod-minor-patch` (`exp/dependabot.yml:23-25`) | Specific today, worth aligning: the split keeps a minor from blocking patches |
| Auto-merge evaluated for each member of a grouped PR | 184-185 | Uses the PR-level metadata only (`exp/dependabot-auto-merge.yml:44-72`) | Specific (implementation) |
| Recovery run through `workflow_dispatch(publish_tag)`, advisory `smoke` job | 156-159, 168-169 | Same (`exp/release.yml:15-20,146-162`) | Shared |
| `simple` release type, version from the tag through `hatch-vcs` | 161-163, 316-317 | `python` type, static version, `uv.lock` resynced (`exp/release-please-config.json:7`, `exp/release.yml:58-91`) | Specific |
| Ruff rule set with `ANN` and `PL` | 67-70 | `PL` and `W`, no `ANN` (`exp/pyproject.toml:58`) | Specific |
| Base-only install still registers the `yaml` plugin | 76-77 | CLI and embedded SHACL/vocabulary smoke tests (`exp/ci.yml:139-158`) | Specific |
| Coverage uploaded from three legs | 92 | From the 3.13 leg only (`exp/ci.yml:110`) | Specific |
| Limit of `deny-licenses` on `AND` expressions | 283-290 | Same action, same option, so the same limit **[Inferred]** | Shared |
| Known limit of security updates held back by a parent | 229-230 | Same, recorded in `exp/docs/adr/0003-chaine-ci-cd.md:306-309` | Shared |
| GitHub Pages disabled | 204 | Also off (`api .` gives `has_pages: false` in both) | Specific (history of this repo) |
| Change history of the required checks and of `quality.yml` | 18-29, 79-86, 119-127 | n/a | Specific, and better kept in the specs and ADRs |

### Only in the exporter's copy

| Topic | `E:` | State of this repo | Class |
|---|---|---|---|
| Workflow-level `permissions: {}`, raised per job | 39-40 | Five of six workflows comply; `yaml/ci.yml:23-24` sets `contents: read` (section 4) | Shared |
| A context can be required only once it has run | 54-55 | Applies equally | Shared |
| Checks of other workflows stay separate from `CI status` | 55-56 | Same live | Shared |
| Upload coverage even when the floor fails: `if: always()`, `fail_ci_if_error: false` | 73-76 | Same (`yaml/ci.yml:174,179`) | Shared |
| Which decisions each repo takes alone (DCO, auto-merge) | 29-35 | Now the same decision in both | Shared, to rewrite |
| Out of scope: Scorecard, SHA pinning everywhere, SLSA provenance | 149-155 | Not stated in `Y:`. Live: `sha_pinning_required: false` in both | Shared |

### In neither copy

| Topic | This repo | Exporter | Class |
|---|---|---|---|
| Web commits must be signed off (`web_commit_signoff_required`) | `false` | `true` | Shared: both require `dco`, so an unsigned web edit fails the check |
| Pinning of the actions in the publish job | `@v8` and the **branch** `release/v1` (`yaml/release.yml:131,137`) | Pinned by SHA (`exp/release.yml:137,144`), decided in `exp/docs/adr/0003-chaine-ci-cd.md:234-237` | Shared: the job holds `id-token: write` in both |
| `require_extra_approval_for_unattributed_changes` in the ruleset | `true` | `true` | Shared. Missing from `Y:99-109` and from `exp/docs/rulesets/main.json`; present in `yaml/docs/rulesets/main.json` |
| Private vulnerability reporting enabled | `true` | `true` | Shared: `SECURITY.md` depends on it |
| Weekly version updates of transitive dependencies | Covered: `allow: dependency-type: all` (`yaml/dependabot.yml:46-47`, since `dfe8d81`). `Y:223` still says the opposite (Y7) | Not covered: no `allow` key in `exp/dependabot.yml`, so transitive PRs are security updates only (`E:96-97`) | Specific: a deliberate divergence, commented in `yaml/dependabot.yml:40-45` |
| Job timeouts | On every job except `ci-status` and `auto-merge` | Only in `validateur-officiel.yml` | Shared candidate |
| `commitlint` limits | 100-character header, 12 types | 72-character header, 8 types (`exp/commitlint.config.mjs:7,13`) | Specific |
| Pre-commit hooks | None | Optional Ruff hooks (`exp/.pre-commit-config.yaml`) | Specific |
| Official-validator workflow, RDF reference | n/a | `exp/.github/workflows/validateur-officiel.yml` | Specific |

## 3. Where the copies contradict each other

| # | Subject | This repo's copy | Exporter's copy | Live state | Class |
|---|---|---|---|---|---|
| C1 | Which copy is authoritative | "this copy, in datahub-yaml-source, is authoritative" (`Y:2`) | "this is the canonical copy" (`E:3`) | Not a setting. Issue #48 and the exporter's issue 65 **both** name `datahub-yaml-source`. `E:16-19` says that the exporter's was written first only because the other did not exist yet | Shared |
| C2 | DCO in this repo | Checked and required (`Y:49-56`) | "deliberately leaves it absent" (`E:31`) | `dco` is a required check in both rulesets. `E:` is wrong | Shared |
| C3 | Dependabot security updates | Enabled, because version updates ignore transitive dependencies (`Y:217-228`). The setting is right, but that reason no longer holds here (Y7) | "can stay off if it would duplicate the SCA job" (`E:116-118`) | Enabled in both (`api automated-security-fixes`). The exporter's own ADR dropped the "duplicate" argument (`exp/docs/adr/0003-chaine-ci-cd.md:296-303`). `E:` is out of date | Shared |
| C4 | Auto-merge of transitive minor bumps | Both repos do it (`Y:181-183`) | The common rule excludes it, and only the exporter "also" does it (`E:92-97`) | Both workflows accept `indirect` minors (`yaml/dependabot-auto-merge.yml:95-96`, `exp/dependabot-auto-merge.yml:70-72`). `E:` is out of date. The effect differs: here the rule also merges weekly version updates, in the exporter only security updates (`yaml/dependabot-auto-merge.yml:11-12`) | Shared |

Both headers also say that the other file is an identical copy (`Y:3-5`, `E:4-7`). It is not.

## 4. Where a copy no longer matches its own repo

The tables also list omissions that make a copy incomplete rather than wrong (Y5, Y6, E4).

### This repo

| # | The copy says | Live state | Class |
|---|---|---|---|
| Y1 | Two open CodeQL alerts, "deliberately left untouched", at `yaml_source_config.py:32` (`Y:261-272`) | None open. `api code-scanning/alerts` gives #1 and #2 as `fixed` at `2026-09-17T18:49:18Z`, after commit `5032b4b` ("use exact host match instead of URL substring check"). The quoted `startswith("github.com/")` guards no longer exist | Specific |
| Y2 | The CodeQL spec "should be refreshed" for the language list (`Y:254-259`) | Done: `yaml/docs/specs/spec-process-cicd-codeql.md:56,176` (v1.1, 2026-09-15). The "Known Baseline" of that spec (105-114) has the same problem as Y1 | Specific |
| Y3 | No JavaScript in the repo, so the JS/TS languages come from GitHub's bundling (`Y:251-254`) | The language list is still accurate, but the search left out `.mjs`: `commitlint.config.mjs` is tracked. It was committed at 10:11 UTC on 2026-09-15 (`14ed520`), and the CodeQL setup was last updated at 10:17 UTC. That file is the likely cause **[Inferred]**. Against it: the exporter has the same file and analyses only `actions` and `python` | Specific |
| Y4 | The required checks changed "three times" (`Y:119`) | The same paragraph describes four changes | Specific |
| Y5 | The ruleset summary (`Y:99-109`) | Matches the ruleset, except that it omits `require_extra_approval_for_unattributed_changes: true` | Shared |
| Y6 | The PR template covers commits, tests, regeneration, golden files and lint (`Y:300-302`) | It also has a Version check item for a wider DataHub range | Specific |
| Y7 | Version updates ignore transitive dependencies, and `pip-audit` only detects (`Y:221-225`) | No longer true here: `allow: dependency-type: all` (`yaml/dependabot.yml:46-47`), added by `dfe8d81` on 2026-10-13 for issue #96. Security updates still help, since they do not wait for the weekly run | Specific |

I found no other mismatch in this copy.

### Exporter

| # | The copy says | Live state | Class |
|---|---|---|---|
| E1 | The gate is `--cov-fail-under=80` (`E:67`) | 90: `exp/ci.yml:107`, raised by `78eac43` on 2026-09-17 | Specific value of a shared rule |
| E2 | Dependabot security updates "can stay off" (`E:116-118`) | Enabled since 2026-10-05 (see C3) | Shared |
| E3 | `datahub-yaml-source` "holds (or will hold)" a copy and "hadn't created it yet" (`E:4,16-19`) | It has existed since 2026-09-15 (`4c12594`) | Shared |
| E4 | Baseline jobs of the pipeline (`E:41-43`) | Still true, but silent on the `lowest` leg (`exp/ci.yml:81`) and on the advisory `pip-audit` step on every PR (`exp/ci.yml:41-43`) | `lowest`: shared. `pip-audit` step: specific |
| E5 | "Each repo's own ADR" records the supply-chain non-goal (`E:152-154`) | True for the exporter (`exp/docs/adr/0003-chaine-ci-cd.md:12-14,255-258`). No ADR or spec here mentions Scorecard or SLSA | Shared |

I found no other mismatch about the exporter in its copy.

### Live state against a shared rule (class: shared)

One rule of the exporter's copy is not met here: `E:39` asks for `permissions: {}` at workflow
level, while `yaml/ci.yml:23-24` grants `contents: read`. The effect is small, since each job needs
that permission for checkout except `ci-status`. Every other workflow of both repos uses
`permissions: {}`.

## 5. Why they drifted

- **They do different jobs.** `Y:10-16` sets out to describe "the state that actually exists".
  `E:` states rules, and mentions a repo only where it differs. Text cannot be copied between them.
- **The state is repeated.** Values such as the coverage floor, the check list and the alert count
  also live in workflows, `docs/rulesets/*.json`, specs and ADRs. Each change must reach all of them.
- **Changes land in one repo.** C2, C3, C4 and E1 are all changes made in one repo, or in both,
  without a matching edit in the exporter's copy.
- **Almost nothing leads to the document.** A search on `ci-cd-security-quality` (without
  `CHANGELOG.md`) finds one file here, `yaml/docs/specs/spec-process-cicd-codeql.md` (56, 112, 176), and
  none in the exporter. A workflow change does not bring it to mind.

## 6. Options and recommendation

### 6.1 One document or two?

| Option | For | Against |
|---|---|---|
| A. One identical document in both repos | The original intent of #48 | Needs every repo-specific value to be conditional, and every edit to be made twice. This is what failed |
| B. Two independent documents | No coordination | Accepts C1-C4 as normal, and loses the shared rules that keep both repos aligned |
| **C. A shared core plus one local profile per repo** | Each fact has one home. The core changes rarely, and the profile changes with its own repo | One initial rewrite. A reader of the exporter follows one link |

**Recommended: C.** Sections 1 and 2 show that the rules are shared and the values are specific,
so the split already exists in practice.

### 6.2 Which repo hosts the core?

| Option | For | Against |
|---|---|---|
| **`datahub-yaml-source`** | Both origin issues say so. It has the origin issue, the comparison notes and the more accurate copy. Its docs are in English, like both copies | The exporter's text is closer to the form of the core |
| `datahub-healthdcat-ap-exporter` | Its text is nearly the core already | Reverses a decision written in both issues. Its other docs are in French |
| A third repo (`.github` or a standards repo) | Neutral if a third project appears | One more repo to maintain for two consumers |

**Recommended: `datahub-yaml-source`**, starting from the exporter's text, corrected as in
sections 3 and 4.

### 6.3 How does the other repo point to it?

| Option | For | Against |
|---|---|---|
| Identical copy | Readable offline | A second copy that drifts, or needs a check |
| Link only | Nothing to keep in sync | Leaves the exporter's own values without a home |
| **Link plus a local profile** | No duplicated rule, and local values stay next to the code that sets them | A rule change in the core reaches the exporter without a PR there |

**Recommended: a link plus a local profile.** To limit the drawback, a change to a core rule opens
an issue in the exporter when that repo must act. The link points to `main`, not to a commit:
a pinned link would become another thing to update.

### 6.4 Is a drift check worth adding?

| Option | For | Against |
|---|---|---|
| Compare the two copies in CI | Catches textual drift | With option C there is nothing to compare. It would not have caught Y1 or E1, where a copy disagrees with its own repo |
| Compare `docs/rulesets/*.json` with the live rulesets, on a schedule | Catches a real settings change. Both repos already have the files | A new workflow to maintain. The token of a workflow may not see every field, `bypass_actors` for instance (not tested) |
| **None for now** | No cost | Relies on the profile being short and linked from the places people edit |

**Recommended: no check for now.** Remove the duplication first. If a ruleset changes unnoticed
later, the second option is the one to add.

## 7. Proposed reconciled outline

**Shared core**, `docs/standards/ci-cd-security-quality.md` in `datahub-yaml-source`. Rules only:
no dates, no issue history, no value that a repo may choose.

1. Scope: two repos, one maintainer; when to revisit; how a repo records a deviation
2. Governance: ruleset only; PR without approval; resolved threads; linear history, rebase only;
   admin bypass; protected `v*` tags
3. CI: `permissions: {}`; `lint`, `typecheck`, `test` (`highest` and `lowest`), `build`; the
   `CI status` aggregate; required checks; order for adding a required check
4. Coverage: the gate is in `pytest`, at 80 or more; Codecov is informational
5. Commits and PRs: Conventional Commits, DCO, PR template
6. Dependencies: Dependabot, security updates on, auto-merge policy and its PAT, the empty
   `update-type` pitfall, weekly `pip-audit`
7. Security: CodeQL, dependency review and its `AND`-license limit, repo settings, `SECURITY.md`
   with private reporting
8. Release: `release-please`, Trusted Publishing, the `pypi` environment, recovery and smoke run
9. Out of scope: Scorecard, SHA pinning everywhere, SLSA

Web sign-off, SHA pinning of the publish job and job timeouts are not in this outline: the repos
differ on them today. Each one that both repos adopt (section 8) becomes a core rule.

**Local profile**, `docs/standards/local-profile.md` in each repo:

1. Link to the core
2. Local choices, each as its reason plus a link to the file that sets it, without repeating the
   value: coverage floor and the legs it covers, Ruff rules, `commitlint` limits, Dependabot scope
   (`allow`), groups and prefixes, release type, content of the `build` and `smoke` jobs
3. Extra workflows
4. Deviations from the core, each with its reason
5. Links to the workflows, `docs/rulesets/`, ADRs and specs, which hold the detail

## 8. Edits each repo would need

Proposed only. To be turned into issues once an option is chosen.

### `datahub-yaml-source`

1. Rewrite the standard as the shared core. New header: "Shared by `datahub-yaml-source` and
   `datahub-healthdcat-ap-exporter`. This is the only copy. Local choices are in each repo's
   `docs/standards/local-profile.md`." This settles C1.
2. Create `docs/standards/local-profile.md` from what is specific in the current file. Drop the change
   history, which the specs and ADRs already hold.
3. Remove the alert baseline and the outdated language note (Y1-Y3), also in
   `docs/specs/spec-process-cicd-codeql.md`. Give the current reason for security updates (Y7).
4. Link to the core and the profile from `CONTRIBUTING.md` and `AGENTS.md`.
5. Decide, separately from the document (recommended: all three):
   - `permissions: {}` at workflow level in `ci.yml`, with `contents: read` per job;
   - `web_commit_signoff_required: true`, like the exporter;
   - pinning the publish job's actions by SHA, like the exporter.

### `datahub-healthdcat-ap-exporter`

1. Replace `docs/standards/ci-cd-security-quality.md` with a short pointer to the core, so that
   existing links still work. This removes the second "canonical" header (C1) and C2-C4.
2. Create `docs/standards/local-profile.md`, covering the higher coverage floor (E1), the static version
   with its `uv.lock` step, and the official validator.
3. Link to both from `CONTRIBUTING.md` and `CLAUDE.md`.
4. Refresh `docs/rulesets/main.json`, which lacks `require_extra_approval_for_unattributed_changes`.
5. Decide, separately from the document (recommended: both):
   - splitting `prod-minor-patch` into two groups, as here;
   - job timeouts.

## 9. Decisions for the maintainer

1. Structure: A, B or **C** (6.1)
2. Host of the core: **`datahub-yaml-source`** or the exporter (6.2)
3. Exporter side: identical copy, link only, or **link plus local profile** (6.3)
4. Drift check: **none for now**, or a scheduled ruleset comparison (6.4)
5. Separate setting changes: **all**, some or none of those listed in section 8

The recommended choice is in bold.
