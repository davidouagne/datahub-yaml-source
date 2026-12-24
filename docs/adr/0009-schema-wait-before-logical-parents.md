# Runs wait for their schemas before emitting logical parents

**Status**: accepted (2026-12-21)

Decided on [#203](https://github.com/davidouagne/datahub-yaml-source/issues/203),
part of [#200](https://github.com/davidouagne/datahub-yaml-source/issues/200).
The term **Schema wait** is defined in `CONTEXT.md`.

> **Amended 2026-12-21
> ([#218](https://github.com/davidouagne/datahub-yaml-source/issues/218))**:
> the wait now also covers structured property assignments, under new names:
> **Commit wait** for the wait, **Deferred aspect** for what it holds back
> (`CONTEXT.md`). See *Amendment* at the end; the text above it keeps the
> original wording.

> **Amended 2026-12-24
> ([#255](https://github.com/davidouagne/datahub-yaml-source/issues/255))**:
> a preview writes its first work units, so it is no longer treated like a dry
> run: it has a wait, and `strict_version` fails it, in the same cases as a
> normal run. Only a dry run never waits.

## Context

GMS validates a column-level `logicalParent` against the persisted
`schemaMetadata` of both datasets: a field path it can't find yet fails the
write with `422`. With the default `datahub-rest` sink (`ASYNC_BATCH`), the
schemas emitted earlier in the run may still be in a pending batch, or in
flight, when the link reaches the server. A `422` rejects the whole
`ingestProposalBatch` call, so `status`, `domains`, `schemaMetadata` and
everything else batched with the link are lost too. Measured on 1.7.0
(production) and 1.10.0 (fresh server); `mode: SYNC` avoids it.

The source already emits each schema before the links that depend on it.
The order is right; the delivery is not. A source can't flush its sink, so
translation alone can't avoid the failure: it has to ask the server.

ADR-0008 allows the graph only for the start-up checks and the release
run's read-then-repair step; any other use needs its own ADR.

## Decision

1. **Every `logicalParent` work unit is emitted last.** Dataset- and
   column-level links are set aside while datasets are built, then yielded
   after every other work unit of the run.
2. **A Schema wait comes before them, only when the run's writes reach the
   server out of order:** the run has a graph, is neither a dry run nor a
   preview, and its sink is asynchronous (`datahub-rest` in `ASYNC` or
   `ASYNC_BATCH`, or `datahub-kafka`). Otherwise (`mode: SYNC`, file or
   console sink, no graph) the links are emitted last with no wait. Release
   runs, always in `mode: SYNC`, never wait.
3. **What is waited for:** for each column link, the child's and the
   parent's persisted `schemaMetadata` must contain the two field paths
   involved. Fields are checked, not the aspect's presence: on an update the
   old schema is already there without the new column. Only the schemas this
   run emits are waited for; a link to a dataset the run doesn't declare is
   emitted without waiting.
4. **How:** one `schemaMetadata` read (REST) per dataset not yet confirmed,
   every 2 s, until all are confirmed or `logical_parent_wait_seconds`
   (default 120, well past the 30 s `ASYNC_BATCH` may hold a partial batch)
   runs out. `0` turns the wait off; the links are still emitted last.
5. **Nothing blocks the run.** On timeout, or on a failed read (network,
   5xx, 401/403), the wait stops, one warning names the datasets not
   confirmed (or the failure), and the links are emitted anyway. Since they
   come last, a `422` can then only take other links down with it.
6. **Read only.** The wait writes nothing outside the sink.
7. **The scope rule becomes**: no live connection, except the start-up
   checks, the read-then-repair step of release runs (ADR-0008) and this
   Schema wait. Any other use of the graph needs its own ADR.

## Considered options

- **Require `mode: SYNC` whenever a run has column links**: correct, but
  slower for every run and a trap for every existing recipe. Kept as the
  fallback a warning recommends when no wait takes place (#201).
- **Emit links last without waiting**: removes the file-order dependency
  only; batches in flight still lose the race.
- **Write links through the graph instead of the sink**: bypasses the sink
  report and writes during `--dry-run`. Refused.
- **Wait after each write** (refused by ADR-0008 for release runs): here
  the wait happens once per run, bounded by a timeout.
- **One GraphQL `entities(urns)` read per poll**: fewer calls, but needs a
  token that can run GraphQL, which `check_credentials: false` exists to
  avoid. REST reads are what ADR-0008 already uses.

## Consequences

- A run with column links and an asynchronous sink may take up to about
  30 s longer (the batch interval), at most `logical_parent_wait_seconds`.
  Measured on a fresh 1.7.0 server with the default sink: 32.5 s.
- The links are set aside, and the wait runs, in the source's **last** work
  unit processor, after DataHub's own. Those may hold work units back (browse
  paths group them by URN and keep the last entity's until another one comes):
  a wait started earlier, in the source's own stream, waited for a schema still
  held there, and timed out on every run (#203).
- The wait can't help when the batch carrying a schema is rejected for another
  reason, such as a structured property assignment whose definition isn't
  committed yet (#218).
- A run's success now depends on the server catching up within the
  timeout; past it, the old failure can come back, limited to links.
- The report shows the time waited, the datasets confirmed and those not
  visible at timeout.
- The async-sink warning of #201 only fires when the wait doesn't take
  place (`logical_parent_wait_seconds: 0` or no graph).
- File and console sinks, dry runs and previews read nothing beyond
  start-up.

## Amendment (2026-12-21, [#218](https://github.com/davidouagne/datahub-yaml-source/issues/218))

**Context.** After #203, the full integration fixture still failed on a fresh
GMS 1.7.0.1 with the default sink (`ASYNC_BATCH`). Every failed write was
captured: 203 writes lost, from 3 rejections, with two causes only.
Structured property assignments (on a data product, a dataset, a container)
were rejected because their definitions weren't committed yet. The column
links were rejected next, as a consequence: their schemas had gone down with
those batches, so the wait timed out. No other GMS validation was involved.

**Decision.**

1. **Deferred aspects**: `logicalParent` and `structuredProperties`, the
   aspects GMS validates against other committed entities. Every work unit
   carrying one is set aside in the last work unit processor, whatever its
   entity (columns included), and emitted after all others, in this order:
   dataset links, column links, then assignments, each group in stream order.
2. **One Commit wait** replaces the Schema wait and covers both: for each
   column link, the columns on both sides (as before); for each assigned
   property this run defines, a readable `propertyDefinition`. A property
   defined elsewhere is not waited for. One timeout, one read of each pending
   entity per round.
3. **Same activation, same fallback**: the wait runs under the conditions of
   decision 2 above. When a real run of the recipe would not wait, one warning,
   "Deferred aspects through an asynchronous sink", lists the column links and
   the properties both defined and assigned in the run, and recommends
   `mode: SYNC`; under `strict_version`, a run that writes fails.
4. **Names**, all unreleased so renamed without aliases: option
   `commit_wait_seconds` (was `logical_parent_wait_seconds`, default 120,
   0 turns it off), report fields `commit_wait_seconds`,
   `commit_wait_confirmed`, `commit_wait_not_visible`, warnings "Commit wait
   timed out" and "Commit wait failed".

**Consequences.**

- A single assignment can no longer take its entity's schema or properties
  down with it: it travels apart, after the wait.
- With the default sink, the full fixture is expected to pass on a fresh
  server; this is the manual check of #218, and it unblocks #204.
- The scope rule of decision 7 covers the broadened wait: still read only,
  still one wait per run.

