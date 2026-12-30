"""How a run delivers its writes (#323). Seam: `read_delivery`, one table of cases."""

from typing import Any, NamedTuple

import pytest
from datahub.ingestion.api.common import PipelineContext
from datahub.ingestion.run.pipeline_config import PipelineConfig

from datahub_yaml_source.delivery import read_delivery

NO_PIPELINE_CONFIG = "no pipeline config"
NO_SINK_BLOCK = None
FILE = {"type": "file", "config": {"filename": "out.json"}}
KAFKA = {"type": "datahub-kafka", "config": {"connection": {"bootstrap": "x:9092"}}}


def _rest(mode: str | None = None) -> dict[str, Any]:
    config = {"server": "http://x"} | ({} if mode is None else {"mode": mode})
    return {"type": "datahub-rest", "config": config}


class Answers(NamedTuple):
    may_reorder_writes: bool = False
    recipe_waits: bool = False  # What a real run of the recipe does.
    waits: bool = False
    checks_frozen_versions: bool = False
    may_stop_midway: bool = False


IN_ORDER = Answers()
ORDERED_SERVER = Answers(checks_frozen_versions=True)
WAITS = Answers(may_reorder_writes=True, recipe_waits=True, waits=True)
WOULD_WAIT = Answers(may_reorder_writes=True, recipe_waits=True)
REORDERS = Answers(may_reorder_writes=True)

DRY = {"dry_run": True}
PREVIEW = {"preview_mode": True}


@pytest.mark.parametrize(
    ("sink", "description"),
    [
        (_rest("sync"), "sink: datahub-rest, mode: SYNC"),
        (_rest(), "sink: datahub-rest, mode: ASYNC_BATCH"),
        (NO_SINK_BLOCK, "sink: datahub-rest, mode: ASYNC_BATCH"),
        (KAFKA, "sink: datahub-kafka"),
    ],
)
def test_messages_name_the_sink_and_its_mode(sink: Any, description: str):
    recipe = {"source": {"type": "yaml", "config": {"path": "."}}} | (
        {} if sink is NO_SINK_BLOCK else {"sink": sink}
    )
    ctx = PipelineContext(run_id="t", pipeline_config=PipelineConfig.model_validate(recipe))

    assert read_delivery(ctx, commit_wait_seconds=120).sink_description == description


@pytest.mark.parametrize(
    ("sink", "options", "expected"),
    [
        # The sink, in a normal run with a graph.
        (_rest("SYNC"), {}, ORDERED_SERVER),
        (_rest("sync"), {}, ORDERED_SERVER),
        (_rest("ASYNC"), {}, WAITS),
        (_rest("ASYNC_BATCH"), {}, WAITS),
        (_rest(), {}, WAITS),
        (_rest("TURBO"), {}, WAITS),
        (KAFKA, {}, WAITS),
        (FILE, {}, IN_ORDER),
        (NO_SINK_BLOCK, {}, WAITS),
        (NO_PIPELINE_CONFIG, {}, IN_ORDER),
        # A dry run writes nothing, but its recipe is the one of a real run.
        (_rest(), DRY, WOULD_WAIT),
        (_rest("SYNC"), DRY, IN_ORDER),
        # A preview writes, then stops (#255), unless it is also a dry run.
        (_rest(), PREVIEW, WAITS._replace(may_stop_midway=True)),
        (_rest("SYNC"), PREVIEW, Answers(may_stop_midway=True)),
        (_rest(), DRY | PREVIEW, WOULD_WAIT),
        (_rest("SYNC"), DRY | PREVIEW, IN_ORDER),
        # Nothing to read back.
        (_rest(), {"graph": None}, REORDERS),
        (_rest("SYNC"), {"graph": None}, IN_ORDER),
        # The wait turned off.
        (_rest(), {"commit_wait_seconds": 0}, REORDERS),
        (_rest("SYNC"), {"commit_wait_seconds": 0}, ORDERED_SERVER),
    ],
)
def test_what_a_run_knows_about_its_delivery(sink: Any, options: dict[str, Any], expected: Answers):
    modes = {"dry_run": False, "preview_mode": False, "graph": object()} | options
    graph = modes.pop("graph")
    seconds = modes.pop("commit_wait_seconds", 120)
    recipe: dict[str, Any] = {"source": {"type": "yaml", "config": {"path": "."}}}
    if sink is not NO_SINK_BLOCK:
        recipe["sink"] = sink
    ctx = PipelineContext(
        run_id="t",
        pipeline_config=(
            None if sink is NO_PIPELINE_CONFIG else PipelineConfig.model_validate(recipe)
        ),
        **modes,
    )
    # Set after construction: PipelineContext reads more of a graph than this one has.
    ctx.graph = graph

    delivery = read_delivery(ctx, commit_wait_seconds=seconds)

    assert delivery.writes is not modes["dry_run"]
    assert expected == Answers(
        may_reorder_writes=delivery.may_reorder_writes,
        recipe_waits=delivery.recipe_waits,
        waits=delivery.commit_wait_graph is not None,
        checks_frozen_versions=delivery.frozen_versions_graph is not None,
        may_stop_midway=delivery.may_stop_midway,
    )
    # An answer that allows reading the server gives the run's own graph.
    assert {delivery.commit_wait_graph, delivery.frozen_versions_graph} <= {graph, None}
