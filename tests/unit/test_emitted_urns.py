"""A document that emits a malformed URN fails alone (#274). Seam: `YamlSource.get_workunits`,
since the SDK's processors and the frozen versions are what such a URN would abort."""

from pathlib import Path

import pytest
from datahub.configuration.common import ConfigurationError
from datahub.ingestion.api.common import PipelineContext

from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig

VALID = "kind: TAG\nname: ok\n---\nkind: DATASET\nplatform: postgres\nname: ok\n"
TAG = "urn:li:tag:ok"
DATASET = "urn:li:dataset:(urn:li:dataPlatform:postgres,ok,PROD)"
FROZEN_DATASET = "urn:li:dataset:(urn:li:dataPlatform:postgres,ok@1.0.0,PROD)"

BAD_DATASET = "urn:li:dataset:(urn:li:dataPlatform:postgres,bad,PROD)"
NO_COLUMN = f"urn:li:schemaField:({BAD_DATASET},)"

DATA_PRODUCT = "kind: DATA_PRODUCT\nid: bad\nname: Bad\n"
FOREIGN_KEY = (
    "kind: DATASET\nplatform: postgres\nname: bad\nschema:\n"
    "  fields: [{fieldPath: id, type: string}]\n"
    "  foreignKeys:\n    - name: fk\n"
    "      sourceFields: [{platform: postgres, name: bad, fieldPath: ''}]\n"
    "      foreignFields: [{platform: postgres, name: bad, fieldPath: id}]\n"
    "      foreignDataset: {platform: postgres, name: bad}\n"
)
TAGGED_COLUMN = (
    "kind: DATASET\nplatform: postgres\nname: bad\nschema:\n"
    "  fields: [{fieldPath: '', type: string, tags: [ok]}]\n"
)

# document -> how the report names it, the malformed URN, and where it is
MALFORMED = {
    "asset": (
        DATA_PRODUCT + "assets: ['nope']\n",
        "DATA_PRODUCT 'bad'",
        "nope",
        "aspect.assets.0.destinationUrn",
    ),
    "asset without a key": (
        DATA_PRODUCT + "assets: ['urn:li:foo']\n",
        "DATA_PRODUCT 'bad'",
        "urn:li:foo",
        "aspect.assets.0.destinationUrn",
    ),
    "incomplete asset": (
        DATA_PRODUCT + f"assets: ['{DATASET}', 'urn:li:dataset:(a,b)']\n",
        "DATA_PRODUCT 'bad'",
        "urn:li:dataset:(a,b)",
        "aspect.assets.1.destinationUrn",
    ),
    "asserted entity": (
        "kind: ASSERTION\nid: bad\nassertion: {type: VOLUME, value: 1, entityUrn: nope}\n",
        "ASSERTION 'bad'",
        "nope",
        "aspect.volumeAssertion.entity",
    ),
    "id": ("kind: DOMAIN\nid: 'urn:li:'\nname: Bad\n", "DOMAIN 'urn:li:'", "urn:li:", "entityUrn"),
    "owner": (
        "kind: DOMAIN\nid: bad\nname: Bad\nowners: [{owner: 'urn:li:'}]\n",
        "DOMAIN 'bad'",
        "urn:li:",
        "aspect.owners.0.owner",
    ),
    "foreign key column": (
        FOREIGN_KEY,
        "DATASET 'bad'",
        NO_COLUMN,
        "aspect.foreignKeys.0.sourceFields.0",
    ),
    "tagged column": (TAGGED_COLUMN, "DATASET 'bad'", NO_COLUMN, "entityUrn"),
}


def _source(
    tmp_path: Path, *documents: str, strict: bool = False, release: str | None = None
) -> YamlSource:
    (tmp_path / "documents.yml").write_text("---\n".join(documents))
    return YamlSource(
        YamlSourceConfig(
            path=str(tmp_path),
            check_credentials=False,
            fail_on_unresolved_reference=strict,
            release_version=release,
        ),
        PipelineContext(run_id="t"),
    )


def _emitted(source: YamlSource) -> set[str]:
    return {wu.get_urn() for wu in source.get_workunits()}


def _warnings(source: YamlSource) -> dict[str, list[str]]:
    return {w.title or "": list(w.context) for w in source.get_report().warnings}


@pytest.mark.parametrize("case", MALFORMED)
@pytest.mark.parametrize("release", [None, "1.0.0"])
def test_a_malformed_urn_fails_only_its_own_document(
    tmp_path: Path, case: str, release: str | None
):
    document, name, urn, location = MALFORMED[case]
    source = _source(tmp_path, document, VALID, release=release)

    assert _emitted(source) == {TAG, DATASET} | ({FROZEN_DATASET} if release else set())
    (failure,) = source.report.failed_builds
    assert failure.startswith(f"{name}: malformed URN '{urn}' at {location}: ")


@pytest.mark.parametrize("case", MALFORMED)
def test_a_strict_run_lists_the_document_and_writes_nothing(tmp_path: Path, case: str):
    document, name, urn, _ = MALFORMED[case]
    source = _source(tmp_path, VALID, document, strict=True)
    emitted = []

    with pytest.raises(ConfigurationError) as error:
        emitted.extend(source.get_workunits())

    assert f"{name}: malformed URN '{urn}'" in str(error.value)
    assert emitted == []


def test_the_other_warnings_about_the_document_stay(tmp_path: Path):
    source = _source(tmp_path, FOREIGN_KEY, VALID, release="1.0.0")

    _emitted(source)

    warnings = _warnings(source)
    (unknown_column,) = warnings["Unknown column of a declared dataset"]
    assert unknown_column.startswith("DATASET 'bad' names column(s) ''")
    assert warnings["Release run: not frozen"] == [BAD_DATASET]


@pytest.mark.parametrize(
    "document",
    [
        DATA_PRODUCT + "assets: ['urn:li:custom:x']\n",  # an entity type the SDK doesn't know
        "kind: DOMAIN\nid: 'urn:li:tag:bad'\nname: Bad\n",  # another entity type
        # A column with no path, of which no URN is emitted.
        "kind: DATASET\nplatform: postgres\nname: bad\nschema:\n"
        "  fields: [{fieldPath: '', type: string}]\n",
    ],
)
def test_a_well_formed_urn_is_not_judged(tmp_path: Path, document: str):
    source = _source(tmp_path, document, VALID)

    assert len(_emitted(source)) == 3
    assert not source.report.failed_builds
