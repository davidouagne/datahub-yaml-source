"""Frozen dataset versions for a release run (`release_version` in the recipe; issue #206).

A release run emits everything a normal run does, plus, for every dataset
declared in the scanned files:

- a **frozen version**: a copy of every aspect the run emits for the dataset
  (and for its columns' `schemaField` entities), under the URN of the same
  dataset named `<name>@<X.Y.Z>`. Inside the copy, every reference to a
  dataset declared in the same run (logical parent, lineage, foreign keys,
  column URNs) points at that dataset's frozen version of the same release,
  so a frozen view still reads its own frozen tables and logical model. Only
  values that are URNs are rewritten: free text (descriptions, custom
  properties) is copied as is.
- `versionProperties` on the frozen version (label `X.Y.Z`) and on the
  dataset itself (the **current version**, label `current_version_label`),
  both in one version set per dataset.

The version set's URN is derived from the dataset's URN, so every run finds
the same set without reading the server. The server creates the set's
`versionSetProperties` itself on the first `versionProperties` it receives,
and keeps `isLatest` on the highest `sortId`: the current version gets one
above every release number, so search and container browsing, which only
show a set's latest member, keep showing the current version. Frozen
versions are reached through the dataset's version history.

The server only recomputes `isLatest` on the members that gain or lose the
latest place: a frozen version that arrives below the current version never
gets `isLatest: false`, and search then shows it too. So the current version
first steps aside (lowest `sortId`), the frozen version is written and takes
the latest place, and the current version takes it back: every frozen
version loses the latest place once and is hidden from search. It also holds
when an older release is run again. In between, for the few writes of one
dataset, search shows that frozen version instead of the current one. These
writes touch two URNs and must reach the server in order: a `datahub-rest`
sink must run in `mode: SYNC` (checked at start-up by the source).

The server sets each member's `isLatest` asynchronously, after each write, and
these writes can outrun it: writing to a server, the run first reads whether a
frozen version is already settled, and writes its versionProperties only when
it is new or stuck, then repaired (see `FrozenVersionCheck`, ADR-0008).

Columns aren't versioned: search would show every frozen version's columns
next to the current ones, one more copy per release. Every column of a frozen
version that the run names (its schema's fields, its own column entities,
lineage and logical-parent endpoints) is therefore marked removed
(`status.removed`), which hides it from search, including column entities the
server creates by itself. They keep their aspects, so the frozen version
still links each column to its frozen logical model.

Only datasets are frozen: of the kinds this source emits with a declared
identity, they are the ones whose URN can carry a version suffix and that
every supported server versions.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from itertools import groupby
from typing import TYPE_CHECKING, Any

from datahub.configuration.common import ConfigurationError
from datahub.emitter.mce_builder import make_schema_field_urn
from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.ingestion.api.source import SourceReport
from datahub.ingestion.api.workunit import MetadataWorkUnit
from datahub.metadata.schema_classes import (
    StatusClass,
    VersioningSchemeClass,
    VersionPropertiesClass,
    VersionTagClass,
)
from datahub.metadata.urns import DatasetUrn, SchemaFieldUrn, VersionSetUrn

from datahub_yaml_source.catalog import Catalog
from datahub_yaml_source.delivery import Delivery

if TYPE_CHECKING:
    from datahub_yaml_source.yaml_source_report import YamlSourceReport

# X.Y.Z, ASCII digits, no leading zero: one release, one URN, one sortId.
_RELEASE_VERSION = re.compile(r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)")

# Sorts above every release's sortId: the current version stays latest.
CURRENT_SORT_ID = "~"
# Sorts below every release's sortId: the current version steps aside.
STEP_ASIDE_SORT_ID = "!"

UNFROZEN_WARNING_TITLE = "Release run: not frozen"
FROZEN_VERSION_CHECK_WARNING_TITLE = "Release run: frozen version not checked"


@dataclass(frozen=True)
class Release:
    """A release run's version (X.Y.Z) and the current version's label."""

    version: str
    current_label: str


class FrozenVersionCheck:
    """Reads, once per dataset, whether its frozen version's versionProperties must be written.

    The server sets each member's isLatest asynchronously, after each write, and three
    writes in a row outrun it when they rewrite a frozen version that already exists (a
    release run again: every frozen version ended with isLatest true, measured on DataHub
    1.7.0). Such a **stuck** frozen version never comes back, whatever is written over it.
    So, per frozen version:

    - none yet: write (the first run of a release, correct in every run measured);
    - **settled** (isLatest false): its versionProperties are not written again;
    - stuck (isLatest true or missing, so shown by search): **repaired**, that is unlinked
      from its version set, which removes its versionProperties at once, then written like
      a new one.

    One read per dataset and no wait (issue #209, ADR-0008): the unlink reuses the version
    set that read returned. A read or an unlink the server fails is one warning on the
    report, and the versionProperties are written anyway, as before 0.8.1: the run goes
    on, and the warning names the frozen version search may still show. Settled and
    repaired frozen versions are counted on the report as they happen.
    """

    def __init__(self, catalog: Catalog, report: YamlSourceReport) -> None:
        self._catalog = catalog
        self._report = report

    def must_write(self, frozen_version: str) -> bool:
        try:
            properties = self._catalog.read(frozen_version, VersionPropertiesClass)
        except Exception as e:
            self._warn("could not be read", frozen_version, e)
            return True
        if properties is None:
            return True
        if properties.isLatest is False:
            self._report.release_versions_settled += 1
            return False
        try:
            self._catalog.unlink_frozen_version(frozen_version, properties.versionSet)
        except Exception as e:
            self._warn("could not be unlinked from its version set", frozen_version, e)
            return True
        self._report.release_versions_repaired += 1
        return True

    def _warn(self, failure: str, frozen_version: str, error: Exception) -> None:
        self._report.warning(
            title=FROZEN_VERSION_CHECK_WARNING_TITLE,
            message=f"The frozen version's versionProperties {failure}: they are written "
            "again, and search may still show this frozen version.",
            context=f"{frozen_version}: {type(error).__name__}: {error}",
        )


def release_sort_id(release_version: str) -> str:
    """The sortId of `release_version`, zero-padded so that lexicographic order
    is release order (1.10.0 > 1.9.0). Raises ValueError unless it is X.Y.Z."""
    match = _RELEASE_VERSION.fullmatch(release_version)
    if match is None:
        raise ValueError(f"must be X.Y.Z (digits only, no leading zero), got {release_version!r}")
    return ".".join(f"{int(part):06d}" for part in match.groups())


def check_release_delivery(delivery: Delivery) -> None:
    """Fail when a release run's writes may stop midway, or reach the server out of order.

    A preview stops after its first work units: possibly after a dataset stepped aside
    for its frozen version and before it takes the latest place back, which would leave
    search showing the frozen version instead of the dataset. Out of order, the step-aside
    writes could leave a frozen version in search too.
    """
    if delivery.may_stop_midway:
        raise ConfigurationError(
            "'release_version' can't be used in a preview: it writes only the first work "
            "units, and could stop between the writes of one dataset's versions. Use "
            "'--dry-run' to check a release run without writing."
        )
    if delivery.may_reorder_writes:
        raise ConfigurationError(
            "'release_version' needs a sink that writes in emission order: declare "
            f"a 'datahub-rest' sink with 'mode: SYNC' ({delivery.sink_description})."
        )


def frozen_dataset_urn(dataset_urn: str, release_version: str) -> str:
    """URN of `dataset_urn`'s frozen version for `release_version`."""
    urn = DatasetUrn.from_string(dataset_urn)
    return DatasetUrn(urn.platform, f"{urn.name}@{release_version}", urn.env).urn()


def version_set_urn(dataset_urn: str) -> str:
    """The version set of `dataset_urn`, derived from its URN alone."""
    digest = hashlib.md5(dataset_urn.encode(), usedforsecurity=False).hexdigest()
    return VersionSetUrn(digest, "dataset").urn()


def _version_properties(dataset_urn: str, label: str, sort_id: str) -> VersionPropertiesClass:
    return VersionPropertiesClass(
        versionSet=version_set_urn(dataset_urn),
        version=VersionTagClass(versionTag=label),
        sortId=sort_id,
        versioningScheme=VersioningSchemeClass.LEXICOGRAPHIC_STRING,
    )


class _FrozenUrns:
    """The declared datasets of a release run, and their frozen URNs."""

    def __init__(self, dataset_urns: Iterable[str], release_version: str) -> None:
        self._frozen = {urn: frozen_dataset_urn(urn, release_version) for urn in dataset_urns}
        # A dataset URN ends with ')', so it can't be a prefix of another one:
        # one alternation (longest first, for determinism) finds them all,
        # also inside another URN (a column's, a lineage edge's).
        self._pattern = (
            re.compile("|".join(re.escape(u) for u in sorted(self._frozen, key=len, reverse=True)))
            if self._frozen
            else None
        )

    @property
    def declared(self) -> set[str]:
        return set(self._frozen)

    def frozen_columns(self, frozen_urn: str, aspect_name: str | None, aspect: Any) -> set[str]:  # noqa: ANN401 -- a JSON tree
        """Every column of a frozen version that a frozen workunit names.

        The workunit's own entity when it is a column, the fields of a frozen
        `schemaMetadata`, and every column URN in the aspect (lineage edges,
        logical parents). The server, or an action such as documentation
        propagation, may create those column entities on its own: each one is
        hidden, not only the columns this source emits.
        """
        frozen = set(self._frozen.values())
        found = {frozen_urn} if self._column_of(frozen_urn, frozen) else set()
        if aspect_name == "schemaMetadata" and frozen_urn in frozen:
            found |= {
                make_schema_field_urn(frozen_urn, field["fieldPath"])
                for field in aspect.get("fields", [])
            }
        stack = [aspect]
        while stack:
            value = stack.pop()
            if isinstance(value, dict):
                stack.extend(value.values())
            elif isinstance(value, list):
                stack.extend(value)
            elif isinstance(value, str) and self._column_of(value, frozen):
                found.add(value)
        return found

    @staticmethod
    def _column_of(urn: str, frozen: set[str]) -> bool:
        return (
            urn.startswith(f"urn:li:{SchemaFieldUrn.ENTITY_TYPE}:")
            and SchemaFieldUrn.from_string(urn).parent in frozen
        )

    def owner_of(self, entity_urn: str) -> str | None:
        """The declared dataset this entity belongs to: itself, or a column's dataset."""
        if entity_urn in self._frozen:
            return entity_urn
        if entity_urn.startswith(f"urn:li:{SchemaFieldUrn.ENTITY_TYPE}:"):
            parent = SchemaFieldUrn.from_string(entity_urn).parent
            if parent in self._frozen:
                return parent
        return None

    def rewrite_urn(self, urn: str) -> str:
        """`urn` with every declared dataset URN in it replaced by its frozen URN."""
        if self._pattern is None:
            return urn
        return self._pattern.sub(lambda m: self._frozen[m.group(0)], urn)

    def rewrite_values(self, value: Any) -> Any:  # noqa: ANN401 -- a JSON tree
        """A copy of the JSON tree `value` in which every URN string is rewritten."""
        if isinstance(value, dict):
            return {key: self.rewrite_values(item) for key, item in value.items()}
        if isinstance(value, list):
            return [self.rewrite_values(item) for item in value]
        if isinstance(value, str) and value.startswith("urn:li:"):
            return self.rewrite_urn(value)
        return value


def add_frozen_versions(
    stream: Iterable[MetadataWorkUnit],
    dataset_urns: Iterable[str],
    release: Release,
    report: SourceReport,
    check: FrozenVersionCheck | None = None,
) -> Iterator[MetadataWorkUnit]:
    """Yield `stream` unchanged, plus the frozen versions and `versionProperties`.

    Consecutive workunits of one entity stay together, and so do the frozen
    workunits made from them, which follow them: DataHub computes an entity's browse path from
    such a group, and would ignore the one in the stream if it came apart
    (issue #365). The emission order (a dataset's schema before its columns'
    logical parents) holds for the frozen versions too. `versionProperties` of
    a dataset and of its frozen version follow the dataset's first group, in
    the order the module docstring explains. Whatever can't be frozen is
    reported, never dropped silently.

    `check` (when writing to a server) tells, per dataset, whether those writes are
    needed, and repairs a stuck frozen version first.
    """
    sort_id = release_sort_id(release.version)
    frozen_urns = _FrozenUrns(dataset_urns, release.version)
    versioned: set[str] = set()
    hidden_columns: set[str] = set()
    not_copied: set[str] = set()

    for urn, group in groupby(stream, key=MetadataWorkUnit.get_urn):
        workunits = list(group)
        yield from workunits
        owner = frozen_urns.owner_of(urn)
        if owner is None:
            continue
        frozen_urn = frozen_urns.rewrite_urn(urn)
        copied = False
        to_hide: set[str] = set()
        for wu in workunits:
            metadata = wu.metadata
            if not isinstance(metadata, MetadataChangeProposalWrapper) or metadata.aspect is None:
                # Every builder emits aspect wrappers today; anything else would
                # need its own copy logic.
                not_copied.add(urn)
                continue
            copied = True
            frozen_aspect = frozen_urns.rewrite_values(metadata.aspect.to_obj())
            to_hide |= frozen_urns.frozen_columns(frozen_urn, metadata.aspectName, frozen_aspect)
            # A frozen column's status is the hidden one below, never its original's.
            if not (urn != owner and metadata.aspectName == "status"):
                yield MetadataChangeProposalWrapper(
                    entityUrn=frozen_urn,
                    aspect=type(metadata.aspect).from_obj(frozen_aspect),
                    changeType=metadata.changeType,
                ).as_workunit()
        for column in sorted(to_hide - hidden_columns):
            hidden_columns.add(column)
            yield MetadataChangeProposalWrapper(
                entityUrn=column, aspect=StatusClass(removed=True)
            ).as_workunit()
        if copied and owner not in versioned:
            versioned.add(owner)
            # The dataset gets two versionProperties workunits: the default id
            # (urn + aspect name) would repeat, so the first one has its own.
            frozen_version = frozen_dataset_urn(owner, release.version)
            if check is not None and not check.must_write(frozen_version):
                continue
            yield MetadataWorkUnit(
                id=f"{owner}-versionProperties-step-aside",
                mcp=MetadataChangeProposalWrapper(
                    entityUrn=owner,
                    aspect=_version_properties(owner, release.current_label, STEP_ASIDE_SORT_ID),
                ),
            )
            yield MetadataChangeProposalWrapper(
                entityUrn=frozen_version,
                aspect=_version_properties(owner, release.version, sort_id),
            ).as_workunit()
            yield MetadataChangeProposalWrapper(
                entityUrn=owner,
                aspect=_version_properties(owner, release.current_label, CURRENT_SORT_ID),
            ).as_workunit()

    for urn in sorted(not_copied):
        report.warning(
            title=UNFROZEN_WARNING_TITLE,
            message="Metadata that isn't an aspect wrapper was not copied into the frozen version.",
            context=urn,
        )
    for urn in sorted(frozen_urns.declared - versioned):
        report.warning(
            title=UNFROZEN_WARNING_TITLE,
            message="A declared dataset emitted nothing this run: it has no frozen version.",
            context=urn,
        )
