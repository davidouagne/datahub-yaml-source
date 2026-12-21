# GMS batch validation against persisted state: `logicalParent` field paths and structured-property definitions

Research date: 2026-12-21. Sources: the `datahub-project/datahub` repository (code, docs,
issues and PRs), read with `gh` and a read-only shallow clone of `master` at
[`740930b`](https://github.com/datahub-project/datahub/tree/740930b712ffcb2ba1b5b39bcbc4e054a71273df)
(2026-12-21). Nothing was posted to GitHub. GitHub Discussions are turned off for this
repository (`gh api repos/datahub-project/datahub --jq .has_discussions` → `false`), so there
are no discussions to search.

Code links are permalinks to one of these commits:

| Ref | Commit | Released |
|---|---|---|
| `v1.7.0` | [`7f81ccb`](https://github.com/datahub-project/datahub/tree/7f81ccbfe27b9acc947f5f600fcf9ddb72138a80) | 2026-08-04 |
| `v1.7.0.1` | [`e99431e`](https://github.com/datahub-project/datahub/tree/e99431ec510d7a2001f815c6bf70913c493af76e) | 2026-09-03 |
| `v1.10.0` | [`5944f58`](https://github.com/datahub-project/datahub/tree/5944f584b04a6514b6197c2ace02fa2321ebca9a) | 2026-12-11 |
| `master` | [`740930b`](https://github.com/datahub-project/datahub/tree/740930b712ffcb2ba1b5b39bcbc4e054a71273df) | (unreleased) |

Labels used below: **[Established]** means read directly in the cited source. **[Inferred]**
means my conclusion from established facts, not stated by upstream.

## Summary

| Question | Answer |
|---|---|
| **A. Already reported upstream?** | **Not as an issue.** No issue reports either behaviour. The closest item is PR [#18517](https://github.com/datahub-project/datahub/pull/18517). It describes exactly our `logicalParent` failure (column mapping written before the schema, "Field path '…' not found on parent dataset") and proposed skipping the check when `schemaMetadata` is absent. Its author closed it **unmerged** on 2026-09-08 without a stated reason. Nothing upstream covers the structured-property case. PR [#19369](https://github.com/datahub-project/datahub/pull/19369) (open) covers the general "one bad record fails the whole REST batch" problem, on the client side. |
| **B. Where are the validations?** | `LogicalParentFieldPathValidator` (added by PR [#18498](https://github.com/datahub-project/datahub/pull/18498), first shipped in **v1.7.0**). `StructuredPropertiesValidator` with `dropMissingPropertyValuesWithWarning=true`, the default (message added by PR [#17478](https://github.com/datahub-project/datahub/pull/17478), first shipped in **v1.6.0**). Both run at the proposal stage (`validateProposedAspects`), and both read **only persisted state** through `retrieverContext.getAspectRetriever()`, which GMS implements with `EntityService.getEntitiesV2`. |
| **C. Can batch items see each other?** | **Partly.** A validator receives the batch's items, but `AspectPayloadValidator` first keeps only the entity/aspect pairs the validator is registered for. Neither validator is registered for the aspect it depends on (`schemaMetadata`, `propertyDefinition`), so it never sees those items. There is no batch overlay on the `AspectRetriever`. In-batch chaining exists only for the *same* urn+aspect (`incrementBatchVersion`). Some newer validators do count same-batch writes as existing (`DataProductPropertiesParentValidator`, `RelationshipSettingsValidator`), so upstream already has a pattern for this. |
| **D. Documented atomicity / recommended mode?** | **No doc says that `ingestProposalBatch` is atomic, and none recommends an emit mode for dependent aspects.** In code, the Rest.li resource builds the batch with `.build(opContext)`, which throws on any validation exception, and maps that to 422 for the whole request (**[Established]**). The current sink docs describe partial saves only for proposals that *cannot be built*, and whole-request refusal only when *none* can be accepted. They leave out the case we hit: one validator failure refusing the request. |

---

## A. Upstream issues, PRs and discussions

### Search queries run

Run through `gh api -X GET search/issues -f q="repo:datahub-project/datahub <query>"` (issues and
PRs together, unless `is:issue`/`is:pr` is given):

- `"not found on child dataset"` (0 results) · `"not found on parent dataset"` (1) · `"Field path" logicalParent` · `logicalParent 422` · `logicalParent schemaField` · `LogicalParentFieldPathValidator` · `is:pr logicalParent "same batch"`
- `"no valid property assignments remain"` (0) · `"non-existent properties"` · `"Unexpected null value found"` (0) · `structured property definition batch` · `structured properties 422` · `structuredProperties propertyDefinition ingestion order` · `is:issue structured property "does not exist" ingest` · `is:issue structured properties Unprocessable` (0) · `is:issue structuredProperties "422"` · `is:issue propertyDefinition order emit` (0) · `is:pr structured property definition "same batch"` · `is:pr "propertyDefinition" "same batch"`
- `ingestProposalBatch 422` · `ingestProposalBatch atomic` · `ASYNC_BATCH` · `"same batch" validation` · `batch rejected validation` · `validator persisted aspect batch` · `is:issue ingestProposalBatch` · `is:issue batch "422" sink` · `is:issue "Unprocessable Entity" batch` (0) · `is:issue datahub-rest sink batch fails all` (0) · `is:issue logical parent column field path` (0) · `is:issue "Field path" not found`

Code search (`gh search code --repo datahub-project/datahub`) for the two error strings found
the source files listed in section B.

### Relevant results

| # | Type / state | Date | Summary | Relevance |
|---|---|---|---|---|
| [#18517](https://github.com/datahub-project/datahub/pull/18517) | PR, **closed unmerged** (closed by its author 2026-09-08, no reason given) | 2026-07-21 | "make logical-parent field-path validator lenient and gate-able". Problem 1 in its body: "a column mapping written **before** the dataset's schema is ingested (a legitimate out-of-order write) would fail with 'Field path not found'". It proposed skipping the check when `schemaMetadata` is absent, plus a flag `MCP_VALIDATION_LOGICAL_PARENT_FIELD_PATH`. A comment by the author (2026-08-25) reproduces `Field path 'col_a' not found on parent dataset …` on quickstart and calls it "purely a write-ordering artifact". | **Directly the `logicalParent` case**, but only for *across-request* ordering. It does not mention the same-batch case, and its fix would not cover a schema that is already persisted but older than the one in the batch. |
| [#18498](https://github.com/datahub-project/datahub/pull/18498) | PR, merged | 2026-07-20 | Logical-models UI. Introduced `LogicalParentFieldPathValidator`. | Origin of check 1. |
| [#18579](https://github.com/datahub-project/datahub/pull/18579) | PR, merged | 2026-07-23 | Extended `LogicalParentFieldPathValidator` and `StructuredPropertiesValidator` (among others) to PATCH writes. | Widens both checks. |
| [#19397](https://github.com/datahub-project/datahub/pull/19397) | PR, merged 2026-09-08 | 2026-08-24 | Perf: the field-path validator reads all referenced schemas in one batch fetch. | Still reads only persisted state (see B). |
| [#17478](https://github.com/datahub-project/datahub/pull/17478) | PR, merged | 2026-05-18 | "handle hard-deleted definitions on upsert and delete". Added `dropMissingPropertyValuesWithWarning` and the "no valid property assignments remain…" rejection. | Origin of check 2. It was designed for *hard-deleted* definitions. Its body never mentions definitions written in the same batch. |
| [#19369](https://github.com/datahub-project/datahub/pull/19369) | PR, **open** | 2026-08-21 | "fail only the records that cause a REST sink batch rejection". Its body says: "`ingestProposalBatch` rejects a request as a unit, so one invalid record failed every record batched with it". The sink would re-send record by record after a 4xx. | Upstream acknowledges whole-batch rejection, and proposes a client-side mitigation only. |
| [#20645](https://github.com/datahub-project/datahub/pull/20645) | PR, merged 2026-10-26 (in v1.10.0) | 2026-10-23 | MCE batch consumer dead-letters only failing proposals (`buildSkippingRejected`). Its body notes that a validator "can depend on the rest of the batch". | Per-proposal isolation exists, but only for the **Kafka consumer**, not for Rest.li `ingestProposalBatch`. |
| [#21458](https://github.com/datahub-project/datahub/pull/21458) | PR, merged 2026-12-04 (**not** in v1.10.0) | 2026-11-19 | Records proposals that *cannot be built* and reports them as `success; skipped N …`. | Partial saves only for construction failures (`IllegalArgumentException`), not validator failures. |
| [#21582](https://github.com/datahub-project/datahub/pull/21582) | PR, merged 2026-12-11 (**not** in v1.10.0) | 2026-11-24 | Python emitter/sink parse the skipped list. Adds `fail_on_rejected_proposals`. | Same scope as #21458. |
| [#20718](https://github.com/datahub-project/datahub/pull/20718) | PR, open | 2026-10-27 | Return 400 when no proposal can be ingested. Its body notes that "most validation errors … throw `ValidationException`, which already fails the request with 422". | Confirms 422 = whole-request failure on validator errors. |
| [#19096](https://github.com/datahub-project/datahub/pull/19096) | PR, open | 2026-08-10 | Surface empty invalid MCP batches. | Construction failures only. |
| [#21935](https://github.com/datahub-project/datahub/pull/21935) | PR, merged 2026-12-08 | 2026-12-05 | Sink reports each record of a failed async batch under its own URN. Its body says: "a rejected batch still fails every record in it". | Confirms client-visible whole-batch failure. |
| [#21307](https://github.com/datahub-project/datahub/pull/21307) | PR, merged (in v1.10.0) | 2026-11-16 | Validates the parent data product. Its body says: "a parent created in the same batch" is handled. | Upstream precedent for batch-aware existence checks (section C). |
| [#22166](https://github.com/datahub-project/datahub/pull/22166) | PR, merged 2026-12-17 (**not** in v1.10.0) | 2026-12-11 | Relationship types. Its body says: "a type written in the same batch still counts only if its stored status is live". | A second precedent, inside the structured-properties area. |
| [#21268](https://github.com/datahub-project/datahub/pull/21268) | PR, open | 2026-11-13 | Keeps column `logicalParent` links consistent on link/unlink. | Same area, different problem. |

**[Established]** No *issue* (as opposed to PR) in the repository matches either error message or
the same-batch scenario. No item mentions structured-property definitions written in the same batch
as their assignments.

## B. Where the validations live and what they read

### B1. `logicalParent` field path: `LogicalParentFieldPathValidator`

- **Class:** [`metadata-io/src/main/java/com/linkedin/metadata/aspect/validation/LogicalParentFieldPathValidator.java`](https://github.com/datahub-project/datahub/blob/5944f584b04a6514b6197c2ace02fa2321ebca9a/metadata-io/src/main/java/com/linkedin/metadata/aspect/validation/LogicalParentFieldPathValidator.java).
- **Introduced by:** commit [`80abae8`](https://github.com/datahub-project/datahub/commit/80abae87b1c9) / PR [#18498](https://github.com/datahub-project/datahub/pull/18498) (2026-07-20). **First release: v1.7.0.** `gh api repos/datahub-project/datahub/compare/v1.7.0...80abae87b1c9` returns `behind`, and `compare/v1.6.0...` returns `diverged`. The file does not exist at `v1.6.0.1` or `v1.6.0.5` (404). Later changes: [`c152d64`](https://github.com/datahub-project/datahub/commit/c152d64ae2eb) / #18579 (PATCH, in v1.7.0) and [`b5b7ca5`](https://github.com/datahub-project/datahub/commit/b5b7ca5e95d8) / #19397 (batched read, first in v1.8.0).
- **Stage:** `validateProposedAspects` (request time, before any write)
  ([v1.10.0 L60](https://github.com/datahub-project/datahub/blob/5944f584b04a6514b6197c2ace02fa2321ebca9a/metadata-io/src/main/java/com/linkedin/metadata/aspect/validation/LogicalParentFieldPathValidator.java#L60)). `validatePreCommitAspects` returns `Stream.empty()`.
- **Reads persisted state only [Established].** It reads through the retriever, never from the batch
  ([v1.10.0 L163-L168](https://github.com/datahub-project/datahub/blob/5944f584b04a6514b6197c2ace02fa2321ebca9a/metadata-io/src/main/java/com/linkedin/metadata/aspect/validation/LogicalParentFieldPathValidator.java#L163-L168)):

  ```java
  final Map<Urn, Map<String, Aspect>> aspects =
      AspectRetriever.getLatestAspectObjectsAcrossEntityTypes(
          retrieverContext.getAspectRetriever(),
          operationContext,
          datasetUrns,
          Set.of(SCHEMA_METADATA_ASPECT_NAME));
  ```

  A missing aspect becomes "no fields", and the item gets the exception
  ([L91-L98](https://github.com/datahub-project/datahub/blob/5944f584b04a6514b6197c2ace02fa2321ebca9a/metadata-io/src/main/java/com/linkedin/metadata/aspect/validation/LogicalParentFieldPathValidator.java#L91-L98)):
  `"Field path '%s' not found on %s dataset %s"`. In v1.7.0 the read was per dataset
  (`retrieverContext.getAspectRetriever().getLatestAspectObject(operationContext, datasetUrn, SCHEMA_METADATA_ASPECT_NAME)`,
  [v1.7.0 L182-L192](https://github.com/datahub-project/datahub/blob/7f81ccbfe27b9acc947f5f600fcf9ddb72138a80/metadata-io/src/main/java/com/linkedin/metadata/aspect/validation/LogicalParentFieldPathValidator.java#L182-L192)). The semantics are the same.
- **Registered only for `schemaField`/`logicalParent`, with no off switch [Established]:**
  [`SpringStandardPluginConfiguration.java` L1833-L1848 (master)](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/metadata-service/factories/src/main/java/com/linkedin/gms/factory/plugins/SpringStandardPluginConfiguration.java#L1833-L1848)
  is a plain `@Bean` with no `@ConditionalOnProperty`. `supportedEntityAspectNames` lists only
  `SCHEMA_FIELD_ENTITY_NAME`/`LOGICAL_PARENT_ASPECT_NAME`. The breaking-changes entry for #18579
  ([docs/how/breaking-changes.md L2983](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/docs/how/breaking-changes.md?plain=1#L2983))
  says individual validators can be disabled "via their `@ConditionalOnProperty` where available".
  This one has none. The flag proposed in #18517 was never merged: `master` `application.yaml`
  has only `logicalParent.platformValidation`.

### B2. Structured-property assignment: `StructuredPropertiesValidator` (plus `StructuredPropertiesAssignmentMutator`)

- **Where the observed message comes from [Established]:** `StructuredPropertiesValidator.validateProposedUpserts`, when `dropMissingPropertyValuesWithWarning` is true
  ([v1.7.0.1 L300-L319](https://github.com/datahub-project/datahub/blob/e99431ec510d7a2001f815c6bf70913c493af76e/metadata-io/src/main/java/com/linkedin/metadata/structuredproperties/validation/StructuredPropertiesValidator.java#L300-L319)):

  ```java
  if (noValidAssignmentsRemain && !missingPropertyUrns.isEmpty()) {
    exceptions.addException(
        i,
        String.format(
            "Structured properties write rejected for %s: no valid property assignments"
                + " remain after removing values for non-existent properties: %s",
            i.getUrn(), missingPropertyUrns));
  ```

  The same text is in `StructuredPropertiesAssignmentMutator.writeMutation` as an
  `IllegalArgumentException`
  ([master L108-L115](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/metadata-io/src/main/java/com/linkedin/metadata/structuredproperties/hooks/StructuredPropertiesAssignmentMutator.java#L108-L115)).
  The validator runs first, at request time. The mutator runs later, inside the write.
- **Default on [Established]:** `dropMissingPropertyValuesWithWarning: ${STRUCTURED_PROPERTIES_DROP_MISSING_PROPERTY_VALUES_WITH_WARNING:true}` (`application.yaml` at v1.7.0.1, line 1546).
  With `false` (strict), the same missing definition fails as `"Unexpected null value found for %s Structured Property Definition."`
  ([master L370-L378](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/metadata-io/src/main/java/com/linkedin/metadata/structuredproperties/validation/StructuredPropertiesValidator.java#L370-L378)).
  Either way the write is rejected. The flag only changes the message and lets *mixed* assignments through.
- **Introduced by:** commit [`1f8d143`](https://github.com/datahub-project/datahub/commit/1f8d143bf7c5) / PR [#17478](https://github.com/datahub-project/datahub/pull/17478) (2026-05-18). **First release: v1.6.0** (`compare/v1.6.0...1f8d143bf7c5` returns `behind`, and the message is absent at `v1.5.0.7`). The validator class itself dates from 2024 ([#10711](https://github.com/datahub-project/datahub/pull/10711)).
- **Reads persisted state only [Established].** Property definitions are fetched through the retriever
  ([v1.7.0.1 L684-L689](https://github.com/datahub-project/datahub/blob/e99431ec510d7a2001f815c6bf70913c493af76e/metadata-io/src/main/java/com/linkedin/metadata/structuredproperties/validation/StructuredPropertiesValidator.java#L684-L689)):

  ```java
  return aspectRetriever.getLatestAspectObjects(
      operationContext,
      validPropertyUrns,
      ImmutableSet.of(
          Constants.STATUS_ASPECT_NAME, STRUCTURED_PROPERTY_DEFINITION_ASPECT_NAME));
  ```

  A property counts as missing when the fetched map has no `propertyDefinition` for it
  ([`StructuredPropertyUtils.getMissingPropertyDefinitionUrns`, master L506-L518](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/entity-registry/src/main/java/com/linkedin/metadata/models/StructuredPropertyUtils.java#L506-L518)).
  The mutator's overload calls `aspectRetriever.entityExists(...)` and then `getLatestAspectObjects(...)`
  ([L525-L546](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/entity-registry/src/main/java/com/linkedin/metadata/models/StructuredPropertyUtils.java#L525-L546)).
- **Registered only for `structuredProperties` [Established]:**
  [factories L1407-L1424](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/metadata-service/factories/src/main/java/com/linkedin/gms/factory/plugins/SpringStandardPluginConfiguration.java#L1407-L1424)
  (`entityName(ALL)`, `aspectName(STRUCTURED_PROPERTIES_ASPECT_NAME)`).
- **Documented intent [Established]:** the structured-properties tutorial, section "Orphaned assignments and write behavior"
  ([docs/api/tutorials/structured-properties.md L1454-L1480](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/docs/api/tutorials/structured-properties.md?plain=1#L1454-L1480)),
  presents this as handling for **hard-deleted** definitions. Separately, the OpenAPI v2 example says
  "the structured property and the dataset must exist before executing this command"
  ([L758](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/docs/api/tutorials/structured-properties.md?plain=1#L758)).
  That is an existence precondition, but it says nothing about batches.

### B3. What the retriever reads [Established]

GMS wires `EntityServiceAspectRetriever` into the system operation context
([`SystemOperationContextFactory.java` L93-L94](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/metadata-service/factories/src/main/java/com/linkedin/gms/factory/context/SystemOperationContextFactory.java#L93-L94)).
Its `getLatestAspectObjects` is a plain read of stored aspects
([`EntityServiceAspectRetriever.java` L34-L54](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/metadata-io/src/main/java/com/linkedin/metadata/entity/EntityServiceAspectRetriever.java#L34-L54)):
`entityService.getEntitiesV2(op, entityName, urns, aspectNames, false)`. On `master`, proposal
validation reads are pinned to the primary DB "so a lagging replica cannot reject a write for an entity
that was just created"
([`AspectsBatchImpl.java` L500-L510](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/metadata-io/metadata-io-api/src/main/java/com/linkedin/metadata/entity/ebean/batch/AspectsBatchImpl.java#L500-L510)).
Upstream has therefore considered *cross-request* read-after-write for validators. Same-batch
read-after-write has no comparable handling.

### B4. Why the whole batch gets 422 [Established]

- `ingestProposalBatch` builds one `AspectsBatchImpl` from every proposal of the request and calls
  `.build(opContext)`. That runs `AspectsBatch.validateProposed` over all items and throws
  `ValidationException` if *any* item has an exception
  ([master `AspectsBatchImpl.java` L477-L526](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/metadata-io/metadata-io-api/src/main/java/com/linkedin/metadata/entity/ebean/batch/AspectsBatchImpl.java#L477-L526)):
  `if (!exceptions.isEmpty()) { throw new ValidationException(exceptions); }`.
- v1.7.0: `AspectResource` catches it and returns 422 for the request
  ([v1.7.0 `AspectResource.java` L309-L331](https://github.com/datahub-project/datahub/blob/7f81ccbfe27b9acc947f5f600fcf9ddb72138a80/metadata-service/restli-servlet-impl/src/main/java/com/linkedin/metadata/resources/entity/AspectResource.java#L309-L331)):
  `catch (ValidationException e) { throw new RestLiServiceException(HttpStatus.S_422_UNPROCESSABLE_ENTITY, e.getMessage()); }`.
- v1.10.0 and `master`: `RestliUtils.toTask` maps any `ValidationException` cause to 422 (403/412 for auth/precondition subtypes)
  ([v1.10.0 `RestliUtils.java` L63-L113](https://github.com/datahub-project/datahub/blob/5944f584b04a6514b6197c2ace02fa2321ebca9a/metadata-service/restli-servlet-impl/src/main/java/com/linkedin/metadata/resources/restli/RestliUtils.java#L63-L113)).
  `AspectResource` still calls `.build(opContext)`
  ([v1.10.0 L340-L344](https://github.com/datahub-project/datahub/blob/5944f584b04a6514b6197c2ace02fa2321ebca9a/metadata-service/restli-servlet-impl/src/main/java/com/linkedin/metadata/resources/entity/AspectResource.java#L340-L344);
  [master L374-L380](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/metadata-service/restli-servlet-impl/src/main/java/com/linkedin/metadata/resources/entity/AspectResource.java#L374-L380)).
- The per-proposal alternative `buildSkippingRejected` exists ([master L424-L456](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/metadata-io/metadata-io-api/src/main/java/com/linkedin/metadata/entity/ebean/batch/AspectsBatchImpl.java#L424-L456)).
  Its Javadoc scopes it to "a queue consumer whose batch holds unrelated proposals" (#20645), and the Rest.li resource does not use it.
- This validation runs on the request thread whether `async` is true or false. `async` only decides
  what happens after the batch is built (`_entityService.ingestProposal(opContext, batch, asyncBool)` comes after `.build`). **[Established]** from the same AspectResource lines.

**[Inferred]** Both observed failures follow from these facts. The dependent item is checked
against storage before any item of the request is written. So the `schemaMetadata` or
`propertyDefinition` in the same request cannot satisfy the check, and the single item exception
fails the whole request with 422. An earlier *pending* batch also cannot satisfy it while that
batch has not been committed. With `ASYNC_BATCH` several requests can be in flight concurrently,
and with `async=true` the earlier request is only queued to Kafka when it returns.

## C. Mechanisms for batch items to see each other

1. **Validators get the batch, filtered to their registered aspects [Established].**
   `AspectPayloadValidator.validateProposed` passes only items for which
   `shouldApply(changeType, urn, aspectName)` is true
   ([master `AspectPayloadValidator.java` L37-L47](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/entity-registry/src/main/java/com/linkedin/metadata/aspect/plugins/validation/AspectPayloadValidator.java#L37-L47)).
   `validatePreCommit` is filtered the same way (L55-L68). Neither validator in B is registered for
   `schemaMetadata` or `propertyDefinition`, so those items of the batch are filtered out before
   either validator runs.
2. **No batch overlay on `AspectRetriever` [Established for GMS's implementation].**
   `EntityServiceAspectRetriever` reads storage only (B3). I found no class that layers pending
   batch items over the retriever. Code search found no `BatchAspectRetriever` or similar. A
   repo-wide grep of `metadata-io` and `entity-registry` for "same batch" found only the
   validator-local handling listed in item 4.
3. **`ChangeMCP` previous aspect / in-batch chaining applies to the same urn+aspect only [Established].**
   `AspectsBatch.incrementBatchVersion` ("support inner-batch upserts") updates `latestAspects`, so a
   later item for the **same urn and aspect** sees the earlier one as its previous aspect
   ([master `AspectsBatch.java` L382-L416](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/entity-registry/src/main/java/com/linkedin/metadata/aspect/batch/AspectsBatch.java#L382-L416)).
   This runs in `toUpsertBatchItems` inside the write, after proposal validation, and it does not
   cover other entities' aspects. Our two dependencies are cross-entity (dataset `schemaMetadata`
   vs `schemaField` `logicalParent`, and `structuredProperty` `propertyDefinition` vs a dataset's
   `structuredProperties`).
4. **Upstream precedent: validators that count same-batch writes as existing [Established].**
   - `DataProductPropertiesParentValidator` (PR [#21307](https://github.com/datahub-project/datahub/pull/21307), in v1.10.0):
     "A parent written in the same batch counts as existing, so a parent and child can be created together"
     ([master L81-L91](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/metadata-io/src/main/java/com/linkedin/metadata/aspect/validation/DataProductPropertiesParentValidator.java#L81-L91)).
   - `RelationshipSettingsValidator` (PR [#22166](https://github.com/datahub-project/datahub/pull/22166), merged after v1.10.0) is registered for **both**
     `structuredPropertySettings` and the dependency `relationshipTypeInfo`
     ([factories L497-L520](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/metadata-service/factories/src/main/java/com/linkedin/gms/factory/plugins/SpringStandardPluginConfiguration.java#L497-L520)),
     and computes `writtenInBatch` from the batch
     ([master L277-L291](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/metadata-io/src/main/java/com/linkedin/metadata/structuredproperties/validation/RelationshipSettingsValidator.java#L277-L291)).
   - `PropertyDefinitionValidator` checks field-name collisions "within the same batch" (PR [#18533](https://github.com/datahub-project/datahub/pull/18533)).

   None of this is applied to `LogicalParentFieldPathValidator` or `StructuredPropertiesValidator`.

**[Inferred]** An upstream fix could follow the `RelationshipSettingsValidator` pattern. It would
register each validator for its dependency aspect (`dataset`/`schemaMetadata`;
`structuredProperty`/`propertyDefinition`) and overlay the batch's proposed values on the
retriever results. This is my suggestion. Upstream has not proposed it.

## D. Official documentation on atomicity and emit mode

- **[Established] No doc says that `ingestProposalBatch` is atomic, and none says that a single
  validation failure rejects the request.** The `datahub-rest` sink docs ("Writes rejected by the
  server",
  [metadata-ingestion/sink_docs/datahub.md L98-L116](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/metadata-ingestion/sink_docs/datahub.md?plain=1#L98-L116))
  say that DataHub "can save a request of writes without the ones it cannot accept, for example a
  dataset whose environment is not a known value". They also say: "When DataHub can accept none of
  the writes of a request, it refuses the request, and nothing of it is saved." They add that with
  `endpoint: OPENAPI` "a request that contains a rejected write fails as a whole".
  **[Inferred]** These docs describe the Rest.li path as partial, but the partial behaviour applies
  only to proposals that fail *construction* (#21458). A proposal that fails a *validator* still
  refuses the entire Rest.li request (B4). The docs do not cover that case.
- **[Established]** `docs/advanced/mcp-mcl.md` calls the aspect "the atomic unit of write"
  ([L13](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/docs/advanced/mcp-mcl.md?plain=1#L13)),
  and `docs/advanced/writing-mcps.md` calls an MCP "an atomic unit of change"
  ([L9](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/docs/advanced/writing-mcps.md?plain=1#L9)).
  The v1.10.0+ breaking-changes entry for [#21356](https://github.com/datahub-project/datahub/pull/21356) says that "An MCE is no longer written all-or-nothing"
  ([breaking-changes.md L1210](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/docs/how/breaking-changes.md?plain=1#L1210)).
  None of these addresses multi-MCP batch requests.
- **[Established] No doc recommends an emission mode or ordering for dependent aspects.** The
  `EmitMode` comments
  ([emit_mode.py](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/metadata-ingestion/src/datahub/emitter/emit_mode.py))
  cover consistency with SQL and Elasticsearch, not ordering between proposals. The sink's
  `respect_mcp_sync_marker`
  ([sink_docs/datahub.md L89-L94](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/metadata-ingestion/sink_docs/datahub.md?plain=1#L89-L94))
  only upgrades a batch to `async=false`. Since validation runs before the async/sync split (B4),
  **[Inferred]** it would not help here. The only related guidance is the "must exist before
  executing this command" note in the structured-properties tutorial (B2).

## For the upstream report

**Recommendation: file a new issue and link the closed PR #18517 from it. Optionally also comment on
the open PR #19369.**

- No issue exists for either behaviour (section A). The only matching item, #18517, is a **closed** PR.
  It covered across-request ordering for `logicalParent` only, and a comment there would probably go
  unread. One new issue covering both validators is the cleanest report: the root cause is the same
  ("proposal-stage validators check only persisted state, so they reject same-request
  dependencies, and the error fails the whole Rest.li batch").
- A short comment on #19369 could point to the new issue. That PR's per-record retry would not
  recover these records: re-sent one by one, the dependent record still fails if its dependency is
  sent later or concurrently.

Facts the report can cite (all **[Established]** above):

1. `LogicalParentFieldPathValidator` (PR #18498, since v1.7.0) reads `schemaMetadata` only through
   `retrieverContext.getAspectRetriever()` ([v1.10.0 L163-L168](https://github.com/datahub-project/datahub/blob/5944f584b04a6514b6197c2ace02fa2321ebca9a/metadata-io/src/main/java/com/linkedin/metadata/aspect/validation/LogicalParentFieldPathValidator.java#L163-L168)).
   It is registered only for `schemaField`/`logicalParent`, and it has no config toggle.
2. `StructuredPropertiesValidator` (message from PR #17478, since v1.6.0; on by default through
   `STRUCTURED_PROPERTIES_DROP_MISSING_PROPERTY_VALUES_WITH_WARNING=true`) reads `propertyDefinition` only
   through the retriever ([v1.7.0.1 L684-L689](https://github.com/datahub-project/datahub/blob/e99431ec510d7a2001f815c6bf70913c493af76e/metadata-io/src/main/java/com/linkedin/metadata/structuredproperties/validation/StructuredPropertiesValidator.java#L684-L689)).
   The documented purpose is hard-deleted definitions.
3. `AspectPayloadValidator` filters the batch to registered aspects before calling the validator
   ([L37-L47](https://github.com/datahub-project/datahub/blob/740930b712ffcb2ba1b5b39bcbc4e054a71273df/entity-registry/src/main/java/com/linkedin/metadata/aspect/plugins/validation/AspectPayloadValidator.java#L37-L47)).
4. Rest.li `ingestProposalBatch` uses `.build(opContext)`, and any item exception becomes a 422 for the
   whole request ([v1.7.0](https://github.com/datahub-project/datahub/blob/7f81ccbfe27b9acc947f5f600fcf9ddb72138a80/metadata-service/restli-servlet-impl/src/main/java/com/linkedin/metadata/resources/entity/AspectResource.java#L309-L331),
   [v1.10.0](https://github.com/datahub-project/datahub/blob/5944f584b04a6514b6197c2ace02fa2321ebca9a/metadata-service/restli-servlet-impl/src/main/java/com/linkedin/metadata/resources/restli/RestliUtils.java#L63-L113)).
   This is independent of `async`.
5. Precedent for a fix: `DataProductPropertiesParentValidator` and `RelationshipSettingsValidator`
   already count same-batch writes as existing (section C4).
6. Docs gap: the sink docs describe partial saves and refusal only when none can be accepted. No doc
   states that a validator failure refuses the whole request, or says how to order dependent aspects (D).
7. Our observations: GMS v1.7.0 and v1.10.0 for `logicalParent`, and v1.7.0.1 for structured
   properties. Add a minimal reproduction: one `ingestProposalBatch` with `schemaMetadata` and a
   column `logicalParent`, or with `propertyDefinition` and a `structuredProperties` assignment. Each
   succeeds when sent as two sequential requests.

## Reproduction (added 2026-12-21)

A standalone script with the `acryl-datahub` SDK (1.9.0.4), no project code, sent each case to a
fresh GMS as one `emit_mcps` call (`ingestProposalBatch`), then as a control in two calls, the
dependency persisted (`SYNC_PRIMARY`) before the dependent was sent:

| Case | One request (dependency + dependent) | Two requests |
|---|---|---|
| Two `schemaMetadata` + one column `logicalParent` | **422**, all 3 proposals refused: `Field path 'patient_id' not found on child dataset …`, `Field path 'id' not found on parent dataset …` | accepted |
| `propertyDefinition` + a `structuredProperties` assignment | **422**, both proposals refused: `no valid property assignments remain after removing values for non-existent properties: [urn:li:structuredProperty:…]` | accepted |

Same result on GMS v1.7.0.1 and v1.9.0. This confirms facts 1 to 4 above on a running server.

Not verified: the Kafka MCE consumer's re-validation behaviour for `async=true`.
