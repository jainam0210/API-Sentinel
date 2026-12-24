from typing import Literal

from pydantic import AwareDatetime, Field, SecretStr

from .config import Contract, RunConfig, Target
from .results import Data, RunWarning


class Name(Contract):
    name: str = Field(min_length=1)


class Project(Name):
    id: str
    created_at: AwareDatetime


class SpecImport(Name):
    project_id: str
    source_kind: Literal["file", "url", "paste"]
    source: str
    label: str


class Specification(Name):
    id: str
    project_id: str


class SecurityScheme(Contract):
    """One scheme the specification declares, enough to prefill an authentication form."""

    id: str
    type: str = Field(description="apiKey, http, oauth2, openIdConnect, or basic in Swagger 2.")
    scheme: str | None = Field(default=None, description="The HTTP scheme, such as bearer.")
    location: str | None = Field(default=None, description="header, query or cookie for apiKey.")
    name: str | None = Field(default=None, description="The header or parameter name for apiKey.")


class SpecVersion(Contract):
    id: str
    spec_id: str
    label: str
    sha256: str
    source_kind: Literal["file", "url", "paste"]
    source_ref: str
    openapi_version: str
    imported_at: AwareDatetime
    unsupported: list[str] = Field(default_factory=list)
    security_schemes: list[SecurityScheme] = Field(default_factory=list)


class Operation(Contract):
    operation_id: str
    method: str
    path: str
    tags: list[str]
    summary: str
    description: str = ""
    parameters: list[Data]
    request: Data
    responses: Data
    security: list[Data]
    links: Data
    unsupported: list[str]
    coverage: float = Field(
        ge=0,
        le=1,
        description="Fraction exercised for this version, 0 before the first case and 1 afterwards.",
    )
    failure_count: int
    security_schemes: list[SecurityScheme] = Field(
        default_factory=list, description="The schemes this operation's security names."
    )


class TargetInput(Target):
    project_id: str


class SavedTarget(TargetInput):
    id: str


class ConfigInput(Name):
    config: RunConfig


class SavedConfig(ConfigInput):
    id: str


class Settings(Contract):
    retention_runs: int = Field(20, ge=1)
    max_concurrent_runs: int = Field(1, ge=1, le=2)


class StorageSettings(Settings):
    data_dir: str
    database_path: str | None = None
    database_size_bytes: int | None = Field(
        default=None, description="Size of the database file and its write-ahead log."
    )


class ProjectCleanup(Contract):
    project_id: str
    project_name: str
    runs_checked: int = Field(description="Finished runs in the project.")
    runs_kept_in_full: int
    protected_cases: int = Field(
        description="Failing and replay cases still stored for runs older than retention keeps."
    )
    cases_removed: int


class Cleanup(Contract):
    cases_removed: int
    retention_runs: int | None = Field(default=None, description="Applies to each project.")
    projects: list[ProjectCleanup] = Field(default_factory=list)


class ConfigCheck(Contract):
    """What is already known to limit a run that has not started. None of it blocks the run."""

    warnings: list[RunWarning]


class Deleted(Contract):
    id: str


class Export(Contract):
    format: Literal["json", "md", "html", "junit", "sarif", "csv", "curl", "pytest"]
    content: str
    media_type: str
    placeholders: dict[str, str] = Field(
        default_factory=dict,
        description="For cURL: each variable the commands read, and its credential reference.",
    )


class SessionInput(Contract):
    value: SecretStr = Field(min_length=1, max_length=4096)


class SessionRef(Contract):
    reference: str
