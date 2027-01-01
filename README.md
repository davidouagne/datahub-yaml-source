# datahub-yaml-source

[![CI](https://github.com/davidouagne/datahub-yaml-source/actions/workflows/ci.yml/badge.svg)](https://github.com/davidouagne/datahub-yaml-source/actions/workflows/ci.yml)
[![codecov](https://codecov.io/gh/davidouagne/datahub-yaml-source/branch/main/graph/badge.svg)](https://codecov.io/gh/davidouagne/datahub-yaml-source)
[![PyPI](https://img.shields.io/pypi/v/datahub-yaml-source.svg)](https://pypi.org/project/datahub-yaml-source/)
[![Python versions](https://img.shields.io/badge/python-3.11%20%7C%203.12%20%7C%203.13-blue)](https://pypi.org/project/datahub-yaml-source/)
[![License: Apache 2.0](https://img.shields.io/badge/License-Apache_2.0-blue.svg)](https://github.com/davidouagne/datahub-yaml-source/blob/main/LICENSE)

A standalone [DataHub](https://datahubproject.io/) ingestion source plugin that
reads a directory tree of declarative YAML "metadata as code" files and emits
the DataHub entities they describe (platforms, tags, glossary, domains,
containers, datasets with schema/lineage, data products, pipelines, pipeline
run history, and data quality assertions).

See [docs/sources/yaml/yaml.md](https://github.com/davidouagne/datahub-yaml-source/blob/main/docs/sources/yaml/yaml.md) for a narrative
introduction, [docs/sources/yaml/reference.md](https://github.com/davidouagne/datahub-yaml-source/blob/main/docs/sources/yaml/reference.md)
for a generated field-by-field reference of every `kind`, and
[docs/sources/yaml/yaml_recipe.yml](https://github.com/davidouagne/datahub-yaml-source/blob/main/docs/sources/yaml/yaml_recipe.yml) for an
example recipe. See [_PLANNING.md](https://github.com/davidouagne/datahub-yaml-source/blob/main/_PLANNING.md) for the architecture
decisions behind this connector.

A [JSON Schema](https://github.com/davidouagne/datahub-yaml-source/blob/main/docs/sources/yaml/schema/yaml-metadata.schema.json) for the
document format (autocomplete/validation in VS Code, IntelliJ, ...) is also
generated from the Pydantic models -- see the "Editor autocomplete and
validation" section in `yaml.md`.

Both `reference.md` and the JSON Schema are generated from
`src/datahub_yaml_source/models.py`; regenerate them after changing a model:

```bash
uv run python scripts/generate_json_schema.py
uv run python scripts/generate_markdown_docs.py
```

## Installation

```bash
pip install -e .
```

This registers the `yaml` source type with `acryl-datahub` via a
`datahub.ingestion.source.plugins` entry point. Verify it's picked up with:

```bash
datahub check plugins
```

Supported DataHub server versions: 1.7.x to 1.10.x, compared per server minor.
They don't depend on the `acryl-datahub` version installed with this package,
which is a client library (1.7.0.11 or newer is required). See
[Supported DataHub versions](docs/sources/yaml/yaml.md#supported-datahub-versions)
for what happens against a server outside that range.

## Usage

```bash
datahub ingest -c docs/sources/yaml/yaml_recipe.yml
```

A run fails on any problem in the files, such as an unknown field or an undeclared
reference, before it writes anything. `fail_on_unresolved_reference: false` in the recipe
makes these problems warnings. See
[Strict mode](docs/sources/yaml/yaml.md#cross-references-and-dangling-references).

Then check that the server holds what the files describe:

```bash
python -m datahub_yaml_source.verify -c docs/sources/yaml/yaml_recipe.yml
```

It never writes to the server. See
[Checking what the server holds](docs/sources/yaml/yaml.md#checking-what-the-server-holds).

## Development

Managed with [uv](https://docs.astral.sh/uv/):

```bash
uv sync --group dev --extra git --extra s3
uv run pytest tests/unit          # unit tests
uv run pytest tests/integration   # integration test against a curated fixture,
                                   # golden-file checked
```

To regenerate the integration golden file after an intentional output change:

```bash
uv run pytest tests/integration/yaml_source/test_yaml_source_golden.py --update-golden-files
```

## License

Apache-2.0 — see [LICENSE](https://github.com/davidouagne/datahub-yaml-source/blob/main/LICENSE). Developed by David Ouagne.
