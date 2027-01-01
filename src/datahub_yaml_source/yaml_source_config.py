import contextlib
import logging
import re
import subprocess
import sys
import tempfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any, NamedTuple

from datahub.configuration.git import GitInfo
from datahub.ingestion.source.common.http_connection_config import HTTPConnectionConfig
from datahub.ingestion.source.state.stale_entity_removal_handler import (
    StatefulStaleMetadataRemovalConfig,
)
from datahub.ingestion.source.state.stateful_ingestion_base import (
    StatefulIngestionConfigBase,
)
from pydantic import Field, field_validator, model_validator

from datahub_yaml_source.path_entries import (
    LocalPathEntry,
    PathEntry,
    S3PathEntry,
    path_entry,
)
from datahub_yaml_source.release import release_sort_id

logger = logging.getLogger(__name__)


def _https_clone_url(repo: Any) -> str | None:  # noqa: ANN401
    """Anonymous HTTPS clone URL derived from `repo`, or None if it can't be.

    Mirrors the 'org/repo' shorthand from `GitReference.simplify_repo_url`,
    since this runs on the raw value before the 'repo' field itself is
    validated -- `repo` is genuinely Any (raw pre-validation dict value),
    narrowed by the isinstance check below.
    """
    if not isinstance(repo, str):
        return None
    repo = repo.strip().rstrip("/")
    host = repo.split("/", 1)[0]
    if host in ("github.com", "gitlab.com"):
        repo = f"https://{repo}"
    elif "://" not in repo and repo.count("/") == 1:
        repo = f"https://github.com/{repo}"
    if not repo.startswith(("https://", "http://")):
        return None
    return repo if repo.endswith(".git") else f"{repo}.git"


class YamlGitInfo(GitInfo):
    """`GitInfo` whose clone defaults work out of the box, unlike core's.

    Core's `GitInfo.clone()` always clones through `repo_ssh_locator`, which
    it infers as an SSH URL even for a plain `https://` 'repo' -- so a public
    repo with no deploy key fails SSH auth with no key configured. And on
    Windows, GitPython's `kill_after_timeout` (used to enforce the default
    300s `clone_timeout`) is unconditionally unsupported, so the clone fails
    outright unless `clone_timeout` is None. Both are fixed here so a minimal
    'git_info: {repo: https://...}' recipe just works, on any OS.
    """

    @model_validator(mode="before")
    @classmethod
    def _apply_clone_defaults(cls, values: Any) -> Any:  # noqa: ANN401
        # A pydantic `mode="before"` validator genuinely receives/returns
        # Any -- the raw pre-validation input, narrowed by the isinstance
        # check below.
        if not isinstance(values, dict):
            return values
        values = dict(values)  # don't mutate the caller's dict

        # (1) With no deploy key, SSH auth can't succeed -- clone over HTTPS
        # instead, unless the user already pinned a locator explicitly.
        if (
            values.get("repo_ssh_locator") is None
            and values.get("deploy_key") is None
            and values.get("deploy_key_file") is None
        ):
            https_url = _https_clone_url(values.get("repo"))
            if https_url is not None:
                values["repo_ssh_locator"] = https_url
                logger.info(
                    "git_info: no deploy key configured, deriving an anonymous "
                    "HTTPS clone URL (%s) instead of core's default SSH "
                    "locator. Set 'repo_ssh_locator' explicitly to override.",
                    https_url,
                )

        # (2) GitPython's kill_after_timeout is not supported on Windows --
        # any non-None clone_timeout (including the library default of 300)
        # makes the clone fail outright there.
        if sys.platform == "win32":
            if values.get("clone_timeout") is not None:
                logger.warning(
                    "git_info: 'clone_timeout' is not supported on Windows "
                    "(GitPython's kill_after_timeout always fails there) -- "
                    "ignoring the configured value and disabling the timeout."
                )
            values["clone_timeout"] = None

        return values


class GitCloneError(Exception):
    """The repository of 'git_info' could not be cloned. Its cause is what the clone raised."""


def checked_out_commit(checkout: Path) -> str:
    """The SHA of the commit of a clone of 'git_info'."""
    # GitPython, which made the clone, runs the same program.
    command = ["git", "rev-parse", "HEAD"]
    return subprocess.run(
        command, cwd=checkout, check=True, capture_output=True, text=True
    ).stdout.strip()


class OpenedPathEntries(NamedTuple):
    """The entries of 'path', which can be checked, listed and read while they are open."""

    entries: list[PathEntry]
    checkout: Path | None  # Of 'git_info', if it is set.


class YamlSourceConfig(StatefulIngestionConfigBase[StatefulStaleMetadataRemovalConfig]):
    """Source configuration for the YAML metadata-as-code connector.

    This source has no connection of its own -- every platform, environment,
    and instance is declared per-entity inside the YAML files themselves.
    """

    path: str | list[str] | None = Field(
        default=None,
        description="One or more locations to scan for '*.yml' / '*.yaml' metadata "
        "files: a local directory (scanned recursively, but for hidden files and "
        "directories such as '.github'), an 's3://bucket/prefix' "
        "(scanned recursively too, requires 'aws_connection'), or an "
        "'https://.../file.yml' URL naming a single file (HTTP has no directory "
        "listing, so each URL must point at one file -- since the format is "
        "multi-document YAML, one URL can still carry a whole catalog; requires "
        "'http_connection' only for authenticated endpoints). Accepts a list to "
        "combine several locations in one recipe. When 'git_info' is not set, this "
        "is required. When 'git_info' is set, a relative local-directory entry is "
        "resolved against the cloned checkout -- use '.' (the default) to scan the "
        "whole repository, or a subdirectory to scope the scan to a subtree; "
        "'s3://'/'http(s)://' entries are not allowed together with 'git_info'.",
    )

    aws_connection: dict[str, Any] | None = Field(
        default=None,
        description="AWS credentials/config for reading 's3://' entries in 'path', "
        "in the same shape as other DataHub sources' 'aws_connection' "
        "(aws_access_key_id, aws_secret_access_key, aws_role, aws_profile, "
        "aws_region, ...). Required whenever 'path' includes an 's3://' entry -- "
        "set it to an empty mapping ('{}') to use the default boto3 credential "
        "chain (env vars, ~/.aws/credentials, instance role, ...) instead of "
        "explicit keys. Requires the 's3' extra "
        "(`pip install datahub-yaml-source[s3]`).",
    )

    http_connection: HTTPConnectionConfig | None = Field(
        default=None,
        description="Authentication/TLS options for reading 'http(s)://' entries in "
        "'path' (bearer token or basic auth, TLS certificate verification). Not "
        "required for a public, unauthenticated URL.",
    )

    max_input_file_bytes: int | None = Field(
        default=None,
        description="Reject any individual scanned file larger than this many bytes: a "
        "Document problem, which fails the run unless 'fail_on_unresolved_reference' is "
        "false. Mainly a safety cap for remote "
        "('s3://'/'http(s)://') entries in 'path', where an unexpectedly large file "
        "would otherwise be pulled fully into memory before parsing. Unset "
        "(default) means no limit.",
    )

    git_info: YamlGitInfo | None = Field(
        default=None,
        description="Git repository to shallow-clone before scanning, instead of "
        "reading from an already-checked-out local directory. 'repo' accepts an "
        "https://github.com/... or https://gitlab.com/... URL (or 'org/repo' "
        "shorthand for GitHub), and should NOT end in '.git'. For a PUBLIC repo "
        "with no deploy key, the clone URL is automatically derived as the "
        "'https://.../repo.git' anonymous clone URL (set 'repo_ssh_locator' "
        "explicitly to override, e.g. to force an ambient SSH key instead). For "
        "a PRIVATE repo, set 'deploy_key_file' or 'deploy_key' to an SSH deploy "
        "key with read access; the SSH clone URL is then inferred automatically "
        "for GitHub/GitLab. 'clone_timeout' (default 300s) is automatically "
        "disabled on Windows, where GitPython's kill_after_timeout is not "
        "supported and would otherwise make every clone fail outright; set it "
        "explicitly to override on any OS. Requires the 'git' extra "
        "(`pip install datahub-yaml-source[git]`).",
    )

    fail_on_unresolved_reference: bool = Field(
        default=True,
        description="Strict mode for Document problems, on by default. The run fails "
        "on any of them, before it writes anything; if false, it warns and goes on. "
        "They are: a YAML document that doesn't parse, "
        "repeats a key within a mapping, has an unknown field at any depth, a field that "
        "its assertion doesn't use or a value outside its closed list, has a property "
        "value or the value of a frequency that YAML rewrites, a number that YAML reads in "
        "base 8, 16, 2 or 60 for lack of quotes, or a structured property value that its "
        "type doesn't allow (at the first one, while loading), and, "
        "listed together before anything is written, a reference to a tag, domain, "
        "glossary term or node, application, structured property, container, "
        "logical parent or foreign key dataset declared nowhere in the scanned "
        "files (any dataset, with 'external_datasets' set), a column of an unknown "
        "type, declared more than once by its dataset or missing from "
        "the schema its dataset declares, a skipped column-level 'logicalParent', "
        "an entity declared by several documents, events that DataHub can't tell apart, "
        "or a document that fails to build. "
        "It also fails, with nothing written, on a 'path' entry that can't be used "
        "(missing, or no object matches its S3 prefix, not a directory, can't be "
        "listed or fetched, a glob in a URL): not a Document problem, "
        "and, if false, reported as a failure while the other entries are still emitted. "
        "Dry runs and previews fail too.",
    )

    external_datasets: list[str] | None = Field(
        default=None,
        description="Datasets the scanned files may refer to without declaring them, "
        "because another source ingests them: regular expressions, each matched in "
        "full against '<platform>:<name>' (a platform instance is part of the name, "
        "'<instance>.<name>'; the environment is not), e.g. "
        "'postgres:dwh\\..*'. When set, a reference to any other undeclared dataset is "
        "a Document problem; an empty list means that every dataset must be declared. "
        "When not set, only undeclared logical parents and foreign key datasets are "
        "Document problems, and the others are summed up in one 'info' entry.",
    )

    strict_version: bool = Field(
        default=False,
        description="If true, fail at start-up -- before anything is emitted -- "
        "instead of warning when the target DataHub server is outside the "
        "supported range (compared per minor), when its version can't be read or "
        "it is DataHub Cloud, or when the run has no DataHub graph to read it "
        "from (e.g. a 'file' sink without a top-level 'datahub_api' block). Also "
        "fails, before the first write, a run that sends column-level "
        "'logicalParent', or assignments of structured properties it also defines, "
        "through an asynchronous sink with no Commit wait (see "
        "'commit_wait_seconds'); a dry run only warns about it.",
    )

    commit_wait_seconds: float = Field(
        default=120,
        ge=0,
        description="Commit wait: every 'logicalParent' and 'structuredProperties' "
        "(the Deferred aspects) is emitted last. With a sink that may deliver writes "
        "out of order (a 'datahub-rest' sink not in 'mode: SYNC', or 'datahub-kafka') "
        "and a DataHub graph, they wait until the server shows the columns each "
        "column-level link joins and the definition of each assigned property, read "
        "every 2 s for at most this many seconds. Only the schemas and definitions "
        "this run emits are waited for. On timeout or a failed read, a warning, and "
        "they are emitted anyway. Never in a dry run. 0 turns the wait "
        "off: they are still emitted last. "
        "The default leaves room for the 30 s a 'datahub-rest' sink in 'ASYNC_BATCH' "
        "may hold a partial batch.",
    )

    check_credentials: bool = Field(
        default=True,
        description="If true, check at start-up -- before anything is emitted, "
        "'--dry-run' included -- that the DataHub server accepts the access token "
        "of this run's graph (the 'datahub-rest' sink or a top-level 'datahub_api' "
        "block), with one authenticated GraphQL call ('me'). A token the server "
        "rejects (HTTP 401/403) fails the run with one error naming the token as "
        "the cause; a network error or a 5xx on that call is a warning and "
        "ingestion continues. Skipped when the run has no DataHub graph. Set to "
        "false when the ingestion token can't run GraphQL queries.",
    )

    release_version: str | None = Field(
        default=None,
        description="Release run: an 'X.Y.Z' version (e.g. a git tag without its 'v'). "
        "Besides what a normal run emits, every dataset declared in the scanned "
        "files then gets a frozen version: a copy of the dataset under the URN of "
        "the same dataset named '<name>@X.Y.Z', whose references to other datasets "
        "of the run point at their frozen versions of the same release. The frozen "
        "version and the dataset itself get 'versionProperties' in one version set "
        "per dataset: label 'X.Y.Z' for the frozen version, "
        "'current_version_label' for the dataset, which stays the set's latest "
        "version, so search keeps showing it. Frozen versions are reached through "
        "the dataset's version history. A 'datahub-rest' sink must run in "
        "'mode: SYNC', since the release writes must reach the server in order "
        "(checked at start-up). Refused in a preview ('--preview'), which could stop "
        "between the writes of one dataset's versions: use '--dry-run'. Not "
        "compatible with an enabled "
        "'stateful_ingestion', which would soft-delete the frozen versions on the "
        "next normal run.",
    )

    current_version_label: str = Field(
        default="current",
        description="Version label of a dataset itself in its version set, on a "
        "release run (see 'release_version').",
    )

    stateful_ingestion: StatefulStaleMetadataRemovalConfig | None = Field(
        default=None,
        description="Stateful ingestion configuration for stale entity removal. "
        "Enable this to automatically soft-delete entities that were removed "
        "from the YAML files since the last run. Nothing is removed by a run "
        "where a document fails to parse or build, or a 'path' entry can't be used.",
    )

    @field_validator("external_datasets")
    @classmethod
    def _validate_external_datasets(cls, patterns: list[str] | None) -> list[str] | None:
        for pattern in patterns or []:
            try:
                re.compile(pattern)
            except re.error as e:
                raise ValueError(f"'{pattern}' is not a valid regular expression: {e}") from e
        return patterns

    @model_validator(mode="after")
    def _default_path_and_require_source(self) -> "YamlSourceConfig":
        if self.git_info is not None:
            if self.path is None:
                self.path = "."
        elif self.path is None:
            raise ValueError("'path' is required when 'git_info' is not set.")
        return self

    @model_validator(mode="after")
    def _validate_release(self) -> "YamlSourceConfig":
        if self.release_version is None:
            return self
        try:
            release_sort_id(self.release_version)
        except ValueError as e:
            raise ValueError(f"'release_version' {e}.") from e
        if self.stateful_ingestion is not None and self.stateful_ingestion.enabled:
            raise ValueError(
                "'release_version' can't be used with 'stateful_ingestion' enabled: the "
                "next normal run would soft-delete the frozen versions as stale."
            )
        if not self.current_version_label.strip():
            raise ValueError("'current_version_label' must not be empty.")
        return self

    @contextlib.contextmanager
    def open_path_entries(self) -> Iterator[OpenedPathEntries]:
        """Every entry of 'path', from a clone of 'git_info' if it is set.

        Raises `GitCloneError` if the clone fails, and only then: an error of the caller's
        goes through as it is. The checkout is deleted on exit: read every file before.
        """
        if self.git_info is None:
            yield OpenedPathEntries(self._path_entries(), checkout=None)
            return
        # A checkout that can't be deleted (on Windows, a file still in use) must not
        # hide what the caller has to say.
        with tempfile.TemporaryDirectory(
            prefix="yaml_source_git_", ignore_cleanup_errors=True
        ) as tmp_dir:
            try:
                checkout = self.git_info.clone(tmp_path=tmp_dir)
            except Exception as e:
                raise GitCloneError(f"Could not clone git_info repository: {e}") from e
            yield OpenedPathEntries(self._path_entries(checkout), checkout)

    def _path_entries(self, checkout_dir: Path | None = None) -> list[PathEntry]:
        """Every entry of 'path'. A relative local one is relative to the git checkout, if
        there is one."""
        if self.path is None:
            return []
        return [
            path_entry(
                location,
                base_dir=checkout_dir,
                aws_connection=self.aws_connection,
                http_connection=self.http_connection,
            )
            for location in ([self.path] if isinstance(self.path, str) else self.path)
        ]

    @model_validator(mode="after")
    def _validate_path_entries(self) -> "YamlSourceConfig":
        for entry in self._path_entries():
            if isinstance(entry, S3PathEntry) and self.aws_connection is None:
                raise ValueError(
                    f"'aws_connection' is required when 'path' includes an s3:// entry: {entry}"
                )
            if self.git_info is not None and not isinstance(entry, LocalPathEntry):
                raise ValueError(
                    f"'path' entries cannot be s3:// or http(s):// URIs when "
                    f"'git_info' is set (they are resolved against the git "
                    f"checkout, not fetched remotely): {entry}"
                )
        return self
