"""The URNs a document emits: a malformed one must fail its document, not the run.

Builders pass the URNs of a document through as written. What handles the work units
next (the SDK's processors, the frozen versions of a release run) parses them, and one
it can't parse aborts the whole run there.
"""

from collections.abc import Iterable

from datahub.ingestion.api.workunit import MetadataWorkUnit
from datahub.metadata.urns import Urn
from datahub.utilities.urns.error import InvalidUrnError
from datahub.utilities.urns.urn_iter import list_urns_with_path


def check_emitted_urns(workunits: Iterable[MetadataWorkUnit]) -> None:
    """Raise `InvalidUrnError` on the first malformed URN, of an entity or in an aspect.

    A well-formed URN is fine whatever it names: an entity type the SDK doesn't know
    is accepted.
    """
    for wu in workunits:
        for urn, path in list_urns_with_path(wu.metadata):
            try:
                Urn.from_string(urn)
                urn.encode()  # Fails on half a surrogate pair, which YAML can write.
            except (InvalidUrnError, UnicodeEncodeError) as e:
                location = ".".join(str(key) for key in path)
                raise InvalidUrnError(f"malformed URN {urn!r} at {location}: {e}") from e
