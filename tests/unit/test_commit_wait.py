"""Deferred aspects emitted last, after a Commit wait when the sink may reorder writes (#203, #218)."""

from pathlib import Path

import pytest
from datahub.ingestion.api.common import PipelineContext
from datahub.ingestion.run.pipeline_config import PipelineConfig
from datahub.metadata.schema_classes import (
    OtherSchemaClass,
    SchemaFieldClass,
    SchemaFieldDataTypeClass,
    SchemaMetadataClass,
    StringTypeClass,
    StructuredPropertyDefinitionClass,
)

from datahub_yaml_source.commit_wait import ColumnLink, CommitWait
from datahub_yaml_source.yaml_source import YamlSource
from datahub_yaml_source.yaml_source_config import YamlSourceConfig
from datahub_yaml_source.yaml_source_report import YamlSourceReport

# The physical dataset's file sorts first: its links would otherwise go out
# before the logical model's schema.
PHYSICAL = """\
kind: DATASET
name: db.patient
platform: postgres
logicalParent:
  platform: logical
  name: model.Patient
schema:
  fields:
    - fieldPath: patient_id
      type: string
      logicalParent: id
"""
LOGICAL = """\
kind: DATASET
name: model.Patient
platform: logical
schema:
  fields:
    - fieldPath: id
      type: string
"""


def _write_repository(path: Path) -> None:
    (path / "a_physical.yml").write_text(PHYSICAL)
    (path / "b_logical.yml").write_text(LOGICAL)


def test_every_logical_parent_is_emitted_after_every_other_aspect_of_the_run(tmp_path: Path):
    _write_repository(tmp_path)
    source = YamlSource(
        YamlSourceConfig(path=str(tmp_path), check_credentials=False),
        PipelineContext(run_id="t"),
    )

    aspects = [wu.metadata.aspectName for wu in source.get_workunits()]

    first_link = aspects.index("logicalParent")
    # After the aspects DataHub's own processors add too (status).
    assert aspects[first_link:] == ["logicalParent", "logicalParent"]


def test_dataset_links_are_emitted_before_column_links(tmp_path: Path):
    _write_repository(tmp_path)
    (tmp_path / "c_physical.yml").write_text(PHYSICAL.replace("db.patient", "db.patient_copy"))
    source = YamlSource(
        YamlSourceConfig(path=str(tmp_path), check_credentials=False),
        PipelineContext(run_id="t"),
    )

    links = [
        wu.get_urn().split(":")[2]
        for wu in source.get_workunits()
        if wu.metadata.aspectName == "logicalParent"
    ]

    assert links == ["dataset", "dataset", "schemaField", "schemaField"]


PROPERTY = "urn:li:structuredProperty:org.example.legalBasis"
DEFINITION = """\
kind: STRUCTURED_PROPERTY
qualifiedName: org.example.legalBasis
displayName: Legal basis
cardinality: SINGLE
valueType: string
entityTypes: [dataset, container, dataProduct, schemaField]
"""
# Assignments on four entity types; the container's file sorts first.
ASSIGNED = """\
kind: CONTAINER
platform: postgres
database: db
name: db
structuredProperties:
  org.example.legalBasis: consent
---
kind: DATASET
name: db.assigned
platform: postgres
structuredProperties:
  org.example.legalBasis: consent
schema:
  fields:
    - fieldPath: nir
      type: string
      structuredProperties:
        org.example.legalBasis: consent
---
kind: DATA_PRODUCT
id: product
name: Product
domains: domain
structuredProperties:
  org.example.legalBasis: consent
---
kind: DOMAIN
id: domain
name: Domain
"""


def _write_assignments(path: Path) -> None:
    (path / "0_assigned.yml").write_text(ASSIGNED)
    (path / "z_definition.yml").write_text(DEFINITION)


def test_assignments_are_emitted_last_after_the_links_whatever_their_entity(tmp_path: Path):
    _write_repository(tmp_path)
    _write_assignments(tmp_path)
    source = YamlSource(
        YamlSourceConfig(path=str(tmp_path), check_credentials=False),
        PipelineContext(run_id="t"),
    )

    emitted = [
        (wu.metadata.aspectName, wu.get_urn().split(":")[2]) for wu in source.get_workunits()
    ]
    tail = [e for e in emitted if e[0] in ("logicalParent", "structuredProperties")]
    aspects = [aspect for aspect, _ in emitted]

    assert tail == [
        ("logicalParent", "dataset"),
        ("logicalParent", "schemaField"),
        ("structuredProperties", "container"),
        ("structuredProperties", "dataset"),
        ("structuredProperties", "schemaField"),
        ("structuredProperties", "dataProduct"),
    ]
    assert aspects[-len(tail) :] == [aspect for aspect, _ in tail]


CHILD = "urn:li:dataset:(urn:li:dataPlatform:postgres,db.patient,PROD)"
PARENT = "urn:li:dataset:(urn:li:dataPlatform:logical,model.Patient,PROD)"
LINK = ColumnLink(CHILD, "patient_id", PARENT, "id")


_Aspect = SchemaMetadataClass | StructuredPropertyDefinitionClass


def _schema(*field_paths: str) -> SchemaMetadataClass:
    return SchemaMetadataClass(
        schemaName="s",
        platform="urn:li:dataPlatform:x",
        version=0,
        hash="",
        platformSchema=OtherSchemaClass(rawSchema=""),
        fields=[
            SchemaFieldClass(
                fieldPath=path, type=SchemaFieldDataTypeClass(StringTypeClass()), nativeDataType=""
            )
            for path in field_paths
        ],
    )


def _definition() -> StructuredPropertyDefinitionClass:
    return StructuredPropertyDefinitionClass(
        qualifiedName="org.example.legalBasis",
        valueType="urn:li:dataType:datahub.string",
        entityTypes=["urn:li:entityType:datahub.dataset"],
    )


class _Server:
    """Stands in for DataHubGraph: each dataset's schema, or property's definition,
    visible from a given round on."""

    def __init__(self, aspects: dict[str, list[_Aspect | None]]) -> None:
        self.aspects = aspects  # one answer per read; the last one repeats
        self.reads: list[str] = []

    def get_aspect(self, urn: str, aspect_type: type) -> _Aspect | None:
        expected = (
            StructuredPropertyDefinitionClass
            if urn.startswith("urn:li:structuredProperty:")
            else SchemaMetadataClass
        )
        assert aspect_type is expected
        answers = self.aspects.get(urn, [None])
        answer = answers[min(self.reads.count(urn), len(answers) - 1)]
        self.reads.append(urn)
        return answer


class _Clock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


def _wait(server: _Server, clock: _Clock, report: YamlSourceReport, timeout: float = 120):
    return CommitWait(server, timeout, report, clock=clock, sleep=clock.sleep)  # type: ignore[arg-type]


def test_the_wait_ends_once_both_schemas_show_the_linked_columns():
    server = _Server({CHILD: [None, _schema("patient_id")], PARENT: [None, None, _schema("id")]})
    clock = _Clock()
    report = YamlSourceReport()

    _wait(server, clock, report).wait([LINK], emitted={CHILD, PARENT})

    # Round 1 sees neither, round 2 the child, round 3 the parent: 2 s apart.
    assert server.reads == [CHILD, PARENT, CHILD, PARENT, PARENT]
    assert clock.now == 4.0
    assert report.commit_wait_confirmed == 2
    assert report.commit_wait_seconds == 4.0
    assert not report.warnings


def test_an_older_schema_without_the_linked_column_keeps_the_wait_going():
    # An update run: the parent's previous schema is there, the new column not yet.
    server = _Server(
        {CHILD: [_schema("patient_id")], PARENT: [_schema("old"), _schema("old", "id")]}
    )
    clock = _Clock()
    report = YamlSourceReport()

    _wait(server, clock, report).wait([LINK], emitted={CHILD, PARENT})

    assert server.reads == [CHILD, PARENT, PARENT]
    assert report.commit_wait_confirmed == 2


def test_on_timeout_the_wait_stops_and_names_the_datasets_not_visible():
    server = _Server({CHILD: [_schema("patient_id")]})
    clock = _Clock()
    report = YamlSourceReport()

    _wait(server, clock, report, timeout=10).wait([LINK], emitted={CHILD, PARENT})

    assert clock.now <= 10
    assert list(report.commit_wait_not_visible) == [PARENT]
    assert report.commit_wait_confirmed == 1
    (warning,) = report.warnings
    assert warning.title == "Commit wait timed out"
    assert PARENT in str(warning)


def test_a_failed_read_stops_the_wait_with_one_warning_and_no_exception():
    class _Down(_Server):
        def get_aspect(self, urn: str, aspect_type: type) -> SchemaMetadataClass | None:
            raise ConnectionError("server down")

    server = _Down({})
    clock = _Clock()
    report = YamlSourceReport()

    _wait(server, clock, report).wait([LINK], emitted={CHILD, PARENT})

    (warning,) = report.warnings
    assert warning.title == "Commit wait failed"
    assert "server down" in str(warning)
    assert clock.now == 0


def test_links_to_a_dataset_this_run_does_not_emit_are_not_waited_for():
    server = _Server({})
    clock = _Clock()
    report = YamlSourceReport()

    _wait(server, clock, report).wait([LINK], emitted={CHILD})

    assert server.reads == []
    assert not report.warnings


def test_the_wait_ends_once_a_property_this_run_defines_shows_its_definition():
    server = _Server({PROPERTY: [None, None, _definition()]})
    clock = _Clock()
    report = YamlSourceReport()

    _wait(server, clock, report).wait([], emitted=set(), properties=[PROPERTY], defined={PROPERTY})

    assert server.reads == [PROPERTY, PROPERTY, PROPERTY]
    assert clock.now == 4.0
    assert report.commit_wait_confirmed == 1
    assert not report.warnings


def test_a_property_this_run_does_not_define_is_not_waited_for():
    server = _Server({})
    clock = _Clock()
    report = YamlSourceReport()

    _wait(server, clock, report).wait([], emitted=set(), properties=[PROPERTY], defined=set())

    assert server.reads == []
    assert not report.warnings


def test_a_failed_definition_read_stops_the_wait_with_one_warning_and_no_exception():
    class _Down(_Server):
        def get_aspect(self, urn: str, aspect_type: type) -> _Aspect | None:
            raise ConnectionError("server down")

    server = _Down({})
    clock = _Clock()
    report = YamlSourceReport()

    _wait(server, clock, report).wait([], emitted=set(), properties=[PROPERTY], defined={PROPERTY})

    (warning,) = report.warnings
    assert warning.title == "Commit wait failed"
    assert PROPERTY in str(warning)
    assert "server down" in str(warning)


def test_on_timeout_a_property_still_not_defined_is_named_with_the_datasets():
    server = _Server({CHILD: [_schema("patient_id")]})
    clock = _Clock()
    report = YamlSourceReport()

    _wait(server, clock, report, timeout=10).wait(
        [LINK], emitted={CHILD, PARENT}, properties=[PROPERTY], defined={PROPERTY}
    )

    assert list(report.commit_wait_not_visible) == [PARENT, PROPERTY]
    assert report.commit_wait_confirmed == 1
    (warning,) = report.warnings
    assert warning.title == "Commit wait timed out"
    assert PROPERTY in str(warning)


ASYNC_REST = {"type": "datahub-rest", "config": {"server": "http://x"}}
SYNC_REST = {"type": "datahub-rest", "config": {"server": "http://x", "mode": "SYNC"}}
ASYNC_WARNING = "Deferred aspects through an asynchronous sink"


class _VisibleServer:
    """Stands in for DataHubGraph: every schema is already visible; reads are logged."""

    server_config = None  # no version to check

    def __init__(self, log: list[str]) -> None:
        self.log = log

    def get_aspect(self, urn: str, aspect_type: type) -> _Aspect:
        self.log.append(f"read {urn}")
        if aspect_type is StructuredPropertyDefinitionClass:
            return _definition()
        return _schema("patient_id", "id")


def _run(
    tmp_path: Path,
    sink: dict,
    *,
    graph: bool = True,
    dry_run: bool = False,
    preview: bool = False,
    files: dict[str, str] | None = None,
    **config: object,
) -> tuple[list[str], YamlSource]:
    """Run the source; returns the log of reads and emitted Deferred aspects, in order."""
    _write_repository(tmp_path)
    for name, text in (files or {}).items():
        (tmp_path / name).write_text(text)
    log: list[str] = []
    ctx = PipelineContext(
        run_id="t",
        pipeline_config=PipelineConfig.model_validate(
            {"source": {"type": "yaml", "config": {"path": "."}}, "sink": sink}
        ),
        dry_run=dry_run,
        preview_mode=preview,
    )
    if graph:
        # Set after construction: PipelineContext reads more of a graph than this fake has.
        ctx.graph = _VisibleServer(log)  # type: ignore[assignment]
    source = YamlSource(
        YamlSourceConfig(path=str(tmp_path), check_credentials=False, **config),  # type: ignore[arg-type]
        ctx,
    )
    for wu in source.get_workunits():
        if wu.metadata.aspectName in ("logicalParent", "structuredProperties"):
            log.append(f"emit {wu.metadata.aspectName}")
    return log, source


def _titles(source: YamlSource) -> list[str]:
    return [w.title for w in source.get_report().warnings if w.title is not None]


def test_with_an_asynchronous_sink_the_links_wait_for_both_schemas(tmp_path: Path):
    log, source = _run(tmp_path, ASYNC_REST)

    assert log == [
        f"read {CHILD}",
        f"read {PARENT}",
        "emit logicalParent",
        "emit logicalParent",
    ]
    assert source.get_report().commit_wait_confirmed == 2
    # The wait takes place: no reason to recommend mode: SYNC.
    assert ASYNC_WARNING not in _titles(source)


def test_assignments_wait_for_the_definitions_this_run_writes(tmp_path: Path):
    log, source = _run(
        tmp_path, ASYNC_REST, files={"0_assigned.yml": ASSIGNED, "z_definition.yml": DEFINITION}
    )

    first_emit = log.index("emit logicalParent")
    assert sorted(log[:first_emit]) == sorted(
        [f"read {CHILD}", f"read {PARENT}", f"read {PROPERTY}"]
    )
    assert log[first_emit:] == ["emit logicalParent"] * 2 + ["emit structuredProperties"] * 4
    assert source.get_report().commit_wait_confirmed == 3


def test_assignments_of_a_property_defined_elsewhere_are_not_waited_for(tmp_path: Path):
    log, _ = _run(tmp_path, ASYNC_REST, files={"0_assigned.yml": ASSIGNED})

    assert f"read {PROPERTY}" not in log


@pytest.mark.parametrize(
    ("sink", "options"),
    [
        (SYNC_REST, {}),
        ({"type": "file", "config": {"filename": "out.json"}}, {}),
        ({"type": "console"}, {}),
        (ASYNC_REST, {"dry_run": True}),
        (ASYNC_REST, {"dry_run": True, "preview": True}),
        (ASYNC_REST, {"commit_wait_seconds": 0}),
        (ASYNC_REST, {"graph": False}),
    ],
)
def test_no_read_when_the_writes_keep_their_order_or_nothing_is_written(
    tmp_path: Path, sink: dict, options: dict
):
    log, _ = _run(tmp_path, sink, **options)

    assert log == ["emit logicalParent", "emit logicalParent"]


def test_a_preview_waits_like_a_normal_run(tmp_path: Path):
    # A preview sends its first work units to the sink (#255).
    normal, _ = _run(tmp_path, ASYNC_REST)
    preview, source = _run(tmp_path, ASYNC_REST, preview=True)

    assert preview == normal
    assert source.get_report().commit_wait_confirmed == 2


def test_without_a_wait_an_asynchronous_sink_still_gets_the_sync_recommendation(
    tmp_path: Path,
):
    _, source = _run(tmp_path, ASYNC_REST, commit_wait_seconds=0)

    assert ASYNC_WARNING in _titles(source)


def test_a_dry_run_of_a_recipe_that_would_wait_gets_no_sync_recommendation(tmp_path: Path):
    # The dry run checks the recipe: a real run of it would wait.
    _, source = _run(tmp_path, ASYNC_REST, dry_run=True)

    assert ASYNC_WARNING not in _titles(source)


def test_every_other_aspect_has_left_the_source_before_the_first_read(tmp_path: Path):
    # DataHub's own processors run after the source's stream and may hold work
    # units back (browse paths group them by URN): the wait must start only once
    # all of them have gone out, or the schemas it waits for are still inside.
    _write_repository(tmp_path)
    log: list[str] = []
    ctx = PipelineContext(
        run_id="t",
        pipeline_config=PipelineConfig.model_validate(
            {"source": {"type": "yaml", "config": {"path": "."}}, "sink": ASYNC_REST}
        ),
    )
    ctx.graph = _VisibleServer(log)  # type: ignore[assignment]
    source = YamlSource(YamlSourceConfig(path=str(tmp_path), check_credentials=False), ctx)

    for wu in source.get_workunits():
        log.append(f"emit {wu.metadata.aspectName} {wu.get_urn()}")

    first_read = next(i for i, line in enumerate(log) if line.startswith("read"))
    assert f"emit schemaMetadata {CHILD}" in log[:first_read]
    assert f"emit schemaMetadata {PARENT}" in log[:first_read]
