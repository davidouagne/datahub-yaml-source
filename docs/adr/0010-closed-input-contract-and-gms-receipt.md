# Closed input contract, and a receipt from the GMS

**Status**: accepted (2026-12-25)

## Context

Translation is deterministic, but it accepts input that no one described, and each case found
becomes one more fix. Seen on 0.13.0 (`d7ae0e8`):

- An unknown field was reported only at the top level of a document. `schema.fields[].descripton`
  or `container.shema` vanished without a word, even in a strict run.
- The payload of a raw aspect is never checked: `rowCuont` is lost.
- An unknown column type becomes `NullType` silently.
- About twenty fields documented as a fixed list of values are plain strings.
- YAML rewrites unquoted scalars before we see them: in `properties`, `1.10` becomes `1.1`, `0123`
  becomes `83`, `NO` becomes `False`.

The GMS can't make up for this. A field dropped before emission never reaches it. For what does
reach it, it rejects an unknown aspect on rest.li but silently trims an unknown field
([ADR-0007 §3](0007-datahub-version-support-policy.md)): "accepted" doesn't mean "kept".

## Decision

1. **Three steps, two contracts.**

   ```
   YAML ─[input contract]→ documents ─compile→ aspects ─deliver→ GMS ─[receipt]→ verdict
   ```

2. **The models are the whole input contract, at every depth.** Whatever they don't describe is a
   **Document problem**. The only free-form zones are named: `properties`, `hyperParameters`,
   `customHeaders`, the keys of `structuredProperties`, and `customProperties` and `nativeResults`
   in raw aspects. Raw aspect payloads get one model per supported `aspectName`. A fixed list of values is an
   enumeration in the model, so the JSON Schema shows it in the editor too.

3. **No silent conversion.** A scalar whose text YAML changes must be quoted in a free-form zone.
   An unknown column type is a Document problem. *Amendment (2027-01-01,
   [#361](https://github.com/davidouagne/datahub-yaml-source/issues/361))*: a number that YAML
   reads in base 8, 16, 2 or 60 must be quoted in any field, or written in base 10. *Amendment
   (2027-01-01, [#362](https://github.com/davidouagne/datahub-yaml-source/issues/362))*: the
   value of a frequency, in a dataset profile, follows the rule of the free-form zones. *Amendment
   (2027-01-01, [#345](https://github.com/davidouagne/datahub-yaml-source/issues/345))*: in
   `structuredProperties`, a date with a time is reported when its text changes. A number is compared with
   the type of its property only: `1.10` may be a number, so it isn't reported if the property is
   declared nowhere.

4. **Compiling is pure and total.** It reads no server and no clock, and gives either every aspect
   of a document or its problems. Each aspect is validated against the SDK's Avro schema there, so
   a bad value fails its document, not the run. *Amendment (2027-01-01,
   [#364](https://github.com/davidouagne/datahub-yaml-source/issues/364))*: one aspect can be left out
   alone, `structuredProperties` (see 5). Its document then gives its other aspects and a problem.

5. **The GMS is the authority on what only it can know**: persisted state, permissions, its own
   version, its validators. We don't copy those rules. *Amendment (2027-01-01,
   [#364](https://github.com/davidouagne/datahub-yaml-source/issues/364))*: the source may compare a
   value with a definition of the same YAML, never with the state of the server. So a structured
   property value is checked against the `valueType`, the `allowedValues` and the `cardinality` that
   the tree declares, and the aspect that has an invalid one isn't emitted: the server would refuse
   it with its whole batch, and other entities would lose theirs. *Amendment (2027-01-01,
   [#345](https://github.com/davidouagne/datahub-yaml-source/issues/345))*: one rule of the server is
   copied, the format of a `date` property, `YYYY-MM-DD`. It is part of what the type means, it is the
   same on every supported server, and breaking it has the same cost. What a URN must be stays
   up to the server. *Amendment (2027-01-01,
   [#363](https://github.com/davidouagne/datahub-yaml-source/issues/363))*: a second rule is
   copied, the format of the `version` of a structured property, 14 digits. Whether it is higher than
   the last one stays up to the server, which alone knows that one.

6. **The receipt gives each compiled aspect one verdict:**

   | Verdict | Meaning |
   |---|---|
   | `confirmed` | read back, contains everything that was sent |
   | `altered` | read back, but a value is missing or different |
   | `missing` | not readable when the timeout ran out: rejected, or not written yet |

   `containment_diffs()` and `read_back()` in `scripts/version_check.py` already do this
   comparison; they move into the package.

7. **The receipt is a separate command, run after the ingestion.** The source can't issue it: it
   finishes before its sink has flushed, and doesn't see the sink's callbacks. Since compiling is
   pure, the command compiles the same YAML again to know what to expect: nothing has to be stored
   between the two. It must read the same commit, with the same client version.

## Rollout

Requirements, acceptance criteria and tickets:
[`docs/specs/spec-design-closed-input-contract.md`](../specs/spec-design-closed-input-contract.md).

Strict is the default since 1.0.0 (agreed on 2026-12-25,
[#303](https://github.com/davidouagne/datahub-yaml-source/issues/303)). The option stays, to turn it off.

## Considered options

- **Rely on the GMS alone**: it never sees what was dropped before emission, and trims silently.
- **`extra="forbid"` now**: one typo would drop a whole document in a normal
  run. It fits a strict run only.
- **Read back inside the run**: impossible to do reliably before the sink has flushed.

## Consequences

- A strict run that passes today can fail after these changes, on metadata that was being lost.
- `altered` doesn't say who changed the value: the server, the UI or another source. Run the
  command right after the ingestion.
- Release runs read the server ([ADR-0008](0008-release-runs-read-the-server.md)), so their
  `versionProperties` stay out of the receipt at first.
- The receipt covers only what is compiled from the YAML, not what DataHub adds during the run. It
  refuses a recipe with transformers, which change aspects after the source.
