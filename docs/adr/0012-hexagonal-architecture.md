# Hexagonal architecture: a core that knows no server

**Status**: accepted (2026-12-30) for the architecture. The tool of §5 is proposed.

## Context

The package has grown by steps toward ports and adapters, without a document that says so.
[ADR-0008](0008-release-runs-read-the-server.md) and
[ADR-0009](0009-schema-wait-before-logical-parents.md) let a run read the server, which went behind
one interface, `Catalog`. The files to read are behind another, `PathEntry`.
[ADR-0010](0010-closed-input-contract-and-gms-receipt.md) requires compiling to be pure, because a
second program, the receipt command, will compile the same YAML again.

Only docstrings state these rules, and nothing checks them. One import in a builder would be enough
to break them, and the tests would still pass.

## Decision

1. **The package is a hexagon.** Dependencies point inward only.

   ```mermaid
   graph LR
       DH[DataHub pipeline] --> YS[yaml_source]
       CLI[Receipt command, to come] --> CO
       YS --> RUN[Run steps]
       YS --> CO[Core: compile]
       RUN --> CO
       RUN --> P1([Port: PathEntry])
       RUN --> P2([Port: Catalog])
       A1[Local, S3, HTTP] -.implements.-> P1
       A2[DataHubCatalog] -.implements.-> P2
   ```

   | Part | Modules | May use |
   |---|---|---|
   | **Core** | `models`, `input_contract`, `parsed_repository`, `loading_findings`, `urns`, `references`, `dataset_references`, `duplicate_entities`, `emitted_urns`, `builders`, `kinds`, `compiling`, `yaml_source_report` | itself |
   | **Ports** | `PathEntry` in `path_entries` (files to read), `Catalog` in `catalog` (what the server holds) | - |
   | **Run steps** | `loader`, `deferred_aspects`, `commit_wait`, `release`, `read_back`, `minimum_server_version`, `stale_removal`, `yaml_source_config` | the core, the ports, and what `delivery` and `server_version` say of the run |
   | **Adapters, driven** | `LocalPathEntry`, `S3PathEntry`, `HttpPathEntry`, `DataHubCatalog`, `credentials`, `server_version`, `delivery` | the network, the server, the run's context |
   | **Adapter, driving** | `yaml_source` | everything: it puts the parts together |

2. **The core uses no server, no network, no file and no clock.** It receives documents and gives
   aspects or Document problems.

3. **DataHub's SDK classes are allowed in the core.** Aspects, URNs and work units are the language
   of its output, not a technical detail: hiding them behind our own classes would copy the whole
   metadata model. What the core must not use is the part of the SDK that talks to a server
   (`datahub.ingestion.graph`) or reads the run (`datahub.ingestion.run`).

4. **A port exists where there are two implementations.** `PathEntry` has three. `Catalog` has the
   server and the in-memory one of the tests. We don't add an interface for a single implementation.

5. **Proposed: check the rules in CI, as ArchUnit does for Java.** With
   [Import Linter](https://import-linter.readthedocs.io), in the `lint` job, plus one Ruff rule.

   | Contract | Tool |
   |---|---|
   | The core imports no adapter, no run step, and none of `requests`, `boto3`, `git`, `yaml`, even through another module | Import Linter, `forbidden` |
   | The modules are layers, and each new module must be given one | Import Linter, `layers` with `exhaustive` |
   | Only the adapters import `requests`, `boto3` and `git` | Import Linter, `forbidden` |
   | Only `catalog`, `credentials` and `delivery` import `datahub.ingestion.graph` | Ruff, `TID251` |

   Tried on `fdd73e7`: the three Import Linter contracts hold with no exception to grant, in about
   two seconds. An import of `catalog` added to a builder on purpose breaks two of them, and the
   message gives the file, the line and the chain of imports. The Ruff rule finds those three
   modules only.

## Known gaps

- `YamlSourceReport` is in the core but extends a report class of the SDK's stale entity removal. It
  holds data only.
- Each port is in the same file as its adapters. A tool that reads imports can't tell them apart, so
  review checks that only `yaml_source` and the scripts name `DataHubCatalog`.
- Import Linter sees an external package as one block: it can't forbid a part of `datahub`. Hence the
  Ruff rule.
- Neither tool sees a call to the clock or to a file. The test that compiles twice (REQ-502) will
  cover determinism.

## Considered options

- **[PyTestArch](https://zyskarch.github.io/pytestarch/)**: the closest to ArchUnit, with rules
  written as pytest tests. Our rules are layers and forbidden imports, which Import Linter declares
  in `pyproject.toml` without test code.
- **A test of our own over the `ast` module**: no dependency, but we would maintain the search for
  indirect imports.
- **Docstrings and review only**, as today: free, and silent the day a rule is broken.
- **Moving the modules into `core/`, `ports/` and `adapters/`**: clearer to a reader, but it changes
  every import for no change in behaviour. The contracts give the same guarantee without it.

## Consequences

- The receipt command is a second driving adapter: it compiles without going through `YamlSource`.
- A new source of files is a new `PathEntry`; a new question to the server is a new method of
  `Catalog`, and still needs its own ADR.
- If §5 is adopted, a new module fails CI until it is given a layer, and `dev` gains one dependency.
