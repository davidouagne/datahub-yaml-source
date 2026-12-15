"""Frozen dataset versions for a release run (`release_version` in the recipe).

A release run emits everything a normal run does, plus, for every dataset
declared in the scanned files:

- a **frozen version**: a copy of every aspect the run emits for the dataset
  (and for its columns' `schemaField` entities), under the URN of the same
  dataset named `<name>@<X.Y.Z>`. Inside the copy, every reference to a
  dataset declared in the same run (logical parent, lineage, foreign keys,
  column URNs) points at that dataset's frozen version of the same release,
  so a frozen view still reads its own frozen tables and logical model.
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
dataset, search shows that frozen version instead of the current one.

Columns aren't versioned: search would show every frozen version's columns
next to the current ones, one more copy per release. A frozen version's
columns (`schemaField` entities) are therefore marked removed
(`status.removed`), which hides them from search. They keep their aspects,
so the frozen version still links each column to its frozen logical model.

Only datasets are frozen: of the kinds this source emits with a declared
identity, they are the ones whose URN can carry a version suffix and that
every supported server versions.
"""

from __future__ import annotations

import hashlib
import json
import re
from collections.abc import Iterable, Iterator

from datahub.emitter.mcp import MetadataChangeProposalWrapper
from datahub.ingestion.api.workunit import MetadataWorkUnit
from datahub.metadata.schema_classes import (
    GenericAspectClass,
    MetadataChangeProposalClass,
    StatusClass,
    VersioningSchemeClass,
    VersionPropertiesClass,
    VersionTagClass,
)
from datahub.metadata.urns import DatasetUrn, VersionSetUrn

RELEASE_VERSION_PATTERN = re.compile(r"^(\d+)\.(\d+)\.(\d+)$")

# Sorts above every `_release_sort_id()`: the current version stays latest.
CURRENT_SORT_ID = "~"
# Sorts below every `_release_sort_id()`: the current version steps aside.
STEP_ASIDE_SORT_ID = "!"


def frozen_dataset_urn(dataset_urn: str, release_version: str) -> str:
    """URN of `dataset_urn`'s frozen version for `release_version`."""
    urn = DatasetUrn.from_string(dataset_urn)
    return DatasetUrn(urn.platform, f"{urn.name}@{release_version}", urn.env).urn()


def version_set_urn(dataset_urn: str) -> str:
    """The version set of `dataset_urn`, derived from its URN alone."""
    digest = hashlib.md5(dataset_urn.encode(), usedforsecurity=False).hexdigest()
    return VersionSetUrn(digest, "dataset").urn()


def _release_sort_id(release_version: str) -> str:
    """Zero-padded, so that lexicographic order is release order (1.10.0 > 1.9.0)."""
    match = RELEASE_VERSION_PATTERN.match(release_version)
    if match is None:
        raise ValueError(f"release version must be X.Y.Z, got {release_version!r}")
    return ".".join(f"{int(part):06d}" for part in match.groups())


def _version_properties(dataset_urn: str, label: str, sort_id: str) -> VersionPropertiesClass:
    return VersionPropertiesClass(
        versionSet=version_set_urn(dataset_urn),
        version=VersionTagClass(versionTag=label),
        sortId=sort_id,
        versioningScheme=VersioningSchemeClass.LEXICOGRAPHIC_STRING,
    )


class _Rewriter:
    """Replaces every declared dataset URN by its frozen URN, also inside other URNs."""

    def __init__(self, dataset_urns: Iterable[str], release_version: str) -> None:
        self._frozen = {urn: frozen_dataset_urn(urn, release_version) for urn in dataset_urns}
        # A dataset URN ends with ')', so it can't be a prefix of another one:
        # one alternation, longest first for determinism, is enough.
        self._pattern = (
            re.compile("|".join(re.escape(u) for u in sorted(self._frozen, key=len, reverse=True)))
            if self._frozen
            else None
        )

    def owner_of(self, entity_urn: str) -> str | None:
        """The declared dataset this entity belongs to (itself, or a column's dataset)."""
        if entity_urn in self._frozen:
            return entity_urn
        if entity_urn.startswith("urn:li:schemaField:(") and self._pattern is not None:
            match = self._pattern.match(entity_urn, len("urn:li:schemaField:("))
            if match is not None:
                return match.group(0)
        return None

    def __call__(self, text: str) -> str:
        if self._pattern is None:
            return text
        return self._pattern.sub(lambda m: self._frozen[m.group(0)], text)


def _frozen_copy(wu: MetadataWorkUnit, rewrite: _Rewriter) -> MetadataWorkUnit | None:
    metadata = wu.metadata
    if isinstance(metadata, MetadataChangeProposalWrapper) and metadata.aspect is not None:
        aspect = type(metadata.aspect).from_obj(
            json.loads(rewrite(json.dumps(metadata.aspect.to_obj())))
        )
        return MetadataChangeProposalWrapper(
            entityUrn=rewrite(metadata.entityUrn or ""),
            aspect=aspect,
            changeType=metadata.changeType,
        ).as_workunit()
    if isinstance(metadata, MetadataChangeProposalClass) and metadata.aspect is not None:
        value = metadata.aspect.value
        text = value.decode() if isinstance(value, bytes) else value
        return MetadataWorkUnit(
            id=f"{wu.id}-frozen",
            mcp_raw=MetadataChangeProposalClass(
                entityType=metadata.entityType,
                entityUrn=rewrite(metadata.entityUrn or ""),
                changeType=metadata.changeType,
                aspectName=metadata.aspectName,
                aspect=GenericAspectClass(
                    value=rewrite(text).encode(), contentType=metadata.aspect.contentType
                ),
            ),
        )
    return None


def add_frozen_versions(
    stream: Iterable[MetadataWorkUnit],
    dataset_urns: Iterable[str],
    release_version: str,
    current_version_label: str,
) -> Iterator[MetadataWorkUnit]:
    """Yield `stream` unchanged, plus the frozen versions and `versionProperties`.

    Each frozen workunit follows its original, so the emission order (a
    dataset's schema before its columns' logical parents) holds for the frozen
    versions too. `versionProperties` of a dataset and of its frozen version
    follow the dataset's first workunit, in the order the module docstring
    explains.
    """
    sort_id = _release_sort_id(release_version)
    declared = set(dataset_urns)
    rewrite = _Rewriter(declared, release_version)
    versioned: set[str] = set()
    hidden_columns: set[str] = set()

    for wu in stream:
        yield wu
        urn = wu.get_urn()
        owner = rewrite.owner_of(urn)
        if owner is None:
            continue
        if urn != owner:  # a column: hidden, whatever status its original has
            frozen_column = rewrite(urn)
            if frozen_column not in hidden_columns:
                hidden_columns.add(frozen_column)
                yield MetadataChangeProposalWrapper(
                    entityUrn=frozen_column, aspect=StatusClass(removed=True)
                ).as_workunit()
            if getattr(wu.metadata, "aspectName", None) == "status":
                continue
        frozen = _frozen_copy(wu, rewrite)
        if frozen is not None:
            yield frozen
        if owner not in versioned:
            versioned.add(owner)
            frozen_urn = frozen_dataset_urn(owner, release_version)
            yield MetadataWorkUnit(
                id=f"{owner}-versionProperties-step-aside",
                mcp=MetadataChangeProposalWrapper(
                    entityUrn=owner,
                    aspect=_version_properties(owner, current_version_label, STEP_ASIDE_SORT_ID),
                ),
            )
            yield MetadataChangeProposalWrapper(
                entityUrn=frozen_urn,
                aspect=_version_properties(owner, release_version, sort_id),
            ).as_workunit()
            yield MetadataChangeProposalWrapper(
                entityUrn=owner,
                aspect=_version_properties(owner, current_version_label, CURRENT_SORT_ID),
            ).as_workunit()
