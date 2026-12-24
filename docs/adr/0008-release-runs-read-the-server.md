# Release runs read the server before writing frozen versions

**Status**: accepted (2026-12-15)

Decided on [#209](https://github.com/davidouagne/datahub-yaml-source/issues/209).
Terms (**Release run**, **Current version**, **Frozen version**, **Settled
frozen version**, **Stuck frozen version**) are defined in `CONTEXT.md`.

> **Amended 2026-12-24
> ([#255](https://github.com/davidouagne/datahub-yaml-source/issues/255))**:
> a preview writes its first work units, so it is no longer treated like a dry
> run. It could stop between the writes of one dataset's versions, so a release
> run is refused at start-up in a preview, unless it is also a dry run. Where
> the text below names previews next to dry runs, only dry runs remain.

## Context

The source's scope rule says "no live connection — translation only"
(`AGENTS.md`, `CONTRIBUTING.md`). Until 0.8.0 the source used the run's graph
only at start-up: to check credentials and the server version
([ADR-0007](0007-datahub-version-support-policy.md)). It never read nor wrote
catalog data through it.

A release run writes three `versionProperties` per dataset: the current
version steps aside, the frozen version is written, the current version takes
the latest place back. The server sets each member's `isLatest`
asynchronously, after each write, and those writes can outrun it. Measured on
DataHub 1.7.0: running a release again (a retried CI job, the same tag twice)
left every frozen version with `isLatest` true, so search showed it next to
its current version. Such a stuck version never comes back, whatever is
written over it; only `unlinkAssetVersion`, which is synchronous, frees it.
Translation alone can't know a frozen version is stuck: it has to ask.

## Decision

1. **A release run writing to a server reads it, once per dataset, before
   writing that dataset's `versionProperties`.** Only when all hold: a
   `release_version` is set, the sink is `datahub-rest` (in `mode: SYNC`, as
   release runs already require), the run has a graph, and it is neither a
   dry run nor a preview.
2. **What the read decides:**
   - no frozen version yet: write, as on a release's first run;
   - a settled frozen version (`isLatest` false): its `versionProperties`
     are not written again;
   - a stuck frozen version (`isLatest` true or missing, so shown by search):
     repaired, that is unlinked from its version set, then written like a new
     one. The unlink reuses the version set the read returned: no second
     read.
3. **The one write outside the sink is `unlinkAssetVersion`.** It repairs a
   state the sink's writes can't. Nothing else is written through the graph.
4. **A server failure is a warning, not a crash.** A failed read or unlink is
   one warning on the report, naming the frozen version, and its versions are
   written anyway, as before 0.8.1. The report counts settled and repaired
   frozen versions as they happen, so a run that stops halfway still shows
   them.
5. **The scope rule becomes**: no live connection, except the start-up checks
   and this read-then-repair step of release runs. Any other use of the graph
   needs its own ADR.

## Considered options

- **Wait for the server after each write** (poll `isLatest` until it is
  set): correct in every run measured, but over ten minutes for the 21
  datasets of the MEDA catalog. Refused.
- **Write blindly and trust the order** (0.8.0): wrong in 5 runs out of 6
  when a release runs again.
- **Hide stuck frozen versions with `status.removed`**: also removes them
  from the dataset's Versions panel, which is how frozen versions are
  reached.
- **Repair outside the source** (a script run after a release): leaves the
  catalog wrong between the two steps, and every deployment must remember to
  run it.

## Consequences

- A release run to a server costs one read per dataset, plus one unlink per
  stuck frozen version: 30 to 61 s for the MEDA catalog on 1.7.0, against
  16 s for a normal run (measured before the unlink stopped reading again).
- The unlink sends the `unlinkAssetVersion` mutation itself rather than the
  SDK's `unlink_asset_from_version_set`, which reads `versionProperties`
  again first. If the SDK's mutation changes, ours must follow.
- A release run's result now depends on the server's state, not only on the
  files: running a release again skips settled frozen versions instead of
  writing them again.
- The first run of a tag is not covered by the read: its frozen versions are
  absent, so written blindly. Measured correct so far; guaranteeing it would
  need a wait per batch, not decided.
- The current version's own `isLatest` is not checked. A settled frozen
  version skips the current version's writes too.
- File and console sinks, dry runs and previews behave as before: no graph
  use beyond start-up.
