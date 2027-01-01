# Contributing

Thanks for considering a contribution to `datahub-yaml-source`.

## Development setup

Supported Python versions: 3.11, 3.12, 3.13 (the floor tracked in
`pyproject.toml`'s `requires-python`; 3.10 was dropped in issue #111, since
the dev tooling's security fixes require 3.11). CI
(`.github/workflows/ci.yml`) runs the test suite on all three.

This project is managed with [uv](https://docs.astral.sh/uv/). Install it
once, then:

```bash
uv sync --group dev --extra git --extra s3
```

This creates/updates `.venv`, installs the connector in editable mode with
the dev tooling and both optional extras, and registers the `yaml` source
type with `acryl-datahub` via a `datahub.ingestion.source.plugins` entry
point. Verify it's picked up with:

```bash
uv run datahub check plugins
```

## Running the tests

```bash
uv run pytest tests/unit          # unit tests
uv run pytest tests/integration   # integration test against a curated fixture,
                                   # golden-file checked
```

If you intentionally change the connector's output, refresh the integration
golden file and review the diff by hand before committing it:

```bash
uv run pytest tests/integration/yaml_source/test_yaml_source_golden.py --update-golden-files
```

## Regenerating derived docs

`docs/sources/yaml/reference.md` and
`docs/sources/yaml/schema/yaml-metadata.schema.json` are generated from the
Pydantic models in `src/datahub_yaml_source/models.py`, in the order of
`src/datahub_yaml_source/kinds.py`. Any change to those models, or to which kinds are
declared and in what order, must be followed by:

```bash
uv run python scripts/generate_json_schema.py
uv run python scripts/generate_markdown_docs.py
```

`tests/unit/test_json_schema_generation.py` and
`tests/unit/test_markdown_docs_generation.py` fail if these artifacts are out
of sync with the models, so this step is not optional.

## Adding a new `kind:` or aspect

A new field typically touches the Pydantic model in `models.py`, the relevant builder in
`src/datahub_yaml_source/builders/`, and what every change below needs.

A brand-new `kind:` is declared once, in `src/datahub_yaml_source/kinds.py`:

1. Add its model to `models.py`, and to the `EntityDoc` union there.
2. Add its builder, and its URN helper to `urns.py` if it needs one.
3. Add its `Kind(...)` to `kinds.py`, after its parent kinds: the declarations are in
   emission order. Loading, emission, counting, the JSON Schema and the Markdown reference
   all read it.
4. Add the list named in the declaration to `ParsedRepository` (`parsed_repository.py`), and its
   `<list>_scanned` counter to `YamlSourceReport`. These two and `EntityDoc` stay written by
   hand so that mypy can check their use.
5. Add the URN it declares to `duplicate_entities.py`.
6. Add it to `COUNTER_OF_KIND` in `tests/unit/test_kinds.py`, at its place in the emission
   order. The tests there fail if step 1, 3 or 4 is incomplete.

A new `aspectName:` needs its model in `models.py`, declared in `RAW_ASPECT_MODELS`, and its
case in `build_raw_aspect` (`builders/raw_aspect.py`). List the models of its nested objects in
`SUPPORTING_MODELS` (`scripts/generate_markdown_docs.py`).

In every case, regenerate the docs above, add unit tests for the model and builder, and add
to the integration fixture tree under `tests/integration/yaml_source/resources/` with a
refreshed golden file. If the new kind or aspect needs a newer DataHub server than the
supported range's floor, add its entry to the Minimum server version table in
the same PR (see "Supported DataHub versions" below).

See `_PLANNING.md` for the architecture rationale (why SDK V2 vs. raw MCP per
kind, emission ordering, reference-resolution strategy).

## Supported DataHub versions

A *Supported DataHub version* is a DataHub **server** (GMS) minor this source
is verified against (`CONTEXT.md`, `docs/adr/0007-datahub-version-support-policy.md`).
The range is declared in `src/datahub_yaml_source/server_version.py`, compared
per minor; it only ever contains verified minors. The `acryl-datahub`
requirement in `pyproject.toml` is separate: it says which **client** library
versions this source runs with. CI checks the client side at both ends of that
requirement (`test (highest, …)` from the lock,
`test (lowest, 3.11)` with every direct dependency at its floor). The server
side is checked locally, by hand, with the Version check below. It is never
run in CI.

### Version check

```bash
scripts/verify-datahub-version.sh 1.7.0
```

Prerequisites: Docker with about 8 GB of RAM, and ports 8080, 9002, 3306,
9092 and 9200 free. **Stop any other DataHub quickstart first**
(`docker compose -p datahub stop` keeps its data). The script refuses to
start if a server already answers on 8080. On Windows, run it from Git Bash,
not WSL's `bash`.

The script starts the server under a compose project of its own
(`dhys-verify-<version>`, with renamed volumes) and removes it at the end
(`--keep` leaves it running). It then ingests
`tests/integration/yaml_source/resources` through `datahub-rest` in its
default mode (`ASYNC_BATCH`, the one recipes get; the output prints the mode
used) and reads every accepted aspect back (`scripts/version_check.py`).
That covers the Deferred aspects through an asynchronous sink: the fixture's
logical layer has column `logicalParent` (#200), and it defines and assigns
structured properties (#218). Count about ten minutes. Don't run
`datahub docker quickstart --version …` by hand for this: the quickstart
compose hard-codes its volume names (`datahub_*`), so a server of another
version would start on your local instance's data.

It exits 0 only if all of these hold:

- the ingestion report has no failure and no warning, source or sink;
- every aspect read back still contains what was sent. The server may add
  values, never drop or change them, except an empty list it leaves out. Timeseries aspects are compared by
  their latest value, and a `PATCH` by the state it produces. Async writes
  may land after the run: what doesn't match yet is read again every 2 s,
  for at most 120 s;
- the receipt command (`python -m datahub_yaml_source.verify`), run on the same
  source and sink, exits with 0.

The baseline is the MCPs the server accepted during the run, recorded from
the sink's write callbacks, so there is no reference file to regenerate. An
empty baseline, or one shorter than what the sink wrote, fails the check.
The only tolerated deviations are the skips the Minimum server version table
(`src/datahub_yaml_source/minimum_server_version.py`) predicts for that
server.

### Inspecting a server by hand

```bash
scripts/datahub-local.sh 1.8.0 up            # empty server, UI on :9002
scripts/datahub-local.sh 1.8.0 down          # stop, data kept
scripts/datahub-local.sh 1.8.0 down --purge  # remove, volumes included
```

This uses the same isolation as the Version check, under the compose project
`dhys-local-<version>`, one version at a time. `--project
dhys-verify-<version>` reaches a server left by
`verify-datahub-version.sh --keep`.

### Widening the supported DataHub range

A new server minor (1.8, then 1.9…) enters the range only through a widening
PR, reviewed by hand, that passed the Version check. Client bumps are not
concerned (see "Changing the client requirement" below).

1. In the widening PR, raise the cap of `_SUPPORTED_SERVERS` in
   `src/datahub_yaml_source/server_version.py` to the next minor, e.g.
   `>=1.7,<1.12` to admit 1.11. The range always ends at the last verified
   minor: the cap is the first minor not verified yet. Update the range in
   `README.md` and `docs/sources/yaml/yaml.md`.
2. Run the Version check against the new server:
   `scripts/verify-datahub-version.sh 1.8.0`.
3. Read the result:
   - **Exit 0**: the server keeps everything this source emits.
   - **Report failure or warning**: the server rejects something. This is
     an incompatibility to fix.
   - **Read-back difference**: the server dropped or changed something it
     was sent. Either adapt the code to the incompatibility you observed, or
     leave the minor out of the range. There is no exception list.
   - **Receipt command not exiting with 0**: its own output, just above the
     result, says why. If the read-back found nothing, look at what the command
     expects before blaming the server.
4. Tick "Version check passed on X.Y" in the PR template.

A server minor may enter the range before an `acryl-datahub` client of that
minor exists (1.10 did): run the Version check with the client in the lock.

Dropping a server minor means raising the floor of `_SUPPORTED_SERVERS`. That
is a **breaking change**: mark the commit `!` with a `BREAKING CHANGE:` footer.

### Changing the client requirement

The `acryl-datahub` requirement never changes which servers are supported. A new
cap or floor in `pyproject.toml` goes in its own `feat` or `fix` commit, so that
users get a release (ADR-0011), even when Dependabot opened the PR.

- **Patch bumps** (`1.9.0.x → 1.9.0.y`): Dependabot classifies them
  `semver-patch`, so they stay auto-merged without a Version check, as long
  as the requirement in `pyproject.toml` doesn't change.
- **A new client minor**: review it by hand and merge it on green
  `test (highest, …)` legs, raising the requirement's cap if needed. It needs
  no new Version check. Dependabot may deliver it in the `prod-minor` group,
  which is not auto-merged when it holds a direct production dependency.
- **A higher floor**: first run the Version check with that client against
  the supported server minors older than it. Then raise the floor and run
  `uv lock`. Say in the release notes which client is now required, and that
  the supported servers don't change.

Two kinds of break can come with a widening, or with a client bump:

- **Client-side**: the still-experimental `datahub.sdk.*` surface changes.
  The `test (highest, …)` CI legs catch it. Absorb it in the builders.
- **Server-side**: the new server rejects or loses an aspect. Only the
  Version check catches it.

If absorbing a client break forces dropping the old API, raise the floor of
the client requirement as above.

The **Minimum server version** table
(`src/datahub_yaml_source/minimum_server_version.py`) changes in the PR that
introduces a kind or aspect needing a newer server than the range floor,
not in a widening PR. A widening PR touches it only if the Version check
shows an existing aspect missing on the new minor. A field is never gated:
it enters once every supported minor keeps it.

## Code style

- No SQL parsing, no live connection: this source's entire job is translating
  declarative YAML into DataHub metadata. Keep new code consistent with that
  scope. The only exceptions are the start-up checks (credentials, server
  version), the read-then-repair step of release runs
  ([ADR-0008](docs/adr/0008-release-runs-read-the-server.md)) and the Commit
  wait before Deferred aspects
  ([ADR-0009](docs/adr/0009-schema-wait-before-logical-parents.md)); any other
  use of the graph needs its own ADR. The receipt command
  ([ADR-0010](docs/adr/0010-closed-input-contract-and-gms-receipt.md)) isn't part of a run: it
  only reads the server, after one.
- Dependencies point inward: the core (models, builders, `compiling`) imports no adapter, no
  server client and no network library. See
  [ADR-0012](docs/adr/0012-hexagonal-architecture.md) for the place of each module.
  `tests/unit/test_architecture.py` checks it: a new module must be added to both.
- Prefer DataHub's SDK V2 (`datahub.sdk.*`) where a wrapper exists for the
  entity type; fall back to `MetadataChangeProposalWrapper` otherwise. Never
  use the legacy MCE API.
- A malformed or unresolvable document (a *Document problem*, see
  `CONTEXT.md`) should produce a warning on the ingestion report and be
  skipped, not crash the whole run, when `fail_on_unresolved_reference` is
  false. By default, the run fails before writing anything (see the guide's *Strict
  mode*). Every Document problem goes through a `YamlSourceReport` method that
  records it, and doesn't fail the run itself:
  `YamlSource._fail_strict_run` alone decides that a strict run fails on them. What loading
  finds is a value declared in `loading_findings.py`, and only
  `YamlSourceReport.record_loading_finding` turns it into a report message.
- An unusable *Path entry* (see `CONTEXT.md`) isn't a Document problem: it is a
  failure on the report, and a strict run, the default, fails before writing anything.
  Otherwise, the other entries are still emitted.

### Lint, format, and types

Ruff and mypy are installed by the `dev` dependency group. Before pushing,
run the same checks CI runs (the `lint`/`typecheck` jobs in
`.github/workflows/ci.yml`, contract in `docs/specs/spec-process-cicd-ci.md`):

```bash
uv run ruff check .            # lint (blocking in CI)
uv run ruff format --check .   # formatting (blocking in CI); drop --check to apply
uv run mypy                    # type check over src/ (blocking in CI)
```

Optional [pre-commit](https://pre-commit.com) hooks run Ruff and a few basic
file checks on the files you commit. CI doesn't run them. To install them:

```bash
uv tool install pre-commit
pre-commit install
```

`ruff check --fix .` auto-fixes most lint findings. `ruff` config
(`[tool.ruff]`, line length 100, target `py311`, `select` includes `ANN`/`PL`
scoped to `src/` via `per-file-ignores`) and `mypy` config (`[tool.mypy]`,
`src/` only, `strict = true`) both live in `pyproject.toml`. The mypy
baseline is zero — `mypy` must exit clean before a PR can merge. Fix a new error
with a real annotation/guard; a `# type: ignore[<code>]` (mypy) or
`# noqa: <code>` (ruff) is a last resort and needs a one-line reason.

## Submitting changes

The rules on CI, commits, dependencies, security and releases are in the
[CI/CD, security and quality standard](docs/standards/ci-cd-security-quality.md).
Justify any deviation from it in an ADR or a spec.

1. Open an issue or discussion first for anything beyond a small fix, so the
   approach can be agreed before you invest time in it.
2. Keep pull requests focused — one logical change per PR.
3. Make sure `uv run pytest tests/unit tests/integration` passes and that generated
   docs/schema are committed alongside any model change.
4. Describe *why* the change is needed, not just what it does — the commit
   message and PR description should stand on their own.
5. Use a [Conventional Commit](https://www.conventionalcommits.org/) message
   (`type: subject` or `type(scope): subject`, e.g. `fix: handle empty
   containers`) for every commit. `commit-policy.yml` checks each one in CI
   (`commitlint`, a required check on `main`)
   (`docs/specs/spec-process-cicd-commit-policy.md`); `commitlint.config.mjs`
   configures the accepted types: `@commitlint/config-conventional`'s
   standard list (`build`, `chore`, `ci`, `docs`, `feat`, `fix`, `perf`,
   `refactor`, `revert`, `style`, `test`) plus `deps`, reserved for
   Dependabot's production dependency bumps. The PR title is not checked: it
   never reaches `main`'s history (next point).

   The type also decides whether users get a release
   ([ADR-0011](docs/adr/0011-release-only-when-the-package-changes.md)):
   only `feat`, `fix`, `perf`, `revert` and breaking changes (`!`) trigger
   one. Use them for any change to what the published package does or
   requires. A change to the range of a runtime dependency or an extra in
   `pyproject.toml` is a `feat` or a `fix`; a change to the `dev` group or to
   `uv.lock` alone is not. Dependabot always writes `deps` or `build`, so its
   PRs that change such a range are never auto-merged: rewrite the commit as
   `fix` or `feat` before merging.
6. Keep the branch history clean. `main` only accepts **rebase merge** (no
   merge commit, no squash; linear history required — ADR-0005): every
   branch commit lands on `main` as-is and release-please reads each one to
   compute the version and the changelog. Tidy the branch (interactive
   rebase) before opening the PR so every commit is atomic and its message
   exact, and catch up with `main` by rebasing ("Update with rebase"), not
   by merging `main` into the branch.
7. Sign off every commit (`git commit -s`, or `-S` combined with GPG
   signing) with a `Signed-off-by:` trailer — the `dco` job checks for it
   (a required check on `main`, so a PR with an unsigned commit cannot merge). Uses your `git config user.name`/`user.email`
   automatically.

By contributing, you agree that your contributions will be licensed under the
project's [Apache License 2.0](LICENSE).
