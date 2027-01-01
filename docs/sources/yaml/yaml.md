# YAML Metadata Source

## Overview

Reads a directory tree of declarative YAML "metadata as code" files and emits the
DataHub entities they describe. This is not a connector for one external system —
it's a generic authoring format, closest in spirit to DataHub's built-in
`datahub-business-glossary` and `datahub-lineage-file` sources, generalized to
most of the DataHub entity model.

Every YAML document declares its own platform, environment, and (where relevant)
platform instance, so a single tree of files can describe entities spanning many
different source systems (e.g. `postgres`, `duckdb`, `dbt`, `s3`) without the
source itself connecting to any of them.

**Scope note**: through Phase 5B this was purely a *data* catalog format (datasets,
pipelines, BI assets, ML entities, the semantic layer). Phase 5C adds `REPOSITORY`,
`API`, `AGENT_SKILL`, `AI_AGENT`, and `SERVICE` — cataloging source-code repositories,
callable APIs, AI agents, and running services. This is a deliberate widening of the
connector's *subject matter* to a software/AI-agent catalog, not just its kind count:
these five entities describe software artifacts rather than data assets, and their
registry-permitted metadata is correspondingly thinner (e.g. `SERVICE` only accepts
`tags`/`owners`/`subTypes` among the cross-cutting aspects below).

## Capabilities

- Data platforms (registers custom platforms not built into DataHub)
- Tags, glossary terms/nodes (incl. related-term relationships), structured
  property definitions, domains (nestable via `parentDomain`)
- Containers (databases, schemas, ...), with automatic parent/child ordering
- Datasets: schema (columns, types, foreign keys), containers, tags, glossary
  terms, ownership, domains, applications, custom properties, logical parent
  (dataset- and column-level links to a logical model)
- **Cross-cutting metadata uniformly on every kind that DataHub's entity
  registry permits it for**: `owners`, `tags`, `glossaryTerms`, `domains`,
  `applications`, `links` (institutional memory), `deprecation`,
  `structuredProperties`, `subTypes`. Which of these a given `kind` accepts is
  listed in that kind's own section of [reference.md](reference.md) — an
  unrecognized or not-applicable field fails the run (or is reported as a warning
  with `fail_on_unresolved_reference: false`, see
  [Strict mode](#cross-references-and-dangling-references)), never silently
  dropped.
- Table-level and column-level lineage (`upstreamLineage`), fully hand-declared
  in the YAML — no SQL parsing is involved
- Column-level metadata: `tags`, `glossaryTerms`, `deprecation`, and
  `structuredProperties` on an individual `schema.fields[]` entry (e.g. tagging
  a single column as PII), emitted on that column's `schemaField` entity
- Charts and dashboards (BI-tool assets), linked to the datasets that feed
  them and to each other (a dashboard's charts, nested sub-dashboards)
- Saved/observed queries, with the dataset(s)/column(s) they read as subjects
- Data quality/operational incidents, optionally linked back to the
  `ASSERTION` that triggered them
- Knowledge-base documents (runbooks, FAQs, AI-context notes), authored
  natively or referencing an external system (e.g. Confluence)
- ML feature store metadata (feature tables, features, primary keys) and ML
  model versions/groups, including a full model card (intended use, ethical
  considerations, caveats, training/evaluation data, metrics, source code)
- Semantic-layer models (e.g. a dbt semantic model) and the business metrics
  defined against them, with AI-consumption hints (`aiContext`: synonyms,
  instructions, examples)
- **Software and AI-agent catalog** (`REPOSITORY`, `API`, `AGENT_SKILL`,
  `AI_AGENT`, `SERVICE`): source repositories, callable APIs, AI agents and
  their skills, and running services (including MCP servers) — see the note
  below, this is a genuine widening of the connector's subject matter beyond
  data assets
- Data products
- Pipelines (`DataFlow`/`DataJob`) with fine-grained lineage, job-to-job DAG
  edges (`inputDataJobs`), and optional parent containers
- Pipeline run history (`DataProcessInstance`, including incremental run events)
- Data quality assertions (freshness, volume, SQL, field-level, schema, custom)
- A small set of raw DataHub aspects that don't have their own `kind` (dataset
  profiles, usage statistics, operations, assertion/process-instance run events)

## Prerequisites

`*.yml` / `*.yaml` files in the format described below, provided via `path`
(a single location, or a list to combine several) in any of these ways:

- **Local directory** (default) — `path` points at an already-checked-out
  directory (e.g. a manually cloned git repository) on the filesystem where
  ingestion runs, scanned recursively. No network access or credentials are
  required.
- **`s3://bucket/prefix`** — listed recursively the same way a local
  directory is (paginated, arbitrarily deep). Requires the `s3` extra:
  `pip install datahub-yaml-source[s3]`, and `aws_connection` (same shape as
  other DataHub sources' AWS config — set it to `{}` to fall back to the
  default boto3 credential chain instead of explicit keys). See Mode C in
  [yaml_recipe.yml](yaml_recipe.yml).
- **`https://.../file.yml`** — unlike a local directory or an `s3://` prefix,
  an http(s) URL has no directory listing, so each entry must name a single
  file directly; since the format is multi-document YAML, one URL can still
  carry a whole catalog. A glob pattern in an http(s) URL is rejected with a
  clear error rather than silently matching nothing. `http_connection` is
  only needed for an authenticated endpoint (bearer token or basic auth) —
  omit it for a public URL. See Mode D in [yaml_recipe.yml](yaml_recipe.yml).
  Verified end-to-end against two real files from
  `https://raw.githubusercontent.com/aphp/datahub-sample/main/` (294
  workunits, 0 failures).
- **Automatic git clone** — set `git_info` and the source shallow-clones the
  repository itself into a temporary directory before scanning it; `path` then
  resolves relative to that checkout (default `"."`, or a subdirectory to
  scope the scan to a subtree) — `s3://`/`http(s)://` entries are not allowed
  in `path` together with `git_info`. Requires the `git` extra:
  `pip install datahub-yaml-source[git]`. `git_info` accepts the same shape as
  DataHub's `GitReference`/`GitInfo` (`datahub.configuration.git`), used the
  same way by the `lookml` and `odcs` sources — see `git_info` in
  [yaml_recipe.yml](yaml_recipe.yml) for fully-worked examples of both forms
  below.

  This source uses its own `git_info` type (`YamlGitInfo`, a subclass of
  DataHub's `GitInfo`) that fixes two `GitInfo.clone()` defaults which
  otherwise trip up a plain `repo: https://...` config:
  - **Public repo, no deploy key**: core's `GitInfo.clone()` always clones
    via `repo_ssh_locator`, which it derives as an SSH URL
    (`git@github.com:org/repo.git`) even when `repo` is a plain `https://`
    URL — with no deploy key, that SSH clone has no key to authenticate with
    and fails. `YamlGitInfo` instead derives an anonymous
    `https://.../repo.git` clone URL automatically whenever no
    `repo_ssh_locator`/`deploy_key`/`deploy_key_file` is set. Set
    `repo_ssh_locator` explicitly to override this — e.g. to force an
    ambient SSH key (agent or `~/.ssh`) instead of an HTTPS clone.
  - **Private repo**: set `deploy_key_file` or `deploy_key` to an SSH deploy
    key with read access; `repo_ssh_locator` is then inferred automatically
    as an SSH URL for GitHub/GitLab, same as core.
  - **Windows**: GitPython's `kill_after_timeout`, used internally to
    enforce the default 300s `clone_timeout`, is unconditionally unsupported
    on Windows and would otherwise make every clone fail outright
    (`'"kill_after_timeout" feature is not supported on Windows'`).
    `YamlGitInfo` disables `clone_timeout` automatically when running on
    Windows. Set `clone_timeout` explicitly to override this on any OS.

  Verified end-to-end against a real clone of
  `https://github.com/aphp/datahub-sample.git` on Windows, using only
  `git_info: {repo: https://github.com/aphp/datahub-sample, branch: main}` —
  no `repo_ssh_locator` or `clone_timeout` override (8 files, 1861
  workunits, 0 failures, in strict mode).

### Unusable entries

An entry of `path` that is missing, isn't a directory, can't be listed (S3 access
denied, for example), can't be fetched or has a glob in its URL is reported as a
failure, "Unusable path entry", with the entry and the cause. In
[strict mode](#cross-references-and-dangling-references), the default, the run stops there
and writes nothing. Otherwise, the other entries are still read and emitted, but the run
ends as failed, and stateful ingestion removes nothing.

An `s3://` prefix that matches no object at all is unusable too, as is an empty bucket:
S3 has no directories, so a typo looks just like an empty prefix. Any object is enough to
make it usable, even one that isn't read.

**Upgrading from 0.12 or earlier:** such a prefix used to be ignored, and now fails the
run. To keep one that is empty on purpose, put any object there. Creating the folder in the
S3 console does it: for `s3://bucket/meta/`, it adds an empty object named `meta/`.

A single file that can't be read inside a directory or an `s3://` prefix fails the run in
strict mode, the default, and is only a warning otherwise.

`datahub ingest --test-source-connection` reports the same problems, including a `path`
missing from the `git_info` checkout. It sends an HTTP `HEAD` to a URL, which a run never
does: a server that refuses `HEAD` fails the test but not the run.

### Entries without YAML files

A usable entry that holds no YAML file to read, or only [hidden ones](#hidden-files), gets
a "No YAML files found" warning naming it. The other entries are emitted as usual, in
strict mode too, and `--test-source-connection` doesn't report it.

With stateful ingestion on, check these warnings: the entities that an earlier run emitted
from this entry [may be removed as stale](#stale-entity-removal). If that isn't intended,
put the files back, and the next run emits their entities again.

### Hidden files

Below a scanned directory, git checkout or `s3://` prefix, files and directories
whose name starts with `.` are skipped, so that a repository can be scanned from its
root: `.github/workflows/`, `.gitlab-ci.yml`, `.venv/`... One `info` entry in the
report counts the YAML files left out. A URL is always read.

The rule never applies to the `path` entry itself. If a hidden directory holds
metadata, list it:

```yaml
path: ['.', '.metadata']
```

**Upgrading from 0.11 or earlier:** hidden directories used to be read. If yours
holds metadata, list it before upgrading: with stateful ingestion on, its entities
would otherwise be removed as stale.

Other YAML files that aren't metadata, such as `docker-compose.yml`, are reported as
documents that don't parse, so one of them is enough to fail a run in strict mode, the
default. List the metadata directories in `path` to leave them out. Without strict mode,
they would also hold back every removal with stateful ingestion on (see
[Stale entity removal](#stale-entity-removal)).

### Stale entity removal

With `stateful_ingestion` enabled and `remove_stale_metadata` on (its default), an
entity that the previous run emitted and this one doesn't is soft-deleted.

In strict mode, the default, a run with a Document problem fails and removes nothing. The
rest of this section is about `fail_on_unresolved_reference: false`.

A document that fails to parse or to build emits nothing, so its entity would look
removed. When a run has at least one such document, or a file it can't read, it
therefore **removes nothing**. A "Kept entities the source skipped from stale entity
removal" warning gives the number of entities kept and the reason, and the run doesn't
fail because of it. What was really removed from the files is soft-deleted by the next
run where every document parses and builds.

An entity or a column whose [structured properties are left out](#values-of-structured-properties)
is kept too, but it doesn't hold back the removal of the others.

An [unusable entry](#unusable-entries) removes nothing either, but that run fails.

In both modes, an entry that [no longer holds any YAML file](#entries-without-yaml-files)
doesn't hold removal back, since deleting its last file may be intended. A warning names it.

## Required Permissions

This source has no connection of its own, so there are no source-system
permissions to configure.

- Local directory mode: the DataHub ingestion process needs read access to the
  directory configured in `path`.
- Automatic git clone mode: the ingestion process needs outbound network
  access to the git host — over HTTPS (443) for a public repo (the default,
  no deploy key configured), or over SSH (22) for a private repo
  authenticated with a deploy key — and, for a private repository, an SSH
  deploy key with read access to that repository.
- `s3://` entries: the credentials in `aws_connection` (or the ambient boto3
  credential chain, if `aws_connection: {}`) need `s3:ListBucket` on the
  bucket and `s3:GetObject` on the scanned prefix.
- `http(s)://` entries: outbound network access to the host, and — for an
  authenticated endpoint — the bearer token or basic-auth credentials set in
  `http_connection`.

### DataHub credentials check

`GET /config`, the pipeline's own start-up probe, is public on many
deployments, so it passes with any token. Without another check, a wrong or
expired token would show up only at the sink's first write, as one
`401 Unauthorized` per work unit, and never under `datahub ingest --dry-run`,
which doesn't write.

So, when the run has a DataHub graph (`datahub-rest` sink, or a top-level
`datahub_api:` block), the source makes one authenticated GraphQL call (`me`)
at start-up, before anything is emitted, `--dry-run` included:

- **Token accepted**, or a server with metadata service authentication
  disabled: nothing changes.
- **Token rejected** (HTTP 401 or 403): the run stops with a single
  `ConfigurationError` naming the server and where the token comes from
  (`sink.config.token` or `datahub_api.token`). When the token isn't a JWT,
  the message adds that DataHub personal access tokens start with `eyJ`. The
  token itself is never logged, not even a prefix.
- **Network error or 5xx on that call**: one "DataHub credentials not
  checked" warning, and ingestion continues.
- **No graph** (e.g. a `file` or `console` sink): an info log only.

**Test connection** runs the same check when `DATAHUB_GMS_URL` is set (with
`DATAHUB_GMS_TOKEN`, as the UI's executor sets them), and reports the result
as a `DataHub credentials` capability. With no `DATAHUB_GMS_URL`, the check
is skipped.

Set `check_credentials: false` to skip it, for example when the ingestion
token can't run GraphQL queries. The check is about authentication only: a
valid token without write rights on some entities still fails at the sink.

### Supported DataHub versions

This source is verified against DataHub **server** (GMS) minors. The
supported range is every DataHub 1.7.x, 1.8.x, 1.9.x and 1.10.x server,
compared per minor. It only ever contains minors that passed the
maintainers' *Version check*: ingest the integration fixture into that
server, then read every aspect back
([`docs/adr/0007-datahub-version-support-policy.md`](https://github.com/davidouagne/datahub-yaml-source/blob/main/docs/adr/0007-datahub-version-support-policy.md)).
A newer minor joins it through the widening procedure in `CONTRIBUTING.md`.

The `acryl-datahub` package installed with this source is a **client** library
(1.7.0.11 or newer is required). Its version can be newer than the server's, and
it doesn't change which servers are supported.

At start-up the source reads the target server's version from the run's
DataHub graph (`datahub-rest` sink, or a top-level `datahub_api:` block):

- **In range**: nothing is reported.
- **Out of range**: a warning in the ingestion report names the server version
  and the supported range, and ingestion continues.
- **Version unreadable, or DataHub Cloud** (its own version line): a "not
  recognised" warning, and ingestion continues.
- **No graph** (e.g. a `file` or `console` sink): an info log only.

Set `strict_version: true` to turn each of these warnings, and the no-graph
case, into a start-up failure, before anything is emitted. It also fails a run
that sends column-level `logicalParent`, or assignments of structured properties
it also defines, through an asynchronous sink with no Commit wait, before the
first write (see [Logical models](#logical-models)).

**Minimum server version.** A kind or aspect added later may need a newer
server than the range floor. On an older supported server, those MCPs are not
emitted, and a warning per kind or aspect gives the number skipped and the
server version required. When the server version can't be known, everything
is emitted. Today every kind's minimum is the range floor, so nothing is ever
skipped.

**Fields not emitted yet.** A field is never filtered by server version.
A field enters only once every supported minor keeps it. Until then it is not
emitted, and a warning names it:

- `SERVICE.properties`: DataHub 1.7 servers have no custom properties on a
  service.

**Deployment note.** `schemaField`-level annotations (e.g. a column tagged
PII) are kept by the server, but whether they surface in the UI depends on
the deployment indexing `schemaField` entities, not on its version.

### Release runs: frozen dataset versions

Set `release_version` to an `X.Y.Z` version (typically a git tag without
its `v`) to make the run a release run:

```yaml
source:
  type: yaml
  config:
    path: input
    release_version: "1.4.0"
    current_version_label: current   # default
sink:
  type: datahub-rest
  config:
    server: http://localhost:8080
    mode: SYNC                       # required on a release run
```

Besides everything a normal run emits, every dataset declared in the
scanned files then gets a **frozen version**: the same aspects (timeseries
aspects such as profiles included, as they stand at the release), its columns'
included, under the URN of the same dataset named `<name>@1.4.0`. Inside
the frozen version, references to other datasets declared in the run
(`logicalParent`, lineage, foreign keys, column URNs) point at their frozen
versions of the same release; references to anything else (containers,
domains, datasets not declared in the run) are kept as they are. Only values
that are URNs are rewritten: a URN quoted in a description stays as written.

The dataset and its frozen versions share one version set, so DataHub's
UI lists them in the dataset's **Versions** panel. The dataset itself is
labelled `current_version_label` and stays the set's latest version:
search and container browsing, which only show a set's latest member, keep
showing it, and frozen versions are reached through that panel. Each
frozen version isn't touched by normal runs. Running the same release again
writes its frozen versions again: identical with the same files and the same
connector version, but a newer connector version may change how they look.

Writing to a server, a release run reads each frozen version's
`versionProperties` once before writing its versions, because the server sets
`isLatest` asynchronously and back-to-back writes can outrun it (issue #209,
ADR-0008): a settled frozen version (`isLatest: false`) keeps them as they
are, and a stuck one, which search shows (`isLatest` true or missing, e.g.
left by version 0.8.0), is repaired: unlinked from its version set, then
written again. The report counts
both (`release_versions_settled`, `release_versions_repaired`). A read or an
unlink the server fails is a warning, and the versions are written anyway. A
dry run (`--dry-run`) reads and unlinks nothing.

A release run is refused at start-up in a preview (`--preview`). A preview writes
its first work units, then stops: it could stop between the writes of one dataset's
versions, and leave search showing the frozen version. Use `--dry-run` instead.

- The version set's URN is derived from the dataset's URN, so a release run
  never looks a version set up on the server.
- The sink must keep the emission order: a `datahub-rest` sink in
  `mode: SYNC` (the default `ASYNC_BATCH` and `datahub-kafka` don't order
  writes across URNs), or a `file`/`console` sink. The run fails at start-up
  otherwise. During a release run, the dataset steps aside for the write of its frozen
  version, then takes the latest place back. That is what hides each frozen
  version from search (see `release.py`). For those few writes, search
  shows the frozen version instead of the dataset.
- Columns aren't versioned in DataHub, so every column of a frozen version
  that the run names (its schema's fields, lineage and logical-parent
  endpoints) is marked removed, including column entities the server or an
  action such as documentation propagation creates by itself: search only
  finds the current columns. They keep their aspects, so a frozen column
  still links to its frozen logical model element.
- A declared dataset that emits nothing has no frozen version: the run
  reports it in a "Release run: not frozen" warning.
- Only datasets are versioned.
- Not compatible with an enabled `stateful_ingestion`: the next normal run
  would soft-delete the frozen versions as stale.

### Checking what the server holds

A run without an error doesn't prove that the server kept everything: DataHub drops the
fields it doesn't know without a word, and the default sink writes asynchronously. Once the
ingestion is over, ask for a *receipt* with the same recipe:

```bash
python -m datahub_yaml_source.verify -c recipe.yml
```

The command compiles the files again, reads each aspect back from the server of the
`datahub-rest` sink, and gives it a verdict. It never writes to the server.

| Verdict | Meaning | What to do |
|---|---|---|
| `confirmed` | The server holds everything that was sent. It may hold more. | Nothing |
| `altered` | A value is missing or different. The output gives its path and, for a different value, the one sent and the one read. | Check that the [server's version](#supported-datahub-versions) is supported, then whether the UI or another source also writes this aspect |
| `missing` | The aspect wasn't there when the timeout ran out. | Read the sink's report in the output of the ingestion: the aspect was rejected, or is still being processed. In that case, run the command again |

Aspects that aren't confirmed yet are read again until 120 seconds have passed, or as many as
`--timeout` says. Each one is read at least twice when reading them all takes longer. The output lists every aspect that isn't confirmed, then counts them:

```text
altered  urn:li:tag:pii tagProperties
  /description: missing
240 confirmed, 1 altered, 0 missing
```

The exit code is 0 if every aspect is confirmed, 1 if at least one isn't, and 2 if the check
couldn't run, for example:

- the recipe has `transformers`, which change the aspects after the source, or a sink other
  than `datahub-rest`;
- the server can't be reached, or refuses the token;
- the recipe sets `strict_version`, and the [server's version](#supported-datahub-versions)
  isn't supported;
- a `path` entry [can't be used](#unusable-entries), or the files describe nothing;
- the recipe is [strict](#cross-references-and-dangling-references), the default, and the files
  have a Document problem. In any other recipe, the problems are counted, and what the run didn't
  emit because of them isn't checked.

**Run it right after the ingestion**, with the same version of `acryl-datahub` and of this
package, and the same files. If they have changed since, the difference shows as `altered` or
`missing`. With `git_info`, the branch may have moved: the output gives the commit checked.

Only what the files describe is checked:

- What DataHub adds during a run, such as browse paths, gets no verdict.
- An empty list that the server doesn't show is no difference: nothing is lost.
- What DataHub cuts from an aspect during the run is reported as `altered`. It keeps only the
  first of two columns with the same `fieldPath`, for example.
- Of several [events](#duplicate-events) for one entity and aspect, only the latest that the
  files describe is read back. The others are listed as `not checked`, and don't change the exit code.
- The `versionProperties` that a [release run](#release-runs-frozen-dataset-versions) writes are
  listed as `not checked`, and don't change the exit code. The other aspects of its frozen
  versions aren't checked either, and aren't listed.
- What the run skips because the [server's version](#supported-datahub-versions) is too old for it
  is listed as `skipped`, and doesn't change the exit code.

## Document Format

Every file may contain multiple YAML documents separated by `---`. Each document
is either:

- an **entity document**, identified by a `kind:` field, or
- a **raw aspect document**, identified by an `aspectName:` field (no `kind`)

### Editor autocomplete and validation (JSON Schema)

A [JSON Schema](schema/yaml-metadata.schema.json) describing every `kind` and
every raw aspect is generated directly from the Pydantic
models in `datahub_yaml_source/models.py` (`scripts/generate_json_schema.py`)
— it can't drift from what the connector actually accepts.

To get autocomplete, inline validation, and hover documentation while
authoring `*.yml` files in VS Code (via the
[YAML extension](https://marketplace.visualstudio.com/items?itemName=redhat.vscode-yaml))
or IntelliJ, add a modeline at the top of the file:

```yaml
# yaml-language-server: $schema=/path/to/datahub-yaml-source/docs/sources/yaml/schema/yaml-metadata.schema.json
kind: DATASET
platform: postgres
name: db.public.patient
```

(Use a relative path from the YAML file to the schema if both live in the same
repository checkout.)

Regenerate the schema after changing any model in `models.py`:

```bash
python scripts/generate_json_schema.py
```

A test (`test_checked_in_schema_is_up_to_date_with_models`) fails CI if the
checked-in schema and the models have drifted apart.

### Entity kinds

| `kind`                 | DataHub entity                       | Key fields                                                                             |
| ----------------------- | ------------------------------------- | ---------------------------------------------------------------------------------------- |
| `DATA_PLATFORM`         | Data platform                         | `name`, `displayName`, `type`, `logoUrl`, `datasetNameDelimiter`                        |
| `TAG`                   | Tag                                    | `name`, `description`                                                                    |
| `GLOSSARY_NODE`         | Glossary node                          | `id`, `name`, `definition`, `parentNode`                                                 |
| `GLOSSARY_TERM`         | Glossary term                          | `id`, `name`, `definition`, `parentNode`                                                 |
| `STRUCTURED_PROPERTY`   | Structured property definition         | `qualifiedName`, `valueType`, `cardinality`, `allowedValues`, `entityTypes`, `settings`, `version`  |
| `DOMAIN`                | Domain                                 | `id`, `name`, `description`                                                              |
| `APPLICATION`           | Application                            | `id`, `name`, `description`, `applicationLineage` (consumes/produces `API`/`DATASET`)     |
| `CONTAINER`             | Container (database/schema/...)        | `platform`, `database`, `schema`, `parentContainer`, `subTypes`, `owners`                |
| `DATASET`               | Dataset (table/view/...)               | `platform`, `name`, `schema` (fields + foreignKeys), `container`, `upstreamLineage`, `viewProperties`, `applications`, ... |
| `CHART`                 | Chart/visualization (BI tool)          | `platform`, `name`, `chartUrl`, `chartType`, `container`, `inputDatasets`                |
| `DASHBOARD`             | Dashboard (BI tool)                    | `platform`, `name`, `dashboardUrl`, `container`, `charts`, `dashboards`, `inputDatasets` |
| `QUERY`                 | Saved/observed query                   | `id`, `statement`, `language`, `source`, `subjects`                                      |
| `INCIDENT`              | Data quality/operational incident      | `id`, `type`, `entities`, `status`, `assignees`, `source`, `notes`                        |
| `DOCUMENT`              | Knowledge-base document                | `id`, `title`, `text`, `status`, `platform`+`externalUrl` (external docs), `parentDocument`, `relatedAssets`, `relatedDocuments` |
| `MLFEATURE`             | ML feature                             | `featureNamespace`, `name`, `dataType`, `sources`                                       |
| `MLPRIMARY_KEY`         | ML feature table primary key           | `featureNamespace`, `name`, `dataType`, `sources`                                       |
| `MLFEATURE_TABLE`       | ML feature table                       | `platform`, `name`, `mlFeatures`, `mlPrimaryKeys`                                       |
| `MLMODEL_GROUP`         | ML model group                         | `platform`, `name`, `container`                                                          |
| `MLMODEL`               | ML model version                       | `platform`, `name`, `modelGroup`, `mlFeatures`, `hyperParameters`, full model card       |
| `SEMANTIC_MODEL`        | Semantic-layer model (dbt/Looker/...)  | `platform`, `path`, `id`, `nativeDefinition`, `datasets`, `aiContext`                    |
| `METRIC`                | Business metric definition             | `platform`, `path`, `id`, `semanticModel`, `expression`, `derivedFrom`, `relatedMetrics`, `datasetUpstreams`, `aiContext` |
| `REPOSITORY`            | Source code repository                 | `id`, `name`, `defaultBranch`, `languages`, `license`, `source`, `forkOf`, `platform`+`instance` |
| `API`                   | Callable API (REST endpoint, ...)      | `id`, `name`, `sourceRepository`, `restApi`, `signature`, `platform`+`instance`          |
| `AGENT_SKILL`           | AI agent skill / capability bundle     | `id`, `name`, `instructions`, `requiredTools`, `sourceRepository`, `platform`+`instance` |
| `AI_AGENT`              | AI agent                               | `id`, `name`, `tagline`, `instructions`, `source`, `dependencies`, `displayProperties`, `platform`+`instance` |
| `SERVICE`               | Running service (incl. MCP servers)    | `id`, `displayName`, `lifecycle`, `apis`, `sourceRepository`, `mcpServer`, `definition`, `platform`+`instance` |
| `DATA_PRODUCT`          | Data product                           | `id`, `name`, `domains`, `assets`, `structuredProperties`                                |
| `DATA_FLOW`             | Pipeline                               | `orchestrator`, `flowId`, `cluster`, `name`                                              |
| `DATA_JOB`              | Pipeline task                          | `jobId`, `dataFlow`, `inputDatasets`, `outputDatasets`, `fineGrainedLineages`             |
| `DATA_PROCESS_INSTANCE` | Pipeline run                           | `id`, `parentTemplate`, `inputs`, `outputs`, `runEvents`                                  |
| `ASSERTION`             | Data quality assertion                 | `id`, `assertion` (discriminated by `assertion.type`: `FRESHNESS` / `VOLUME` / `SQL` / `FIELD` / `DATA_SCHEMA` / `CUSTOM`), `assertionActions` |

### Raw aspect documents

For a handful of aspects that don't map to their own `kind` (mostly time-series
data), use `aspectName:` instead of `kind:`:

| `aspectName`                      | Entity reference field       |
| ---------------------------------- | ----------------------------- |
| `DATASET_PROFILE`                  | `dataset:`                    |
| `DATASET_USAGE_STATISTICS`         | `dataset:`                    |
| `OPERATION`                        | `dataset:`                    |
| `ASSERTION_RUN_EVENT`              | `assertionUrn:` (full URN)    |
| `DATA_PROCESS_INSTANCE_RUN_EVENT`  | `dataProcessInstanceUrn:` (full URN) |

The other fields are the aspect's payload. The [reference](reference.md) lists them for
each `aspectName`. A document without a required one is reported and skipped, and a field
that its `aspectName` doesn't use, another entity reference included, is
[reported as unknown](#unrecognized-fields).

### View definitions

`viewProperties:` on a `DATASET` records the view's SQL (`viewLogic`, `viewLanguage`,
`materialized`, `formattedViewLogic`). It's usually paired with `subTypes: View`.
No lineage is inferred from `viewLogic` — the connector never parses SQL, so declare
`upstreamLineage:` explicitly if the view has upstream tables.

### Logical models

DataHub's logical models are ordinary datasets on the built-in `logical` platform:
declare one as a `DATASET` with `platform: logical` and its columns in `schema:`.
A physical dataset says which logical model it is an instance of with
`logicalParent:` (a dataset reference), and each of its columns can name the logical
column it realises with `logicalParent:` (that column's `fieldPath`):

```yaml
kind: DATASET
platform: oracle
name: orbis.meda.meda_patient
logicalParent:
  platform: logical
  name: fhir.Patient
schema:
  fields:
    - fieldPath: ipp
      type: string
      logicalParent: identifier:PI.value
```

Both emit DataHub's `logicalParent` aspect, on the physical side only (relationship
`PhysicalInstanceOf`): on the dataset, and on each mapped column's `schemaField`.
The logical model itself carries nothing. A dataset has at most one logical parent;
several of its columns may name the same logical column. A column-level
`logicalParent` without a dataset-level one is reported and skipped, since its
`fieldPath` would have no model to refer to. An undeclared parent dataset is
reported as a dangling reference and still emitted, since it may be declared
elsewhere (then list it in [`external_datasets`](#external-datasets)). A column link
naming a column that a declared parent's schema doesn't have is reported and skipped:
DataHub would reject it, and the whole batch carrying it. In strict mode, the default, the
run fails on each of these instead.

**Commit wait.** DataHub checks a column-level `logicalParent` against the
schemas it has already written, on both datasets, and a structured property
assignment against the property's definition it has already written. These are
the **Deferred aspects**. The default `datahub-rest` sink (`ASYNC_BATCH`), `ASYNC`
and `datahub-kafka` can send them before what they depend on: the server would
then reject them with `422`, and every other aspect of the same batch with them
([ADR-0009](https://github.com/davidouagne/datahub-yaml-source/blob/main/docs/adr/0009-schema-wait-before-logical-parents.md)).

So every `logicalParent` and `structuredProperties` is emitted last, after all
other aspects of the run: dataset links, then column links, then structured
property assignments. With such a sink and a DataHub graph, the run first waits
until the server shows the columns each column link joins and the definition of
each assigned property: one read of each dataset's schema, or property's
definition, every 2 s, for at most `commit_wait_seconds` (default `120`). Only the
schemas and definitions the run itself emits are waited for; a property defined
elsewhere is not. For schemas, the fields are checked, not just the aspect, so an
update that adds a mapped column waits too. The report gives the time waited
(`commit_wait_seconds`), the count confirmed (`commit_wait_confirmed`) and the
datasets and properties still not visible (`commit_wait_not_visible`). On timeout
or a failed read, a warning, and the Deferred aspects are emitted anyway. A dry run
never waits. A preview (`--preview`) writes, so it waits like a normal run if it
gets that far.

`commit_wait_seconds: 0` turns the wait off: the Deferred aspects are still
emitted last. A run that then sends column links, or assignments of properties it
also defines, through such a sink, or that has no graph to wait with, reports
*Deferred aspects through an asynchronous sink*, or fails before writing anything
under `strict_version: true` (a dry run only warns). There, declare
the sink as:

```yaml
sink:
  type: datahub-rest
  config:
    server: http://localhost:8080
    mode: SYNC
```

### Cross-references and dangling references

Fields like `tags:`, `glossaryTerms:`, `domains:`, `applications:`, and
`container:`/`parentContainer:` reference other entities by name/id, which may be
declared in a completely different file. The source loads the entire directory tree
before emitting anything, so these references resolve regardless of file order.
A reference by name/id may also be the full URN: `tags: [pii]` and
`tags: ['urn:li:tag:pii']` are the same reference.

If a reference points at something that was never declared anywhere in the tree
(e.g. a typo in a tag name), the source still emits the association using the
deterministically-computed URN, but reports a warning. In strict mode, the default, the run
fails instead.

**Strict mode.** By default, a run fails on any *Document problem*, before it writes anything.
With `fail_on_unresolved_reference: false`, each one is only a warning, and the run goes on as the
other sections describe:

```yaml
source:
  type: yaml
  config:
    path: ./metadata
    fail_on_unresolved_reference: false  # default: true
```

In strict mode:

- a document that doesn't parse, a [value outside a closed
  list](#values-outside-a-closed-list), a wrong [`version` of a structured
  property](#changing-a-structured-property), a repeated key (see
  [Duplicate keys](#duplicate-keys)), a [property value, or the value
  of a frequency, that YAML rewrites](#property-values-that-yaml-rewrites), a number [in another
  base](#numbers-in-another-base), an invalid [value of a structured
  property](#values-of-structured-properties), or an unknown field, at any depth, or
  one that its assertion doesn't use (see
  [Unrecognized fields](#unrecognized-fields)): the run fails at the first one,
  while loading;
- a reference to an undeclared tag, domain, glossary term or node,
  application, structured property, container, logical parent dataset or
  foreign key dataset (or to any undeclared dataset, see
  [External datasets](#external-datasets)); an unknown column type (see
  [Column types](#column-types)); a column that a dataset declares more than once (see
  [Duplicate columns](#duplicate-columns)); an unknown column (see
  [Unknown columns and foreign keys](#unknown-columns-and-foreign-keys)); a
  column-level `logicalParent` skipped (see
  [Logical models](#logical-models)); an entity declared by several documents
  (see [Duplicate entities](#duplicate-entities)); several events that DataHub can't
  tell apart (see [Duplicate events](#duplicate-events)); a document that fails
  to build, for example because DataHub can't store one of its values, such as a
  `rowCount` over 64 bits, or `.nan` or `.inf` as a number: the run builds everything first, then
  fails with one error listing all of them, before anything is written.

A strict run also fails on an [unusable entry](#unusable-entries) of `path`, with nothing
written. It isn't a Document problem, since it isn't about a document.

Dry runs and previews fail the same way, so a `--dry-run` in CI catches them.

### Column types

The `type` of a column, in the `schema.fields` of a `DATASET` or the `schemaFields` of a
`DATA_SCHEMA` assertion, is one of DataHub's types, in any case:

`number`, `string`, `boolean`, `date`, `time`, `bytes`, `record`, `array`, `map`, `union`,
`enum`, `fixed`, `"null"`

The type of the source system goes in `nativeDataType` (`nativeType` in an assertion):

```yaml
schema:
  fields:
    - fieldPath: name
      type: string
      nativeDataType: varchar(255)
```

Any other type, such as `type: varchar`, is reported as a warning that names the columns, and
emitted as DataHub's `NullType`. In strict mode, the default, the run fails instead. If you
don't know the type, write `type: "null"`, which isn't reported. The quotes matter: YAML reads
a bare `null` as an empty value, and the document is skipped.

The logical datasets of a `SEMANTIC_MODEL` are different: their `type` is the native type.

### Duplicate columns

A `DATASET` declares each column once. When several of its `schema.fields` have the same
`fieldPath`, compared exactly as written, the source reports a warning that names the dataset
and the columns. In strict mode, the default, the run fails instead.

The dataset is still emitted, but part of the YAML is lost:

- its schema keeps only the first declaration: the type, the description and the other
  schema fields of the later ones are lost;
- for the metadata of the column itself (`tags`, `glossaryTerms`, `deprecation`,
  `structuredProperties`, `logicalParent`), the last declaration that sets it wins.

A `SEMANTIC_MODEL` with such a column in one of its logical datasets fails to build. The
`schemaFields` of a `DATA_SCHEMA` assertion aren't checked: they are all emitted.

### Unknown columns and foreign keys

When a document names a column of a dataset declared in the tree with a schema,
and the schema doesn't have it, the source reports a warning. It checks:

- column-level lineage (`fineGrainedLineages`) of a `DATASET` or a `DATA_JOB`;
- the `sourceFields` and `foreignFields` of `foreignKeys`;
- the `fieldPath` of `QUERY` subjects and of a `FIELD` or `CUSTOM` `ASSERTION`;
- `DATASET_PROFILE` field profiles and `DATASET_USAGE_STATISTICS` field counts.

There is one warning per document and dataset, listing the missing columns. In strict
mode, the default, the run fails instead. Otherwise, the metadata is still emitted. Field paths are compared exactly as written: a tree
that mixes v1 and v2 paths for the same column gets a warning. The columns of a
dataset that isn't declared, or has no schema, can't be checked.

A foreign key whose `foreignDataset` is declared nowhere in the tree is also
reported the same way, like an undeclared `logicalParent` dataset (see
[Logical models](#logical-models)). For the other references to a dataset, see
[External datasets](#external-datasets).

### External datasets

Lineage, data product assets, query subjects, assertions and other references may
name a dataset declared nowhere in the tree. It is either a mistake or a dataset
that another source ingests, and only you can tell. `external_datasets` says which:

| `external_datasets` | Use it when | Undeclared datasets |
|---|---|---|
| not set (default) | you don't know yet | summed up in one `info` entry; only foreign keys and logical parents are Document problems |
| `[]` | the tree is self-contained | all are Document problems |
| a list | another source ingests some of them | those not in the list are Document problems |

```yaml
source:
  type: yaml
  config:
    path: ./metadata
    external_datasets:
      - 'postgres:dwh\..*'          # every dataset of the dwh database
      - 's3:landing/patients\.csv'
```

Each entry is a regular expression matched in full, case-sensitively, against
`<platform>:<name>`, with the name as the YAML writes it, not percent-encoded as in
a URN. A platform instance is part of the name (`<instance>.<name>`); the
environment isn't. An invalid expression stops the run
at start-up. The `info` entry gives names in the same form.

A dataset in the list isn't reported anywhere, foreign keys and `logicalParent`
included. The logical datasets of a `SEMANTIC_MODEL` count as declared. What is
emitted never depends on this setting. With `external_datasets: []` and
strict mode, the default, a CI run checks that a self-contained tree is
consistent.

### Unrecognized fields

A field that's either misspelled or not valid for its `kind` (DataHub's entity registry doesn't
permit that aspect on that entity type — e.g. `glossaryTerms:` on a `TAG`) is also reported as
a warning rather than silently ignored, naming the file, the `kind`, and the field. In strict
mode, the default, the run fails instead. Check that kind's field table in
[reference.md](reference.md) to see exactly which fields it accepts.

Fields are checked at every depth, and reported with their path as the YAML writes
it: `schema.fields[0].descripton`, `owners.typ`. The rest of the document is still
emitted.

You choose the keys of `properties`, `hyperParameters`, `customHeaders` and
`structuredProperties`, and of `customProperties` and `nativeResults` in a
[raw aspect document](#raw-aspect-documents), so none of them is unknown. An assertion's
`properties` is the exception: it accepts only its own fields.

An `ASSERTION` uses only the fields of its `type`, and of its `scheduleType`,
`volumeType` or `fieldType`. Any other field is reported the same way, even if it is
valid for another type: `metric` without `fieldType: FIELD_METRIC`, for instance,
since `fieldType` is `FIELD_VALUES` if not set. The field is left out, but doesn't
prevent the assertion from being emitted.

A `value` given to an operator that takes none is reported too (see
[Values of assertions](#values-of-assertions)).

### Values of assertions

`SQL`, `VOLUME` and `FIELD` assertions compare something with `value`, or with
`metricValue` for a `FIELD_METRIC` one. What to write depends on the operator:

| Operator                                   | Value                                             |
| ------------------------------------------ | ------------------------------------------------- |
| `BETWEEN`                                  | `[1, 5]`: the minimum, then the maximum           |
| `IN`, `NOT_IN`                             | `[f, m]`: a list, with at least one value         |
| `"NULL"`, `NOT_NULL`, `IS_TRUE`, `IS_FALSE` | none                                              |
| any other                                  | `18`: one value                                   |

A `FIELD_VALUES` assertion compares with a number or a text: `18` is a number, `"18"` a
text, and a date is emitted as text. The others compare a count or a measure, so they
accept only numbers, quoted or not.

A document whose value is missing or doesn't suit its operator is skipped, with a warning that
says what is expected. In strict mode, the default, the run fails instead.

### Values outside a closed list

Some fields accept only a fixed list of values, spelled exactly: `lifecycle: PRODUCTION`, not
`production`. [reference.md](reference.md) gives each list, and an editor using the [JSON
Schema](#editor-autocomplete-and-validation-json-schema) completes and checks them. A document
with another value is skipped, with a warning that names the field and the values it accepts.
In strict mode, the default, the run fails instead.

### Property values that YAML rewrites

The values of `properties`, `hyperParameters`, and of `customProperties` and
`nativeResults` in a [raw aspect document](#raw-aspect-documents), are free text. But YAML
reads some of them as something else when they have no quotes:

| Written | Emitted |
|---|---|
| `version: 1.10` | `1.1` |
| `code: 0123` | `83` |
| `country: NO` | `False` |
| `time: 12:30` | `750` |
| `comment:` | `None` |

The source emits them as before, but reports a warning that gives the line, the text written
and the text emitted. In strict mode, the default, the run fails instead. Quote the value to
have it emitted as written: `version: "1.10"`. A list or a mapping is reported too: write it as
text.

A value whose text doesn't change needs no quotes: `42`, `1.5`, `2026-12-24`. Neither do
`true` and `false`, in any case, which are emitted as `True` and `False`.

The `value` of each item of `distinctValueFrequencies`, in a `DATASET_PROFILE`, is emitted as
text too, and follows the same rule: quote `"no"` or `"1.10"`.

In `hyperParameters`, a number is emitted as a number, and a quoted one as text. To keep a
number, write it as it is emitted: `0.001`, not `1.0e-3`. A number below 0.0001 can't be
written so, and is always reported without quotes. `.nan` and `.inf`, which DataHub rejects,
make the document fail to build: quote them to emit them as text.

### Numbers in another base

YAML reads some numbers without quotes in another base than 10. In any field, at any depth,
the source reports them as a warning, with the line, the path of the field, the text written
and the number read:

| Written | Read as | Why |
|---|---|---|
| `rowCount: 0123` | `83` | a leading zero: base 8 |
| `value: 12:30` | `750` | colons: base 60 |
| `value: 0x1F` | `31` | `0x`: base 16 |
| `value: 0b101` | `5` | `0b`: base 2 |

Quote the value if it is a text, such as a time or a code: `"12:30"`. Otherwise, write the
number in base 10: `123`.

A leading zero is reported even if the number doesn't change, because a list may mix both
readings: in `[07, 08]`, YAML reads the number 7, then the text `08`, since 8 isn't a digit in
base 8. Only `07` is reported, but both need quotes.

The value is still emitted as YAML reads it. In strict mode, the default, the run fails
instead. A number with an explicit tag, such as `!!int 010`, isn't reported. In the fields of
the previous section, such a value is reported once, as described there.

### Values of structured properties

A value in `structuredProperties` is a text or a number, or a list of them. A boolean, an
empty value or a mapping is reported as a warning. When a `STRUCTURED_PROPERTY` document of the
tree, in any file, declares the property, its values are also compared with that definition.
These are reported too:

- a value that doesn't match the `valueType` (see the table below);
- a value that isn't in `allowedValues`, if there are any. Case matters, `5` equals `5.0`, and a
  date without quotes is compared as text;
- more than one value for a `SINGLE` property, which is the default `cardinality`. `[a, a]`
  counts as two.

| `valueType` | Its values |
|---|---|
| `number` | numbers, without quotes: `90` |
| `date` | days, written `YYYY-MM-DD`; no quotes needed: `2026-12-24` |
| `string`, `rich_text`, `urn` | text; quote it if YAML would read a number, a boolean or a date with a time: `"1.10"`, `"yes"`, `"2026-12-24T10:00:00Z"` |

A value of a `date` property is a day, from `1000-01-01` to `9999-12-31`: DataHub accepts nothing
else. So a date with a time, `24/12/2026` or `"2026-02-30"` is invalid, with or without quotes.

For the other types, and for a property declared nowhere, YAML rewrites an unquoted date with a
time: `2026-12-24T10:00:00Z` is emitted as `2026-12-24 10:00:00+00:00`. This is reported when the
text changes, and the value is still emitted, unless another one is invalid (see below). Quote it.

What a URN must look like is up to the DataHub server: the source doesn't check it. The values
of a property declared nowhere in the
tree aren't compared with anything (`1.10` may be a number or a version), but the reference is reported (see
[Cross-references and dangling references](#cross-references-and-dangling-references)).

The `allowedValues` of a `STRUCTURED_PROPERTY` follow the same types, more strictly: a date
with a time needs quotes too. If one of them doesn't have the type of the property, **the whole
definition is refused**: it isn't emitted, and the warning lists the wrong values. No entity
could use such a value, and it would be costly to correct later: DataHub refuses to remove an
allowed value that it already has, unless the definition has a new
[version](#changing-a-structured-property). So check them before the first ingestion.

When a declared property has an invalid value, **none of the structured properties of that entity
or column is emitted**, and the warning says which ones were left out. DataHub would refuse them,
and with them those of the other entities sent in the same batch. DataHub keeps what it already had
for that entity or column, and stale entity removal doesn't take it for removed. Its other aspects
are emitted, and so is everything else.

The values of a property that isn't declared, or whose definition is refused, are still
emitted. `.nan` and `.inf` are a different case: DataHub rejects these numbers, so a document
that would emit one fails to build. In strict mode, the default, the run fails instead.

### Changing a structured property

Once DataHub has a structured property, it refuses a definition that:

- restricts the allowed values: it removes one, or adds `allowedValues` where there were none;
- changes the `valueType`;
- changes the `cardinality` from `MULTIPLE` to `SINGLE`.

Other changes, such as a new allowed value or another description, need nothing special.

**First choice: declare a new property, under another `qualifiedName`**, and move the values to
it. The old one and its values stay searchable as long as you need them.

**Otherwise, give the definition a `version`**: exactly 14 digits, with or without quotes, higher
than the last one. A date and a time make a good one:

```yaml
kind: STRUCTURED_PROPERTY
qualifiedName: org.example.confidentiality
valueType: string
version: "20261231000000"
allowedValues:
  - value: low
  - value: high
```

Anything else is reported, and the document is skipped. So is an empty `version:`, which would
remove the version. In strict mode, the default, the run fails instead. The source doesn't
check that the version is a real date, or that it is higher than the one DataHub has.

A new version **takes the values that entities already have out of search**. They are still stored,
but ingesting them again doesn't bring them back. So:

1. Correct the values that the new definition no longer allows, in the YAML and for the entities that
   it doesn't describe. DataHub refuses the structured properties of an entity that still has one.
2. Ingest.
3. Wait more than 5 minutes, or restart GMS: it may still use the old definition until then. If
   DataHub refused corrected values in the meantime, ingest again.
4. Reindex the `structuredProperties` aspect, with DataHub's
   [`RestoreIndices` job](https://docs.datahub.com/docs/how/restore-indices) and its argument
   `-a aspectNames=structuredProperties`. Don't add `-a clean`, which empties the whole index first.
   The source never reindexes.

Raise the version only for one of the three changes above, since each new one has this cost. And
**never remove it**: DataHub accepts that without a word, but search goes back to the values from
before the version, which may be outdated.

### Duplicate keys

YAML requires the keys of a mapping to be unique, but the parser accepts a repeated one and
keeps only its last value. The source reports a warning for each, naming the file, the key, and
the lines of both occurrences, and processes the document with the last value. In strict mode,
the default, the run fails instead.

A missing `---` is a common cause: two documents then become one, and the first
is lost.

```yaml
kind: TAG
name: pii
# missing `---` here
kind: TAG
name: gdpr     # only this tag is emitted
```

Overriding a key brought in by a `<<` merge is valid and isn't reported. Nor is a
repeated `<<`: the mappings are all merged. In a file that doesn't parse, only the
parse error is reported.

### Files that aren't valid YAML

A file with a syntax error, or with a value that YAML can't read, is skipped as a whole,
its other documents included. The source reports a "Failed to parse YAML" warning, or
fails in [strict mode](#cross-references-and-dangling-references), the default. A common case is an
unquoted date that doesn't exist, such as `2024-13-45`: fix it, or quote it if it is text.

### Duplicate entities

Declare each entity in one document. When several documents declare the same one, the source
reports a warning with its `kind`, its identifier and the number of documents. In strict mode,
the default, the run fails instead.

All of them are emitted, in the order they are read. The last one wins for each
aspect they share, such as the description; an aspect that only an earlier one
sets is kept. Merge them to be sure of the result.

Two documents declare the same entity when they give the same URN, whether it is
written as a name or in full (`pii` and `urn:li:tag:pii`). For a `CONTAINER`,
`env` and `instance` don't count, as they aren't part of its URN. Several raw
aspect documents (`aspectName:`) for one entity are normal and aren't reported,
unless they give the [same event](#duplicate-events).

A logical dataset of a `SEMANTIC_MODEL` counts as declared by its model: it is
reported when another model, or a `DATASET`, gives the same platform, `instance`,
name and `env`.

### Duplicate events

A raw aspect document (`aspectName:`), or an item of the `runEvents` of a
`DATA_PROCESS_INSTANCE`, is an event. DataHub adds it to the history of its entity,
and tells the events of one aspect apart only by:

- `timestampMillis`;
- the `partition` of `partitionSpec`, but not its `type`;
- `eventGranularity`;
- `messageId`.

When several events have all of these in common, DataHub keeps only the last one, even if they
differ in anything else, such as the `runId` of an assertion or the `status` of a run. The
source emits them all and reports a warning. In strict mode, the default, the run fails
instead. Give each event its own time or, for an aspect that has the field, its own
`messageId`.

### Container hierarchy ordering

Containers are always emitted with parents before children (required for
DataHub's browse-path generation), regardless of the order they appear in the
YAML files.

### Container URN computation (important)

**A container's URN is a GUID computed from `platform` + `database` + `schema`
only** — it is not derived from `name`. Any two `CONTAINER`/`container:`/
`parentContainer:` blocks with the same values for those three fields resolve
to the exact same URN, regardless of which file declares them, what `name`
each usage gives it, or what they say for `instance`/`env`.

```text
guid_input = {
  "platform": "<platform>",     # raw platform name, NOT a platform URN
  "database": "<database>",     # only if set
  "schema":   "<schema>",       # only if set
  # "instance" and "env" are NEVER part of the hash.
}
guid = md5(json.dumps(guid_input, sort_keys=True, separators=(",", ":")))
urn  = f"urn:li:container:{guid}"
```

This was confirmed against three real container GUIDs from a production
DataHub instance (a database container, its schema container, and a dataset's
`container:` reference to that same schema) — see
`test_container_urn_matches_known_production_guid_*` and
`test_container_urn_ignores_instance_entirely` in `tests/unit/test_urns.py`.

**Neither `instance` nor `env` ever affects the container URN.** `instance`
is only used to set the separate `dataPlatformInstance` *aspect*
(display/filtering) — it is never part of a container's identity. `env`
similarly doesn't distinguish containers across environments (`PROD` vs `DEV`
resolve to the same URN) — this is DataHub's own convention, not a bug:
containers represent structural concepts (a database, a schema) that aren't
duplicated per environment.

⚠️ Getting this exactly right took a few iterations: a description of a
legacy Java/Kotlin pipeline suggested `instance` should be included (wrapped
as a platform URN, or defaulted from `platform` when absent) — both turned
out to contradict real, confirmed production GUIDs once checked. **Always
trust a real, confirmed production GUID over a secondhand description of the
code that (supposedly) produced it**, if the two disagree.

**Practical consequence**: since `instance` and `env` don't matter, a
container is fully identified by `platform` + `database` + `schema` alone —
you're free to set (or omit) `instance`/`env` inconsistently across
`CONTAINER`/`container:`/`parentContainer:` references to the same logical
container without breaking the link.

## Example

See [yaml_recipe.yml](yaml_recipe.yml) for a fully-commented example recipe, and
`tests/integration/yaml_source/resources/` in this repository for a complete
worked example covering every supported `kind`.

For a complete, field-by-field reference of every `kind` (required/optional,
types, defaults), see the generated [reference.md](reference.md).

## Troubleshooting

- **"Unknown kind '...'"** / **"Unsupported raw aspectName '...'"**: the
  document's `kind`/`aspectName` isn't one of the values listed above — check
  for typos.
- **"The DataHub server at ... rejected the access token"**: the token in
  `sink.config.token` (or `datahub_api.token`) is wrong, expired or revoked.
  Generate a new personal access token in DataHub (Settings → Access Tokens);
  it is a JWT starting with `eyJ`, not the token's id. See
  [DataHub credentials check](#datahub-credentials-check).
- **Dangling reference warnings**: a `tags:`/`glossaryTerms:`/`domains:`/
  `container:` value doesn't match any declared `TAG`/`GLOSSARY_TERM`/`DOMAIN`/
  `CONTAINER` document, or a foreign key's `foreignDataset` or a
  `logicalParent` any declared `DATASET` (with `external_datasets` set, this goes for
  every reference to a dataset). The association is still emitted; fix the typo or add
  the missing declaration to silence the warning, or list a dataset that another
  source ingests in [`external_datasets`](#external-datasets). In strict mode, the default,
  the run fails instead, listing every undeclared reference, before anything is written.
- **Container hierarchy looks wrong in the UI**: double-check that
  `parentContainer` on the child matches the parent's own top-level fields
  exactly (`platform`, `instance`, `database`, `env`) — a mismatch (e.g. an
  `instance` set on one but not the other) produces two different container
  URNs instead of a parent/child relationship.
- **`git_info` clone fails with "SSH authentication failed — the deploy key
  does not have read access..." on a public repo with no deploy key
  configured**: this shouldn't happen anymore — `YamlGitInfo` derives an
  anonymous HTTPS clone URL automatically whenever no
  `repo_ssh_locator`/`deploy_key`/`deploy_key_file` is set. If you see this,
  check whether `repo_ssh_locator` was set explicitly (it takes priority) to
  an SSH URL that shouldn't be used, e.g. left over from copying a private-repo
  example.
- **`git_info` clone fails with `'"kill_after_timeout" feature is not
  supported on Windows'`**: this shouldn't happen anymore either —
  `YamlGitInfo` disables `clone_timeout` automatically on Windows. If you see
  this, check whether `clone_timeout` was set explicitly to a non-null value
  (it takes priority over the automatic Windows default).
- **"'aws_connection' is required..."**: an `s3://` entry in `path` needs
  `aws_connection` set (use `{}` to fall back to the default boto3 credential
  chain instead of explicit keys).
- **"Unusable path entry"**: the failure names the entry and the cause. See
  [Unusable entries](#unusable-entries).
- **"No YAML files found"**: the entry it names is usable but holds no YAML file to read.
  See [Entries without YAML files](#entries-without-yaml-files).
- **`ModuleNotFoundError: No module named 'boto3'`** (or "Reading s3:// paths requires
  the 's3' extra"): install the `s3` extra —
  `pip install datahub-yaml-source[s3]`.
- **"Glob patterns are not supported for http(s):// URIs"**: an `http(s)://`
  entry in `path` has no directory listing — it must be the URL of a single
  YAML file, not a wildcard.
- **Structured-property writes rejected: "no valid property assignments remain
  after removing values for non-existent properties: [...]"**: this tree both
  defines a structured property (`kind: STRUCTURED_PROPERTY`) and assigns it
  (`structuredProperties:` on some document), and an asynchronous sink (the
  `datahub-rest` default `ASYNC_BATCH`, `ASYNC`, `datahub-kafka`) delivered an
  assignment before the definition was committed. GMS validates the assignment
  against already-committed state, so it fails, and the whole batch carrying it
  is rejected. Assignments are emitted last, after a Commit wait for the
  definitions the run writes (see [Logical models](#logical-models)), so this
  only happens with no wait: no DataHub graph, `commit_wait_seconds: 0` (the run
  then reports *Deferred aspects through an asynchronous sink*), or a wait that
  timed out (*Commit wait timed out*). Declare the sink with `mode: SYNC`, or
  raise `commit_wait_seconds`.
