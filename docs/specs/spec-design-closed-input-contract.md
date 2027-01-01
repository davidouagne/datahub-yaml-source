---
title: Design Specification - Closed input contract and GMS receipt
version: 1.20
date_created: 2026-12-24
last_updated: 2027-01-01
owner: David Ouagne
tags: [design, input-contract, validation, strict-mode, gms, datahub]
---

## Overview

**Purpose**: Make every key and value of a YAML document either translated or reported, and tell
the user whether the DataHub server kept what was sent.

> **Status**: Accepted. Decision: [ADR-0010](../adr/0010-closed-input-contract-and-gms-receipt.md).
> Code references are to commit `d7ae0e8` (0.13.0). Terms in bold are defined in `CONTEXT.md`.

## Problem Statement

Translation is deterministic, but the input isn't fully described. Seen on `d7ae0e8`:

1. **Nested unknown fields vanish.** Only the top level of a document is checked.
   `schema.fields[].descripton` or `container.shema` isn't reported, even in a strict run.
2. **Raw aspect payloads are never checked.** `rowCuont` is lost. So is a reference field that the
   `aspectName` doesn't use, `entityUrn` included: the model accepts it, no builder reads it.
3. **An unknown column type becomes `NullType` silently** (`type: varchar`).
4. **Fields documented as a list of values are plain strings** (Appendix A).
5. **YAML rewrites unquoted values.** In `properties`, `1.10` is emitted as `1.1`, `0123` as `83`,
   `NO` as `False`.
6. **A write the server accepted may still be incomplete.** GMS silently trims unknown fields
   (ADR-0007 §3), and the default sink is asynchronous.

## Goals and Non-Goals

**Goals**

- Every key of a document is translated or reported, at any depth.
- No value is changed without a report.
- A bad document never stops the others in a normal run.
- After a run, a command says which aspects the server really holds.

**Non-goals**

- Copying the server's own rules (persisted state, permissions, validators) into the source.
- Reading the server while translating, beyond ADR-0008 and ADR-0009.
- Knowing who changed an aspect after the run.

## Architecture

```mermaid
graph LR
    A[YAML files] --> B{Input contract}
    B -->|documents| C[Compile]
    B -->|Document problems| R[Report]
    C -->|aspects| D[Sink]
    C -->|failed builds| R
    D --> E[GMS]
    E -->|read back| F{Receipt}
    C -.->|same YAML, compiled again| F
```

Compiling reads no server and no clock, so the receipt can recompute what to expect. Nothing has to
be stored between the run and the receipt.

## Decisions

| # | Situation | Normal run | Strict run |
|---|---|---|---|
| D1 | Unknown field, at any depth | Field ignored, **Document problem** | Fails, nothing written |
| D2 | Value outside a closed list | Document skipped, Document problem | Fails, nothing written |
| D3 | Unknown column type | `NullType` emitted, Document problem | Fails, nothing written |
| D4 | Ambiguous scalar in a property map, or as the value of a frequency | Emitted as today, Document problem | Fails, nothing written |
| D5 | Aspect refused by the client's Avro schema | Document not emitted, Document problem | Fails, nothing written |
| D6 | Aspect missing or altered on the server | Reported by the receipt, exit code 1 | Same |
| D7 | Number in base 8, 16, 2 or 60, in any other field | Emitted as today, Document problem | Fails, nothing written |

Strict is the default since 1.0.0 (agreed on 2026-12-25).
`fail_on_unresolved_reference: false` turns it off.

## Requirements Matrix

### Functional Requirements

| ID | Requirement | Priority | Acceptance Criteria |
|----|-------------|----------|---------------------|
| REQ-001 | An unknown field is reported at any depth, with its path. | High | `schema: {fields: [{fieldPath: id, type: string, descripton: x}]}` reports `schema.fields[0].descripton`. |
| REQ-002 | Paths follow the YAML as written: aliases (`schema`), one item given where a list is expected. | High | `owners: {owner: bob, typ: X}` reports `owners.typ`. |
| REQ-003 | Free-form zones have no unknown key. They are `properties`, `hyperParameters`, `customHeaders`, the keys of `structuredProperties`, and, in raw aspects, `customProperties` and `nativeResults`. | High | `properties: {anything: 1}` reports no unknown field. |
| REQ-004 | A reference inside a raw aspect is checked like any other. | High | `dataset: {platform: p, name: n, envv: DEV}` reports `dataset.envv`. |
| REQ-101 | Each supported `aspectName` has its own model (Appendix B), chosen by `aspectName`. | High | `aspectName: DATASET_PROFILE` with `rowCuont: 5` reports `rowCuont`. |
| REQ-102 | A raw aspect accepts only the reference field its `aspectName` uses. | High | `assertionUrn` on `DATASET_PROFILE` is reported. `entityUrn` leaves the raw aspect model, so it is reported everywhere there. |
| REQ-103 | A missing required payload field names the field. | High | `OPERATION` without `operationType` gives a Document problem that contains `operationType`, not a bare `KeyError`. |
| REQ-104 | An unsupported `aspectName` lists the supported ones, as today. | Medium | The message is unchanged. |
| REQ-105 | A field that the type of an assertion doesn't use is reported, and doesn't prevent the assertion from being emitted. | High | `statement` on a `VOLUME` assertion is reported. So is `metric` on a `FIELD` assertion without `fieldType: FIELD_METRIC`: `scheduleType`, `volumeType` and `fieldType` count, by their default if not set, and the message names it. So is a value given to an operator that takes none. |
| REQ-201 | Every field in Appendix A only accepts its listed values, spelled exactly. | High | `chartType: BARR` is a Document problem that lists the allowed values. |
| REQ-202 | Lists owned by DataHub follow the client: a test compares each one with its class in the SDK, on the `lowest` and `highest` CI legs. | High | A value added by a client fails the test, not the user's run. |
| REQ-203 | The generated JSON Schema shows these lists, so editors complete and check them. | Medium | `enum` is present in `docs/sources/yaml/schema/` for each field. |
| REQ-301 | An unknown column type is a Document problem that suggests `nativeDataType`. | High | `type: varchar` is reported with the column's path. Case still doesn't matter: `STRING` is accepted. |
| REQ-302 | The accepted types are the seven of today, plus `array`, `map`, `union`, `enum`, `fixed` and `null`. | Medium | Each one gives the matching DataHub class. `"null"`, quoted since YAML reads a bare `null` as an empty value, says the type is unknown on purpose, without a report. |
| REQ-303 | The rule also applies to the fields of a `DATA_SCHEMA` assertion. | High | Both callers of `schema_field_data_type()` are covered. |
| REQ-304 | A column that a dataset declares more than once is reported. | High | The message names the dataset and the column. The dataset is still emitted. |
| REQ-305 | A `FRESHNESS` assertion gives what its schedule type requires, and only that is emitted. | High | `CRON`, the default, requires a `cron` that isn't blank, and `FIXED_INTERVAL` a `fixedInterval`: without it, the document fails to build. `SINCE_THE_LAST_CHECK` requires nothing. A field of another schedule type is reported (REQ-105). |
| REQ-306 | The value of a `SQL`, `VOLUME` or `FIELD` assertion suits its operator, set or default. | High | `BETWEEN` takes a list of two, `IN` and `NOT_IN` a list that isn't empty, `NULL`, `NOT_NULL`, `IS_TRUE` and `IS_FALSE` nothing, the others one value. Only `FIELD_VALUES` accepts anything but numbers: text and dates. Otherwise, the document fails to build. A boolean, `NaN`, infinity, and a numeric minimum over its maximum are refused too. |
| REQ-401 | In `properties`, `hyperParameters`, `customProperties` and `nativeResults`, an unquoted scalar whose emitted text differs from the text written is reported. | High | `1.10`, `0123`, `NO`, `12:30` and an empty value are reported. `42`, `1.5`, `2026-12-24` and `"1.10"` aren't. |
| REQ-402 | `true` and `false`, in any case, are accepted and emitted as today (`True`, `False`). | Medium | `active: true` isn't reported, `active: yes` is. |
| REQ-403 | A list or a mapping as a property value is reported. | Medium | `properties: {a: [1, 2]}` is reported. |
| REQ-404 | In `structuredProperties`, a boolean, an empty value or a mapping is reported. | High | `structuredProperties: {x: yes}` is reported. When the scanned files declare the property, the whole `structuredProperties` aspect of that entity or column isn't emitted; its other aspects are. Otherwise, the value is emitted. |
| REQ-405 | When the property is declared in the scanned files, its values match its `valueType`. | High | A number for a `string` property, or text for a `number` property, is reported, and the aspect is left out as in REQ-404. Nothing is compared with a definition that REQ-408 refuses: the property is treated as undeclared. |
| REQ-406 | The message gives the text written, the text emitted, and says to quote it. | High | `'version: 1.10' is emitted as '1.1': quote it`. In `structuredProperties`, it says `read as`, since the value may not be emitted, and names what is left out. |
| REQ-407 | In any other field, at any depth, a number that YAML reads in base 8, 16, 2 or 60 is reported, for lack of quotes or of an explicit tag. | High | `rowCount: 0123`, `value: 12:30`, `0x1F` and `0b101` are reported with their path, and so is `07`, whose value doesn't change. `1.10`, `1_000`, `"010"`, `!!int 010` and `08`, which YAML keeps as text, aren't. A value that REQ-401, REQ-405, REQ-409 or REQ-410 reports, or that an anchor shares, gives one report. |
| REQ-408 | The `allowedValues` of a `STRUCTURED_PROPERTY` have its `valueType`. | High | `number` takes numbers, the other types text or an unquoted date without a time, emitted as text. For `date`, see REQ-413. Otherwise, the document fails to build, with one error that lists the wrong values. The property still counts as declared. |
| REQ-409 | The `value` of an item of `distinctValueFrequencies` follows REQ-401 to 403. | Medium | `no`, `1.10`, an empty value and a list are reported, with their path. `5`, `true`, `"1.10"` and `2026-01-31` aren't. `010` gives one report, not two (REQ-407). |
| REQ-410 | When the property is declared in the scanned files with `allowedValues`, its values are among them. | High | Otherwise, the value is reported and the aspect is left out as in REQ-404. Values are compared as emitted, and case matters: `5` equals `5.0`, and an unquoted date is a text. The message gives the line, the value, and the first ten allowed values, then their total. A value of the wrong type is reported by REQ-404 or 405 only. Without `allowedValues`, or with an empty list, any value is accepted. |
| REQ-411 | When the scanned files declare the property as `SINGLE`, the default, an entity or a column has one value at most. | High | `[a]` is accepted. `[a, b]` is reported, and so is `[a, a]`: values are counted. The aspect is left out as in REQ-404. |
| REQ-412 | In `structuredProperties`, an unquoted date with a time whose emitted text differs from the text written is reported, if the property is a `string`, a `rich_text` or a `urn`, or is declared nowhere. For a `date`, see REQ-413. | High | `2026-12-24T10:00:00Z` is reported, and still emitted as `2026-12-24 10:00:00+00:00`, unless another value leaves the aspect out (REQ-404). The message says to quote it. `2026-12-24`, `2026-12-24 10:00:00` and quoted values aren't reported. A value that REQ-405 or REQ-410 reports gives one report. `1.10` for a property declared nowhere isn't reported: it may be a number or a version. |
| REQ-413 | The values of a `date` property, and its `allowedValues`, are days written `YYYY-MM-DD`, from `1000-01-01` to `9999-12-31`. | High | It is the rule of every supported server. `2026-12-24` is accepted, with or without quotes. A date with a time, `24/12/2026`, `"2026-02-30"` and `2026` are reported, and the aspect is left out as in REQ-404. In `allowedValues`, they make the definition fail as in REQ-408. |
| REQ-414 | The `version` of a `STRUCTURED_PROPERTY` is exactly 14 digits. | High | `20261231000000` is accepted with or without quotes, and emitted as text. `v1`, `20261231`, 15 digits, a boolean, a decimal number and an empty value are refused as a value outside a closed list (REQ-201): the document is skipped. Whether it is a real date isn't checked. The JSON Schema accepts both forms. |
| REQ-501 | Each aspect is validated against the client's Avro schema while its document is built. | High | An invalid aspect gives a failed build for its document. The others are emitted. The message names the aspect and the field: the client's `validate()` only returns true or false. NaN and infinity, which that schema allows but JSON can't write, are refused too. |
| REQ-502 | Compiling the same files twice gives the same work units, in the same order. | High | Compared as serialized MCPs, under two `PYTHONHASHSEED` values. |
| REQ-601 | `python -m datahub_yaml_source.verify -c <recipe>` compiles the recipe's files and reads each aspect back. | High | It never writes to the server. |
| REQ-602 | Each aspect gets one verdict: `confirmed` (contains everything sent), `altered` (a value is missing or different), `missing` (absent when the timeout ran out). | High | A field trimmed by the server gives `altered`, with its path. |
| REQ-603 | Aspects not confirmed yet are read again until the timeout, 120 seconds by default. | High | An aspect that appears late ends up `confirmed`. |
| REQ-604 | Exit codes: 0 all confirmed, 1 at least one not confirmed, 2 the check couldn't run. | High | A Document problem gives 2 when the recipe is strict. So do, in any recipe, files without any aspect and an unusable **Path entry**: nothing could be said of what they should hold. With `strict_version`, a server that the run refuses gives 2 too. |
| REQ-605 | An entity or aspect skipped for the server's version isn't expected. | High | On a 1.7 server, names gated by `minimum_server_version.py` are listed as skipped. |
| REQ-606 | A **Release run**'s `versionProperties` are listed as not checked. | Medium | They never give `missing`. The other aspects of the **Frozen versions** aren't compiled from the YAML: they get no verdict and aren't listed (REQ-608). |
| REQ-607 | `scripts/version_check.py` uses the same comparison code. | Medium | `containment_diffs()`, `patch_diffs()` and `read_back()` live in the package only. |
| REQ-608 | Only the aspects compiled from the YAML are checked. | High | What DataHub adds during a run (automatic `status`, browse paths, stale removals) gets no verdict. |
| REQ-609 | Of several timeseries events for one entity and aspect, only the latest is checked. | Medium | The older ones are listed as not checked, and don't change the exit code. Several events can share the latest time, when their partition, `eventGranularity` or `messageId` differ. The server may show any of them: one is enough to confirm the aspect, and the others are listed as not checked. |
| REQ-610 | A recipe the receipt can't judge is refused. | High | With `transformers`, or a sink other than `datahub-rest`, the command exits with 2 and says why. |
| REQ-611 | With `git_info`, the commit checked is shown. | Medium | The output has its SHA. The docs say to run the command right after the ingestion, since the branch may move. |
| REQ-701 | Strict is the default, in 1.0.0. | High | A recipe without the option fails on a Document problem. The release notes show how to turn it off. The source and the package move from alpha to beta. |

### Constraints

| ID | Constraint |
|----|------------|
| CON-001 | Tickets 1 to 9 add no option. They use the existing Document problems and `fail_on_unresolved_reference`. |
| CON-002 | Output doesn't change for a document with no problem: the golden files stay identical. Three exceptions: a column of type `array`, `map`, `union`, `enum` or `fixed` gets its own class instead of `NullType` (REQ-302), a `FRESHNESS` assertion whose schedule isn't a cron one no longer has a `cron` (REQ-305), and the parameters of an assertion follow its operator (REQ-306). |
| CON-003 | A document that fails keeps its entity out of stale removal, as today. So does an aspect left out (REQ-404), for its entity or column. |
| CON-004 | The receipt stays outside the ingestion run: the source finishes before its sink has flushed. |

## Error Handling Strategy

| Situation | Response | Recovery Action |
|-----------|----------|-----------------|
| Unknown field | Path in `unknown_fields` | Fix the spelling, or remove the field |
| Value outside a closed list | Allowed values in the message | Use one of them |
| Ambiguous scalar | Text written and text emitted | Quote the value |
| Allowed value of another type than its property | Index of each wrong value, in the failed build | Write it with the right type, before DataHub has the definition |
| Structured property value that its definition doesn't allow | Line, value, what is allowed, and the aspects left out | Fix the value, or the definition |
| Number in another base | Path, text written and number read | Quote the value, or write it in base 10 |
| `altered` in the receipt | Path, sent and read values | Check the server's version, then whether the UI or another source also writes this aspect |
| `missing` in the receipt | Aspect named | Read the sink's report: rejected, or still being processed |

## Validation Criteria

- **VLD-001**: Every example in `docs/sources/yaml/` and every integration fixture loads without a
  Document problem.
- **VLD-002**: Generated input (Hypothesis, dev dependency): take a valid document, insert an unknown
  key at a random place outside the free-form zones; it is always reported with its path.
- **VLD-003**: Generated input: whatever the document, a normal run finishes. Each document is
  emitted or reported.
- **VLD-004**: Reading the files in another order changes nothing, except which duplicate wins, which
  is already a Document problem. Documents of one kind are emitted as they are read, so the same work
  units may come in another order.
- **VLD-005**: The receipt runs against each **Supported DataHub version** in the Version check.

## Delivery Plan

| # | Ticket | Requirements | Depends on |
|---|---|---|---|
| 1 | Report unknown fields at every depth | REQ-001 to 004, VLD-001, VLD-002 | - |
| 2 | Check raw aspect payloads | REQ-101 to 104 | 1 |
| 3 | Closed lists: values already documented | REQ-201, 203 | - |
| 4 | Closed lists: values owned by the client | REQ-201 to 203 | 3 |
| 5 | Report unknown column types | REQ-301 to 303 | - |
| 6 | Report ambiguous scalars in property maps | REQ-401 to 403, 406 | 2 |
| 7 | Check structured property values | REQ-404, 405 | 6 |
| 8 | Guarantee deterministic compiling | REQ-502, VLD-004 | - |
| 9 | Validate each aspect while compiling | REQ-501, VLD-003 | 2 |
| 10 | Move the read-back comparison into the package | REQ-607 | - |
| 11 | Receipt command | REQ-601 to 604, 608 to 611 | 8, 9, 10 |
| 12 | Receipt: version skips, Release runs, Version check | REQ-605, 606, VLD-005 | 11 |
| 13 | Strict by default, in 1.0.0 | REQ-701 | 4, 5, 7, 12 |

Ticket 6 waits for ticket 2 because `customProperties` and `nativeResults` have no model before it.

A strict run that passes today can fail after tickets 1 to 7 and 9, on metadata that was being lost or
changed. They ship as ordinary 0.x releases, since a strict run already promises to fail on any
Document problem. Each one says so in its release notes.

## Glossary

To add to `CONTEXT.md`:

- **Input contract**: everything a YAML document may contain, as the models describe it. What isn't
  in it is a **Document problem**. _Avoid_: schema (the dataset's), validation rules.
- **Free-form zone**: a mapping whose keys the user chooses. _Avoid_: extra fields.
- **Receipt**: what the server really holds of what a run sent, read back after it. _Avoid_:
  acknowledgement, sink report.

The **Document problem** entry also gains: a value outside a closed list, an unknown column type, an
ambiguous scalar.

## Appendix A - Closed lists

**Values written in full in the model's description today**: take them as they are.

| Field | Values |
|---|---|
| `AIAgentSourceDoc.type` | SYSTEM, NATIVE, EXTERNAL |
| `AssertionAssertionDoc.type` | FRESHNESS, VOLUME, SQL, FIELD, DATA_SCHEMA, CUSTOM |
| `AssertionAssertionDoc.volumeType` | ROW_COUNT_TOTAL, ROW_COUNT_CHANGE |
| `AssertionAssertionDoc.fieldType` | FIELD_METRIC, FIELD_VALUES |
| `DocumentDoc.status` | PUBLISHED, UNPUBLISHED |
| `IncidentDoc.type` | OPERATIONAL, FRESHNESS, VOLUME, SQL, FIELD, DATA_SCHEMA, CUSTOM |
| `IncidentSourceDoc.type` | MANUAL, ASSERTION_FAILURE |
| `IncidentStatusDoc.state` | ACTIVE, RESOLVED |
| `IncidentStatusDoc.stage` | TRIAGE, INVESTIGATION, WORK_IN_PROGRESS, FIXED, NO_ACTION_REQUIRED |
| `MLModelSourceCodeDoc.type` | TRAINING_PIPELINE_SOURCE_CODE, EVALUATION_PIPELINE_SOURCE_CODE, ML_MODEL_SOURCE_CODE |
| `McpServerDoc.transport` | HTTP, SSE, WEBSOCKET |
| `QueryDoc.language` | SQL, UNKNOWN |
| `RestApiDoc.method` | GET, POST, PUT, PATCH, DELETE, HEAD, OPTIONS, TRACE |
| `ServiceDefinitionDoc.format` | OPENAPI, GRAPHQL_SDL, GRPC_PROTO, ASYNCAPI, JSON_SCHEMA, OTHER |
| `ServiceDoc.lifecycle` | EXPERIMENTAL, PRODUCTION, DEPRECATED |
| `StructuredPropertyDoc.cardinality` | SINGLE, MULTIPLE |

**Values owned by the client**: the list is the one of its class. The class is given, since several
have similar names.

| Field | Class of the client |
|---|---|
| `AssertionActionDoc.type` | `AssertionActionTypeClass` |
| `AssertionAssertionDoc.operator`, `.metricOperator` | `AssertionStdOperatorClass` |
| `AssertionAssertionDoc.metric` | `FieldMetricTypeClass` |
| `AssertionAssertionDoc.changeType` | `AssertionValueChangeTypeClass` |
| `AssertionAssertionDoc.compatibility` | `SchemaAssertionCompatibilityClass` |
| `AssertionAssertionDoc.freshnessType` | `FreshnessAssertionTypeClass` |
| `AssertionAssertionDoc.scheduleType` | `FreshnessAssertionScheduleTypeClass` |
| `FixedIntervalDoc.unit` | `CalendarIntervalClass` |
| `AssertionAssertionDoc.sqlType` | `SqlAssertionTypeClass` |
| `AssertionDoc.sourceType` | `AssertionSourceTypeClass` |
| `ChartDoc.chartType` | `ChartTypeClass` |
| `DataPlatformDoc.type` | `PlatformTypeClass` |
| `DataProcessInstanceDoc.type` | `DataProcessTypeClass` |
| `MLFeatureDoc.dataType`, `MLPrimaryKeyDoc.dataType` | `MLFeatureDataTypeClass` |
| `OwnerEntry.type` | `OwnershipTypeClass` |
| `QueryDoc.source` | `QuerySourceClass` |
| `RunEventDoc.status` | `DataProcessRunStatusClass` |
| `SemanticFieldSpecDoc.semanticType` | `SemanticFieldTypeClass` |
| `StructuredPropertyDoc.valueType` | `AllowedTypes` (`datahub.api.entities.structuredproperties`) |
| every `env` | `FabricTypeClass` |

The same goes for the fields of raw aspects (Appendix B):

| Field | Class of the client |
|---|---|
| `EventGranularityDoc.unit` | `CalendarIntervalClass` |
| `PartitionSpecDoc.type` | `PartitionTypeClass` |
| `OperationDoc.operationType` | `OperationTypeClass` |
| `OperationDoc.sourceType` | `OperationSourceTypeClass` |
| `AssertionRunEventDoc.status` | `AssertionRunStatusClass` |
| `AssertionRunResultDoc.type` | `AssertionResultTypeClass` |
| `DataProcessInstanceRunEventDoc.status` | `DataProcessRunStatusClass` |
| `DataProcessInstanceRunResultDoc.type` | `RunResultTypeClass` |

The fields whose values are written in full above have a class too, and the test of REQ-202
covers them. Three values
of the client are refused on purpose: the assertion type `DATASET`, deprecated in favor of
`VOLUME`, and the volume types `INCREMENTING_SEGMENT_ROW_COUNT_TOTAL` and
`INCREMENTING_SEGMENT_ROW_COUNT_CHANGE`, whose segment has no field in the model.

`OwnerEntry.type` also refuses the URN of a custom ownership type. It was never documented, and only
the kinds built with the SDK emitted it correctly.

Two fields stay free text: `FineGrainedLineageDoc.operation`, on purpose, and
`GlossaryTermDoc.termSource`, for which the client defines no list.

## Appendix B - Raw aspect payloads

Read from `builders/raw_aspect.py`. All have a required `timestampMillis` and an optional
`partitionSpec` (`partition` required, `type`). `eventGranularity` has a required `unit` and an
optional `multiple`.

| `aspectName` | Reference | Required | Optional |
|---|---|---|---|
| `DATASET_PROFILE` | `dataset` | - | `eventGranularity`, `messageId`, `rowCount`, `columnCount`, `sizeInBytes`, `fieldProfiles[]` |
| `OPERATION` | `dataset` | `operationType`, `lastUpdatedTimestamp` | `eventGranularity`, `messageId`, `actor`, `customOperationType`, `numAffectedRows`, `affectedDatasets[]` (dataset references), `sourceType`, `customProperties`, `queries` |
| `DATASET_USAGE_STATISTICS` | `dataset` | - | `eventGranularity`, `messageId`, `uniqueUserCount`, `totalSqlQueries`, `topSqlQueries`, `userCounts[]` (`user`, `count` required, `userEmail`), `fieldCounts[]` (`fieldPath`, `count` required) |
| `ASSERTION_RUN_EVENT` | `assertionUrn` | `runId`, `asserteeUrn` | `status` (default `COMPLETE`), `result` (`type` required, `nativeResults`) |
| `DATA_PROCESS_INSTANCE_RUN_EVENT` | `dataProcessInstanceUrn` | `status` | `attempt`, `durationMillis`, `result` (`type` and `nativeResultType` required) |

`fieldProfiles[]`: `fieldPath` required; `uniqueCount`, `uniqueProportion`, `nullCount`,
`nullProportion`, `min`, `max`, `sampleValues`, `distinctValueFrequencies[]` (`value`, `frequency`
required).

`customProperties` and `nativeResults` are free-form zones, under the same rules as `properties`.

## Change Management

| Version | Date | Changes | Author |
|---------|------|---------|--------|
| 1.0 | 2026-12-24 | Initial specification. | David Ouagne |
| 1.1 | 2026-12-25 | Accepted. Limits of the receipt (REQ-608 to 611), 1.0.0 for REQ-701, exception to CON-002, delivery plan in 13 tickets. | David Ouagne |
| 1.2 | 2026-12-30 | Appendix B: `nativeResultType` is required, as the client's Avro schema demands. | David Ouagne |
| 1.3 | 2026-12-30 | Appendix A: the closed lists of raw aspects, for ticket 4. | David Ouagne |
| 1.4 | 2026-12-30 | Appendix A: seven fields it had missed, for ticket 4. | David Ouagne |
| 1.5 | 2026-12-31 | Appendix A: the class of each list owned by the client, and the values left out. `GlossaryTermDoc.termSource` leaves it: the client has no list. | David Ouagne |
| 1.6 | 2026-12-31 | VLD-004: another file order may move work units, for ticket 8. | David Ouagne |
| 1.7 | 2026-12-31 | REQ-609: several events can share the latest time (issue #347). | David Ouagne |
| 1.8 | 2026-12-31 | REQ-501: NaN and infinity are refused (issue #350). | David Ouagne |
| 1.9 | 2026-12-31 | REQ-604: files without any aspect, or an unusable path entry, give 2. REQ-609: events that share the latest time. | David Ouagne |
| 1.10 | 2026-12-31 | REQ-304: a column declared more than once (issue #354). | David Ouagne |
| 1.11 | 2026-12-31 | REQ-305, an exception to CON-002, and Appendix A: the schedule of a `FRESHNESS` assertion (issue #342). | David Ouagne |
| 1.12 | 2026-12-31 | REQ-105: the fields that an assertion doesn't use (issue #356). REQ-305 no longer ignores them. | David Ouagne |
| 1.13 | 2026-12-31 | REQ-306, an exception to CON-002: the values that the operator of an assertion takes. REQ-105 covers a value that it doesn't take (issue #358). | David Ouagne |
| 1.14 | 2027-01-01 | REQ-604: `strict_version` and a server out of the supported range give 2. REQ-606: the other aspects of the frozen versions aren't listed. | David Ouagne |
| 1.15 | 2027-01-01 | REQ-407: the numbers in another base, in any field (issue #361). | David Ouagne |
| 1.16 | 2027-01-01 | REQ-408: the type of allowed values. REQ-409: the values of frequencies (issue #362). | David Ouagne |
| 1.17 | 2027-01-01 | REQ-410: allowed values. REQ-411: cardinality. REQ-404 and 405: the aspect with an invalid value is left out (issue #364). | David Ouagne |
| 1.18 | 2027-01-01 | REQ-412: the dates with a time in structured properties. REQ-413: the format of a `date` property (issue #345). | David Ouagne |
| 1.19 | 2027-01-01 | REQ-414: the version of a structured property (issue #363). | David Ouagne |
| 1.20 | 2027-01-01 | REQ-701 delivered: strict is the default (issue #303). | David Ouagne |
