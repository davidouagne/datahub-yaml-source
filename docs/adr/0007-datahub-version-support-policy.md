# DataHub version support policy

**Status**: accepted (2026-11-06)

Decided on the wayfinder map
[Support several DataHub server (GMS) versions in parallel](https://github.com/davidouagne/datahub-yaml-source/issues/129).
The decision tickets hold the detail. Adapted from the sibling exporter's
[ADR-0004](https://github.com/davidouagne/datahub-healthdcat-ap-exporter/blob/main/docs/adr/0004-support-versions-datahub.md),
whose mechanisms are kept by default. Every deviation is listed below with
its reason. Terms (**Supported DataHub version**, **Version check**,
**Minimum server version**) are defined in `CONTEXT.md`.

## Decisions

1. **The target is the server.** A Supported DataHub version is a GMS
   version. The initial aim was 1.7.x → 1.9.x, but the announced range only
   ever contains verified minors: the `acryl-datahub` requirement in
   `pyproject.toml`, which is the single source of the range (`<1.8` when
   accepted, `<1.10` since #168 and #169, `<1.11` since #232). A minor enters
   only through a widening PR, reviewed by hand, that passed the Version
   check.
   *Amendment (2026-12-24,
   [#257](https://github.com/davidouagne/datahub-yaml-source/issues/257))*:
   the range is no longer the `acryl-datahub` requirement. It is declared on
   its own in `src/datahub_yaml_source/server_version.py`, its single source.
   The source needed a client feature that only exists from 1.9.0.7, and
   raising the requirement would have announced servers 1.7 and 1.8 as
   unsupported although they still pass the Version check with that client.

2. **Comparison is per minor.** Only the server's `major.minor` is compared
   with the minors the specifier covers. The patch-level floor (`1.7.0.11`) is a
   **client SDK constraint, not a server promise**: GMS 1.7 reports `v1.7.0`
   or `v1.7.0.1`, and every server patch is in range.
   *Deviation*: the exporter's `>=1.7` floor never raised this.
   *Amendment (2026-12-24, #257)*: the declared range now has minors for
   bounds (`>=1.7,<1.11`), with no patch-level floor.

3. **Version check: local, never in CI.** `scripts/verify-datahub-version.sh
   <version> [--keep]` ingests the integration fixture
   (`tests/integration/yaml_source/resources`, every `kind:`) into an
   isolated Docker GMS through `datahub-rest` in its default mode
   (`ASYNC_BATCH`, amended 2026-12-21, see below). It passes when
   the report has 0 failures and 0 warnings **and** every emitted aspect,
   read back from GMS (timeseries by latest value, the `PATCH` by resulting
   state), still contains what was sent.
   *Deviation*: the baseline is the run's own emitted MCPs, with no per-minor
   reference file and no `--update-reference`. GMS rejects an unknown aspect
   on rest.li but silently trims unknown fields (and drops unknown aspects on
   OpenAPI v3), so a clean report alone proves nothing
   ([research](https://github.com/davidouagne/datahub-yaml-source/issues/131)).
   *Amendment (2026-12-21,
   [#204](https://github.com/davidouagne/datahub-yaml-source/issues/204))*:
   the check first ran in `mode: SYNC`, which hid
   [#200](https://github.com/davidouagne/datahub-yaml-source/issues/200):
   column-level `logicalParent` rejected with `422` when their schemas are
   still in an async batch, taking the whole batch down. It now runs the
   sink in its default mode, the one recipes use, on a fresh server, so the
   fixture's logical layer covers that case and the Commit wait
   ([ADR-0009](0009-schema-wait-before-logical-parents.md)) on every minor.
   *Amendment (2027-01-01,
   [#302](https://github.com/davidouagne/datahub-yaml-source/issues/302))*:
   the receipt command ([ADR-0010](0010-closed-input-contract-and-gms-receipt.md) §7),
   run on the same source and sink, must also exit with 0.

4. **Out of range: warn, don't block.** `YamlSource.__init__` reads
   `ctx.graph.server_config`, which is already fetched and cached. Out of
   range, unparsable, or DataHub Cloud → `report.warning`. No graph (`file`
   or `console` sink) → info log only. A recipe field `strict_version` (default
   `false`), set to `true`, turns every warning case, and the no-graph case,
   into an init failure.
   *Deviation*: a recipe field, since a source has no CLI flag like the
   exporter's `--strict-version`.
   *Amendment (2026-12-21,
   [#201](https://github.com/davidouagne/datahub-yaml-source/issues/201))*:
   `strict_version` also fails, before the first write, a run that sends
   column-level `logicalParent` through a sink that may reorder writes
   (`datahub-rest` not in `SYNC`, or `datahub-kafka`): the server would
   reject them with `422`, along with their whole batch
   ([#200](https://github.com/davidouagne/datahub-yaml-source/issues/200)).
   Since the Commit wait ([ADR-0009](0009-schema-wait-before-logical-parents.md),
   [#203](https://github.com/davidouagne/datahub-yaml-source/issues/203),
   [#218](https://github.com/davidouagne/datahub-yaml-source/issues/218)), only
   when no wait takes place: no graph, or `commit_wait_seconds: 0`; and it
   covers assignments of structured properties the run also defines.
   Without `strict_version` it is a warning. A dry run or a preview writes
   nothing, so it only warns. The option keeps its name: it now refuses at
   start-up any run the target server is known to reject, not only an
   unverified server version.
   *Amendment (2026-12-24,
   [#255](https://github.com/davidouagne/datahub-yaml-source/issues/255))*:
   a preview does write: it sends its first work units to the sink. Only a dry
   run is limited to a warning; a preview fails where a normal run would.

5. **Narrow preventive branching.** Every kind works on every supported
   server at or above its Minimum server version. That minimum is the range
   floor for all current kinds. Only a new kind or aspect may declare a
   higher one, in the PR that introduces it. One static table, *entity type
   / aspect name → minimum minor*, is applied by a single filter over emitted
   MCPs. On an older server the matching MCPs are skipped, with one
   aggregated warning per kind/aspect. When the version is unknowable,
   everything is emitted. The Version check excludes exactly those table-derived
   skips. No other exception list exists: a minor that breaks a kind gets an
   adaptation after the break is observed, or stays out of the range. Fields
   are never gated: a new field enters only when every supported minor keeps
   it.
   *Deviation*: the exporter allows no preventive branching. An emitter must
   be able to ship a recent kind without dropping older minors; a reader
   never faces that.

6. **CI covers the client surface.** The test job runs four legs:
   `highest` on Python 3.11, 3.12 and 3.13 from the lock (coverage, Codecov), and
   `lowest` (`--resolution lowest-direct`, outside the lock, `uv run
   --no-sync`) on 3.11 without coverage. The golden file must match at the
   floor, otherwise the floor is wrong and gets raised. `ci-status` already
   covers every leg, so the ruleset doesn't change.
   *Amendment (2026-12-21,
   [#233](https://github.com/davidouagne/datahub-yaml-source/issues/233))*:
   Python 3.13 added as one more `highest` leg (three legs before).
   `lowest` stays on the 3.11 floor alone. The tooling jobs (lint,
   typecheck, audit, release) run on 3.13; `build` stays on 3.11.
   *Amendment (2026-12-24, #257)*: raising the client floor no longer
   changes the server range.
   *Amendment (2026-12-27, #309)*: `lowest` also runs with coverage, at the
   same floor as the other legs. Only `highest` on 3.13 uploads to Codecov.

7. **Widening.** `CONTRIBUTING.md` documents the procedure, and the PR
   template carries "Version check passed on X.Y". Patches (`1.7.0.x`) stay
   auto-merged without a Version check. A client-side `datahub.sdk.*` break
   is caught by the `highest` leg, a server-side one by the Version check.
   Raising the floor past the previous minor drops server minors, so it is a
   breaking change (`!` + `BREAKING CHANGE:`).
   *Amendment (2026-12-21,
   [#232](https://github.com/davidouagne/datahub-yaml-source/issues/232))*:
   a server minor may enter the range before an `acryl-datahub` client of
   that minor exists, since the target is the server (§1). It is verified
   with the client in the lock. DataHub 1.10 is the first case: its release
   notes pair it with client 1.9.0.3, and it passed the Version check with
   1.9.0.6. When the 1.10 client is published, its Dependabot PR
   (`semver-minor`, not auto-merged) is a dependency bump reviewed by hand:
   it needs green `highest` legs but no new Version check, since the server
   range doesn't change.
   *Amendment (2026-12-24, #257)*: a widening raises the cap of the declared
   server range (§1), not the `acryl-datahub` requirement. Raising the client
   floor no longer drops server minors; only raising the floor of the server
   range does. A client floor moves only to a client that passed the Version
   check against the supported minors older than itself: 1.9.0.7 did on
   2026-12-23, against 1.7.0 (server `v1.7.0.1`) and 1.8.0. The client cap moves by hand, on green `highest`
   legs.
   *Amendment (2026-12-27,
   [#314](https://github.com/davidouagne/datahub-yaml-source/issues/314))*:
   the client floor is back to 1.7.0.11. The feature that required 1.9.0.7
   was reverted upstream in 1.9.0.8, and the source no longer uses it. No
   supported server minor is older than that client, so it needed no Version
   check. The server range stays declared on its own (§1).

8. **Tooling.** The exporter's `scripts/lib/datahub-isolation.sh` and
   `datahub-local.sh` are copied and adapted, with their source cited.
   Compose projects are named `dhys-verify-<version>` and
   `dhys-local-<version>`. No library is shared across the two repos.

## Considered options

- **Ceiling at the target (`<1.10` or `<2`)**: would announce minors never
  verified.
- **Docker integration workflow in CI**: about 10 minutes of quickstart per
  minor, for rare minor bumps that already get human review.
- **Clean ingest report as the whole Version check**: blind to silently
  trimmed fields and dropped aspects.
- **Per-minor committed read-back reference** (exporter style): would freeze
  server-added values that are not part of the promise.
- **No preventive branching at all** (exporter style): a new kind would
  force dropping older minors or waiting for the floor to catch up.
- **A hand-written exception list in the Version check**: would announce as
  supported a minor that loses what we emit.

## Consequences

- No breaking change today: the range is unchanged, and `strict_version` is
  additive.
- `packaging` becomes an explicit dependency (it is only transitive
  today), since the range is parsed from installed package metadata (since
  #257, it is declared in the code as a `SpecifierSet`).
- `docs/sources/yaml/yaml.md`'s "Target GMS compatibility" becomes
  "Supported DataHub versions". The "older GMS" caveats, now simply out of
  range, go, and `_PLANNING.md`'s matching Known Limitations and open
  questions 2–3 are realigned. `schemaField` UI surfacing stays a deployment
  note, not a version matter.
- Widening depends on the Version check, not on a client of the same minor
  (§7, amended 2026-12-21; this policy first made 1.8 wait for a non-yanked
  `acryl-datahub` 1.8 client). 1.8 and 1.9 entered the range on 2026-11-23
  (#168, #169), 1.10 on 2026-12-21, before its client (#232).
