"""The receipt command: does the server hold what the YAML of a recipe compiles to?

`python -m datahub_yaml_source.verify -c <recipe>`, right after an ingestion (ADR-0010 §7).
It compiles the recipe's files again and reads each aspect back from the server of its sink.
It never writes to the server: it runs no pipeline, whose reporters would.

Exit code: 0 if every aspect is confirmed, 1 if one isn't, 2 if the check couldn't run.
"""

import argparse
import io
import math
import sys
from collections.abc import Sequence
from typing import Any

from datahub.cli.config_utils import load_client_config
from datahub.configuration.common import ConfigurationError
from datahub.configuration.config_loader import load_config_file
from datahub.ingestion.graph.client import DataHubGraph
from datahub.ingestion.graph.config import DatahubClientConfig
from datahub.ingestion.run.pipeline_config import PipelineConfig
from datahub.ingestion.sink.datahub_rest import DatahubRestSinkConfig

from datahub_yaml_source.catalog import DataHubCatalog
from datahub_yaml_source.compiling import compile_documents
from datahub_yaml_source.loader import load_repository
from datahub_yaml_source.read_back import READ_BACK_TIMEOUT
from datahub_yaml_source.receipt import Receipt, Verdict, issue_receipt
from datahub_yaml_source.yaml_source_config import YamlSourceConfig, checked_out_commit
from datahub_yaml_source.yaml_source_report import YamlSourceReport

ALL_CONFIRMED, NOT_ALL_CONFIRMED, NO_RECEIPT = 0, 1, 2


def main(arguments: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m datahub_yaml_source.verify",
        description="Check that the DataHub server holds what the YAML files of a recipe "
        "describe. Run it right after the ingestion. It never writes to the server.",
        epilog="Exit code: 0 if every aspect is confirmed, 1 if one isn't, 2 if the check "
        "couldn't run.",
    )
    parser.add_argument("-c", "--config", required=True, help="the recipe of the ingestion")
    parser.add_argument(
        "--timeout",
        type=_seconds,
        default=READ_BACK_TIMEOUT,
        help="seconds the server may take to show what it accepted (default: %(default)g)",
    )
    options = parser.parse_args(arguments)
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):  # A name may be one that a console can't show.
            stream.reconfigure(errors="backslashreplace")
    try:
        receipt = _verify(options.config, options.timeout)
    except Exception as e:  # Whatever it is, nothing is known about the server.
        print(f"The check couldn't run: {e}", file=sys.stderr)
        return NO_RECEIPT
    _show(receipt)
    return ALL_CONFIRMED if receipt.all_confirmed else NOT_ALL_CONFIRMED


def _seconds(text: str) -> float:
    seconds = float(text)
    if not (math.isfinite(seconds) and seconds >= 0):
        raise ValueError
    return seconds


def _verify(recipe_file: str, timeout: float) -> Receipt:
    # As `datahub ingest -c` reads it.
    recipe = PipelineConfig.from_dict(
        load_config_file(
            recipe_file,
            allow_stdin=True,
            allow_remote=True,
            process_directives=True,
            resolve_env_vars=True,
        )
    )
    connection = _connection(recipe)
    aspects = _compile(YamlSourceConfig.model_validate(recipe.source.config))
    if not aspects:
        raise ConfigurationError("the files give no aspect, so there is nothing to check.")
    with DataHubGraph(connection) as graph:
        graph.test_connection()
        print(f"Reading back from {connection.server}, for at most {timeout:g} s.", flush=True)
        return issue_receipt(DataHubCatalog(graph), aspects, timeout)


def _connection(recipe: PipelineConfig) -> DatahubClientConfig:
    """The server that the recipe writes to. Raises `ConfigurationError` on a recipe that this
    command can't judge."""
    if recipe.source.type != "yaml":
        raise ConfigurationError(f"the source must be 'yaml', not '{recipe.source.type}'.")
    if recipe.transformers:
        raise ConfigurationError(
            "the recipe has 'transformers'. They change the aspects after the source, so what "
            "the server should hold is unknown."
        )
    if recipe.sink is None:  # The pipeline's default: datahub-rest, from the environment.
        return load_client_config()
    if recipe.sink.type != "datahub-rest":
        raise ConfigurationError(f"the sink must be 'datahub-rest', not '{recipe.sink.type}'.")
    return DatahubRestSinkConfig.model_validate(recipe.sink.config or {})


def _compile(config: YamlSourceConfig) -> list[Any]:
    """What a run of the source emits, without what DataHub adds to it."""
    report = YamlSourceReport()
    with config.open_path_entries() as opened:
        if opened.checkout is not None:
            print(f"Commit checked: {checked_out_commit(opened.checkout)}")
        repository = load_repository(
            opened.entries, report.record_loading_finding, config.max_input_file_bytes
        )
    if entries := report.unusable_path_entries:
        raise ConfigurationError("unusable path entries: " + "; ".join(entries))
    workunits = list(compile_documents(repository, config.external_datasets, report))
    if problems := report.document_problems:
        counted = f"{len(problems)} Document problem{'s' if len(problems) > 1 else ''}"
        if config.fail_on_unresolved_reference:
            raise ConfigurationError(
                f"{counted}, so a strict run writes nothing: " + "; ".join(problems)
            )
        print(f"{counted}: what a run doesn't emit because of them isn't checked.")
    return [workunit.metadata for workunit in workunits]


def _show(receipt: Receipt) -> None:
    for aspect in receipt.aspects:
        if aspect.verdict != Verdict.CONFIRMED:
            print(f"{aspect.verdict}  {aspect.urn} {aspect.name}")
            for difference in aspect.differences:
                print(f"  {difference}")
    for not_checked in receipt.not_checked:
        print(f"not checked  {not_checked}")
    print(", ".join(f"{receipt.count(verdict)} {verdict}" for verdict in Verdict))


if __name__ == "__main__":
    sys.exit(main())
