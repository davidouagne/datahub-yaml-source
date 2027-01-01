# datahub-yaml-source

A DataHub ingestion source that translates a tree of declarative YAML
("metadata as code") into the DataHub entities it describes, and emits them
to a DataHub server.

## Language

**Supported DataHub version**:
A version of the DataHub *server* (GMS) that this source is verified against
and guaranteed to work with. The announced range contains only verified
versions; an upcoming version joins it only after verification. The version
of the client library is not a commitment.
_Avoid_: DataHub version (ambiguous between server and client), acryl-datahub version

**Version check**:
The local, manual proof that a DataHub server minor keeps everything this
source emits: the test fixture is ingested into that server, and every aspect
the server accepted, read back from it, must still contain what was sent, and
the **Receipt** of that run must confirm everything.
Passing it is what admits a minor into the range of **Supported DataHub
versions**.
_Avoid_: Docker check, integration test, verification run

**Minimum server version**:
The oldest DataHub server minor that accepts a given entity type or aspect.
It equals the floor of the **Supported DataHub version** range unless a newer
kind or aspect declares a higher one. On an older supported server, what
needs a higher minimum is not emitted, and the run says so.
_Avoid_: per-kind floor, feature flag, version gate

**Release run**:
A run given a release version (`X.Y.Z`): besides what a normal run emits, it
gives every declared dataset a **Frozen version** for that release.
_Avoid_: tag run, versioned run

**Current version**:
A dataset as its YAML declares it today, under its own URN. It is the only
version that changes, and the one search and browsing show.
_Avoid_: latest version, stable version

**Frozen version**:
The state of a dataset at one release, under the dataset's URN suffixed with
`@X.Y.Z`, reached through the dataset's version history. A later run never
changes it, except a **Release run** of that same release.
_Avoid_: snapshot, copy, archive

**Settled frozen version**:
A **Frozen version** the server no longer counts as its version set's latest
(`isLatest` false): search doesn't show it. A **Release run** of its release
leaves its version properties as they are.
_Avoid_: done, finished

**Stuck frozen version**:
A **Frozen version** the server still counts as latest (`isLatest` true or
missing), so search shows it next to its **Current version**. Writing over it
doesn't free it: a **Release run** of its release repairs it, unlinking it
from its version set then writing it again (ADR-0008).
_Avoid_: broken, orphan

**Deferred aspect**:
An aspect the server validates against other entities it has already
committed, so a run emits it after everything else: a logical parent link
(checked against the schemas of both datasets) and a structured property
assignment (checked against the property's definition).
_Avoid_: late aspect, dependent aspect

**Commit wait**:
Before emitting its **Deferred aspects**, a run waits until the server shows
what they depend on: the columns named on both sides of each column link, the
definition of each assigned property. Only what the run itself emits is waited
for, only when its writes may reach the server out of order, and once per run.
_Avoid_: Schema wait (its former, narrower name), barrier, flush, sync

**Document problem**:
Something in a YAML document that the source can't translate as written: the file doesn't
parse, a key is repeated within a mapping, a field isn't in the **Input contract** or isn't
used by the type or the operator of its assertion, a value is outside its closed list or
doesn't have the form its field requires, a property, or the value of a frequency in a
profile, has an ambiguous scalar (an unquoted value that YAML rewrites, such as `1.10`), a
list or a mapping, a number without quotes is written in base 8, 16, 2 or 60 in any field
(such as `010` or `12:30`), a structured property has a value that its definition in the
scanned files doesn't allow (its type, such as `YYYY-MM-DD` for a date, its allowed values,
or how many it may have), or a date with a time that YAML rewrites, a column has an unknown
type, a dataset declares a column more than once, a reference names an entity declared
nowhere, a column is missing from the schema its dataset declares, a column link is skipped,
several documents declare the same entity, DataHub can't tell several timeseries events
apart, or the document fails to build. An **External dataset** never counts; any other
undeclared dataset does as a logical parent or as the target of a foreign key, and elsewhere
only once the user has said which datasets are external. A strict run, the default, fails on
any of them before it writes anything: at the first one found while loading, otherwise
listing them all. With strict turned off, a run reports each one and goes on.
_Avoid_: unresolved reference (one kind of it only), dangling error, invalid document

**Input contract**:
Everything a YAML document may contain, at any depth, as the models describe it. What
isn't in it is a **Document problem**.
_Avoid_: schema (the dataset's), validation rules

**Free-form zone**:
A mapping whose keys the user chooses, such as a dataset's `properties`: none of its
keys is unknown.
_Avoid_: extra fields

**Compile**:
To turn the loaded documents into the aspects they describe, or into **Document
problems**. It reads no server and no clock, so the same documents can be compiled again. What
a run adds around it isn't part of it: frozen versions, **Deferred aspects** emitted
last, stale entity removal.
_Avoid_: build (one document only), translate, emit

**Receipt**:
What the server holds of the aspects that the files compile to, one verdict each: *confirmed*
(read back, contains everything that was sent), *altered* (a value is missing or different)
or *missing* (not readable when the timeout ran out). A command issues it after the run, by
compiling the same files again and reading each aspect back; it never writes. What a run adds
to the compiled aspects gets no verdict, nor does what it skips below a **Minimum server
version**.
_Avoid_: verification report, **Version check** (that one admits a server minor), audit

**Path entry**:
One location listed in `path`: a local directory, an S3 prefix, or the URL of a
single file. It is *unusable* when it is missing (for an S3 prefix: no object
matches it), isn't a directory, can't be listed, can't be fetched, or has a glob in
its URL. That isn't a **Document problem**, since it isn't about a document, but a strict
run fails on it too, before it writes anything. With strict turned off, a run reports a
failure and still emits the other entries. A usable entry is *empty* when it holds no YAML file to
read, or only hidden ones: a warning, even in a strict run.
_Avoid_: root, input, source path

**External dataset**:
A dataset the scanned tree refers to without declaring it, because another source
ingests it. The user lists them; a tree that has none is self-contained.
_Avoid_: foreign dataset (the target of a foreign key), unknown dataset, missing dataset
