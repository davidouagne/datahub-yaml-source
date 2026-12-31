# AGENTS.md

`datahub-yaml-source` is a standalone DataHub ingestion source plugin: it
reads a directory tree of declarative YAML ("metadata as code") and emits
the DataHub entities they describe. No SQL parsing, no live connection —
translation only, except the start-up checks, the read-then-repair step
of release runs ([ADR-0008](docs/adr/0008-release-runs-read-the-server.md)) and
the Commit wait before Deferred aspects ([ADR-0009](docs/adr/0009-schema-wait-before-logical-parents.md)).
The receipt command (`verify.py`, [ADR-0010](docs/adr/0010-closed-input-contract-and-gms-receipt.md))
reads the server too, but after a run, not as part of it. See [README.md](README.md) for install/usage and
[_PLANNING.md](_PLANNING.md) for why the connector is shaped the way it is
(SDK V2 vs. raw MCP per kind, the cross-cutting `Has*` mixin architecture,
emission ordering, reference-resolution strategy).

Full dev workflow — setup, running tests, regenerating docs, adding a new
`kind:`, code style, submitting changes — lives in
[CONTRIBUTING.md](CONTRIBUTING.md). Read it before making a change; it is
written for exactly this purpose and this file does not repeat it.

## The one rule that bites silently

Editing `src/datahub_yaml_source/models.py` and stopping there leaves the
repo in a broken state that only shows up in CI, not locally at a glance:
`docs/sources/yaml/reference.md` and the JSON Schema are generated from it.
After any model change, always run:

```bash
uv run python scripts/generate_json_schema.py
uv run python scripts/generate_markdown_docs.py
```

and commit the regenerated files alongside the model change.
`tests/unit/test_json_schema_generation.py` /
`test_markdown_docs_generation.py` fail on drift, so treat a failure there
as "you forgot to regenerate," not as a bug to work around.

## CI/CD, security and quality

Before changing a workflow, `.github/dependabot.yml`, the release
configuration or a repo setting, read
[docs/standards/ci-cd-security-quality.md](docs/standards/ci-cd-security-quality.md).
Justify any deviation from it in an ADR or a spec.

## Agent skills

### Issue tracker

Issues live in GitHub Issues on `davidouagne/datahub-yaml-source`. See `docs/agents/issue-tracker.md`.

### Triage labels

Default canonical label vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`), all matching their tracker labels 1:1. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context layout (root `CONTEXT.md` + `docs/adr/`, created lazily as needed). See `docs/agents/domain.md`.

## Before trusting a secondhand algorithm description

If asked to reproduce an external/legacy system's ID or hashing scheme (e.g.
a pasted snippet claiming to describe it), don't implement it on faith — the
existing `container_key()` docstring in `src/datahub_yaml_source/urns.py` is
a worked example of a pasted snippet contradicting real production output.
Verify against a real, confirmed output value before trusting the
description, and say so explicitly if no such value is available yet.
