# Hexagonal architecture: a core that knows no server

**Status**: accepted (2026-12-30)

## Context

The package has grown by steps toward ports and adapters, without a document that says so.
[ADR-0008](0008-release-runs-read-the-server.md) and
[ADR-0009](0009-schema-wait-before-logical-parents.md) let a run read the server, which went behind
one interface, `Catalog`. The files to read are behind another, `PathEntry`.
[ADR-0010](0010-closed-input-contract-and-gms-receipt.md) requires compiling to be pure, because a
second program, the receipt command, will compile the same YAML again.

Only docstrings stated these rules, and nothing checked them. One import in a builder was enough to
break them, and the tests would still have passed.

## Decision

1. **The package is a hexagon.** Dependencies point inward only.

   ```mermaid
   graph LR
       DH[DataHub pipeline] --> YS[yaml_source]
       CLI[verify, the receipt command] --> CO
       CLI --> RUN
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
   | **Core** | `models`, `input_contract`, `structured_values`, `parsed_repository`, `loading_findings`, `urns`, `references`, `dataset_references`, `duplicate_entities`, `duplicate_events`, `emitted_urns`, `emitted_aspects`, `builders`, `kinds`, `compiling`, `yaml_source_report` | itself |
   | **Ports** | `PathEntry` in `path_entries` (files to read), `Catalog` in `catalog` (what the server holds) | - |
   | **Run steps** | `loader`, `deferred_aspects`, `commit_wait`, `release`, `read_back`, `receipt`, `minimum_server_version`, `stale_removal`, `yaml_source_config` | the core, the ports, and what `delivery` and `server_version` say of the run |
   | **Adapters, driven** | `LocalPathEntry`, `S3PathEntry`, `HttpPathEntry`, `DataHubCatalog`, `credentials`, `server_version`, `delivery` | the network, the server, the run's context |
   | **Adapters, driving** | `yaml_source`, `verify` | everything: they put the parts together |

2. **The core uses no server, no network, no file and no clock.** It receives documents and gives
   aspects or Document problems.

3. **DataHub's SDK classes are allowed in the core.** Aspects, URNs and work units are the language
   of its output, not a technical detail: hiding them behind our own classes would copy the whole
   metadata model. What the core must not use is the part of the SDK that talks to a server
   (`datahub.ingestion.graph`) or reads the run (`datahub.ingestion.run`).

4. **A port exists where there are two implementations.** `PathEntry` has three. `Catalog` has the
   server and the in-memory one of the tests. We don't add an interface for a single implementation.

5. **The rules are tests**, as with ArchUnit for Java.
   [PyTestArch](https://zyskarch.github.io/pytestarch/) reads the imports of the source, and
   `tests/unit/test_architecture.py` checks that:

   - each module has one place in the table above, so a new module must be given one;
   - dependencies point inward: no part imports one that is further out;
   - `requests`, `yaml`, `os`, `pathlib`, `time`, `subprocess`, and the parts of the SDK that reach a server, S3,
     git or the run are imported only by the modules listed there.

   They run with the unit tests, on every CI leg. A failure names the two modules.

## Known gaps

- `YamlSourceReport` is in the core but extends a report class of the SDK's stale entity removal. It
  holds data only.
- Each port is in the same file as its adapters, and the tests see modules, not classes. Review
  checks that only `yaml_source`, `verify` and the scripts name `DataHubCatalog`.
- The tests see imports, not calls: `open()` or `datetime.now()` in the core would pass.
  `tests/unit/test_deterministic_compiling.py` (REQ-502) covers the clock and the network by their
  effect: it compiles the integration fixture under two hash seeds, another date and no network.

## Considered options

- **[Import Linter](https://import-linter.readthedocs.io)**: rules declared in `pyproject.toml`, and
  indirect imports followed. Tried, and the code passed too. But it sees an external package as one
  block, so it can't forbid `datahub.ingestion.graph` alone: a second tool was needed. PyTestArch
  does it all, in the tests we already run. It checks direct imports only, which is enough: no
  module of the core may import anything outside it, so no chain can leave it.
- **A test of our own over the `ast` module**: no dependency, but we would maintain the reading
  of imports ourselves.
- **Docstrings and review only**, as before: free, and silent the day a rule is broken.
- **Moving the modules into `core/`, `ports/` and `adapters/`**: clearer to a reader, but it changes
  every import for no change in behaviour. The tests give the same guarantee without it.

## Consequences

- The receipt command is a second driving adapter: it compiles without going through `YamlSource`.
- A new source of files is a new `PathEntry`; a new question to the server is a new method of
  `Catalog`, and still needs its own ADR.
- A new module fails the tests until it is given a place, in this ADR and in the test. `dev` gains
  one dependency.
