# Release only when the published package changes

**Status**: accepted (2026-12-27). Supersedes [ADR-0004](0004-forced-release-with-visible-infra-changelog.md).

## Context

release-please opens a release PR as soon as one unreleased commit has a visible changelog section.
[ADR-0004](0004-forced-release-with-visible-infra-changelog.md) made `docs`, `build`, `ci` and `chore`
visible to get a fuller changelog, and `deps` was added later. A side effect was that each of these
types alone triggered a release: 12 of the first 28 releases contain nothing else, `v0.2.0` included,
which was forced on purpose. Users got a new version, and the maintainer an approval to give, for a
package that behaves the same.

## Decision

A release exists for the users of the package.

- Only `feat`, `fix`, `perf` and `revert` have a visible section in `release-please-config.json`. They
  trigger a release and appear in the changelog.
- `docs`, `deps`, `build`, `ci`, `chore`, `refactor`, `style` and `test` are hidden. They neither
  trigger a release nor appear in the changelog.
- A breaking change (`!` or a `BREAKING CHANGE` footer) triggers a release and appears, whatever its
  type.
- A change to the range of a runtime dependency or an extra in `pyproject.toml` changes what users can
  install, so it is a `feat` or a `fix`. A change to the `dev` group or to `uv.lock` alone is not:
  neither is in the wheel.
- For an exceptional release, a commit with a `Release-As: X.Y.Z` footer still forces one, even if its
  type is hidden. That commit then appears in the changelog.

## Considered options

- **Keep the sections visible and leave the release PR open** until it holds a user-facing change:
  rejected. The decision would be made by hand each time, and the PR would announce a version that
  should not exist.
- **Keep `deps` visible**, to date the DataHub version each release was tested against: rejected.
  Dependabot's production bumps have only touched `uv.lock` so far, so users install the same package.
  CI tests every bump on `main` anyway.

## Consequences

- The changelog no longer lists maintenance work. The Git history does.
- A README fix reaches the PyPI page only with the next release.
- The commit type now decides whether users get a change: a `refactor` or a `build` that alters the
  package's behaviour must be committed as `fix` or `feat`.
- Releases published before this decision keep their changelog entries.
