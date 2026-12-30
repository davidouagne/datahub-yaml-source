"""References to datasets that the scanned tree doesn't declare.

Such a dataset is either a mistake or one that another source ingests, which only
the user can tell: `external_datasets` lists the expected ones. Documents are
checked here as a whole rather than field by field in their builders, so that a new
field holding a `DatasetRef` or a dataset URN is covered without a change.
"""

from collections import Counter
from collections.abc import Iterable, Iterator

from pydantic import BaseModel

from datahub_yaml_source.models import DatasetDoc, DatasetRef, RawAspectDoc
from datahub_yaml_source.urns import ReferenceIndex, dataset_label, dataset_urn, is_dataset_urn
from datahub_yaml_source.yaml_source_report import YamlSourceReport

# A URN there is information, not a reference. Not every Free-form zone: a structured
# property may refer to a dataset.
_FIELDS_WITHOUT_REFERENCES = frozenset({"properties", "hyperParameters"})

_SAMPLE_SIZE = 5


class DatasetReferenceCheck:
    """Reports the datasets that documents refer to and the tree doesn't declare,
    except the ones `external_datasets` lists.

    A foreign key or a logical parent to one is always a Document problem. The other
    references are too once `external_datasets` is set; until then they are only
    summed up, once the run has built every document.
    """

    def __init__(self, index: ReferenceIndex, report: YamlSourceReport) -> None:
        self._index = index
        self._report = report
        self._summed_up: set[str] = set()

    def check(self, doc: object, context: str) -> None:
        links = _links(doc)
        for urn in dict.fromkeys([*links, *_referenced_datasets(doc)]):
            if not self._index.is_unexpected_dataset(urn):
                continue
            if urn in links:
                self._report.report_dangling_reference(
                    f"{context} {', '.join(links[urn])} references an undeclared dataset {urn}"
                )
            elif self._index.external_datasets_set:
                self._report.report_dangling_reference(
                    f"{context} references an undeclared dataset {urn}"
                )
            else:
                self._summed_up.add(urn)

    def report_summary(self) -> None:
        if not self._summed_up:
            return
        labels = sorted(dataset_label(urn) for urn in self._summed_up)
        platforms = Counter(label.partition(":")[0] for label in labels)
        counts = ", ".join(f"{platform} {count}" for platform, count in platforms.most_common())
        sample = ", ".join(dict.fromkeys(labels[:_SAMPLE_SIZE]))
        self._report.report_undeclared_datasets(
            f"{len(labels)} dataset(s) ({counts}), e.g. {sample}"
        )


def _links(doc: object) -> dict[str, list[str]]:
    """The datasets a DATASET is linked to by its logical parent and foreign keys, each
    with the names of these links."""
    links: dict[str, list[str]] = {}
    if isinstance(doc, DatasetDoc):
        if doc.logicalParent is not None:
            links[dataset_urn(doc.logicalParent)] = ["logicalParent"]
        foreign_keys = doc.schema_block.foreignKeys if doc.schema_block else None
        for fk in foreign_keys or []:
            links.setdefault(dataset_urn(fk.foreignDataset), []).append(f"foreign key '{fk.name}'")
    return links


def _referenced_datasets(value: object) -> Iterator[str]:
    """The URN of every dataset `value`, a document or a part of one, refers to."""
    if isinstance(value, str):
        if is_dataset_urn(value):
            yield value
    elif isinstance(value, DatasetRef):
        yield dataset_urn(value)
    else:
        for part in _parts(value):
            yield from _referenced_datasets(part)


def _parts(value: object) -> Iterable[object]:
    """What to look for references in, within a document or a part of one."""
    if isinstance(value, dict):
        return value.values()
    if isinstance(value, list):
        return value
    if isinstance(value, RawAspectDoc):
        return [value.dataset, *_raw_payload_references(value)]
    if isinstance(value, BaseModel):
        names = [
            name for name in type(value).model_fields if name not in _FIELDS_WITHOUT_REFERENCES
        ]
        return [getattr(value, name) for name in names]
    return ()


def _raw_payload_references(doc: RawAspectDoc) -> list[object]:
    """The payload fields in which `builders/raw_aspect.py` reads a dataset."""
    payload = doc.model_extra or {}
    if doc.aspectName == "ASSERTION_RUN_EVENT":
        return [payload.get("asserteeUrn")]
    if doc.aspectName == "OPERATION":
        return [DatasetRef.model_validate(ref) for ref in payload.get("affectedDatasets") or []]
    return []
