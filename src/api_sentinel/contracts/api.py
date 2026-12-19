from typing import Literal

from pydantic import AwareDatetime, Field, SecretStr

from .config import Contract, RunConfig, Target
from .results import Data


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


class Cleanup(Contract):
    cases_removed: int


class Deleted(Contract):
    id: str


class Export(Contract):
    format: Literal["json", "md", "html", "junit", "sarif", "csv", "curl", "pytest"]
    content: str
    media_type: str


class SessionInput(Contract):
    value: SecretStr = Field(min_length=1, max_length=4096)


class SessionRef(Contract):
    reference: str
