import secrets
from typing import Annotated, Literal, Self

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    JsonValue,
    field_validator,
    model_validator,
)

from api_sentinel.security.redact import REFERENCE, always_sensitive, require_safe_options


class Contract(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        revalidate_instances="always",
        allow_inf_nan=False,
        populate_by_name=True,
        hide_input_in_errors=True,
    )


Ref = Annotated[str, Field(pattern=REFERENCE)]
Method = Literal["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD", "TRACE"]
SAFE: list[Method] = ["GET", "HEAD", "OPTIONS"]


class Target(Contract):
    name: str
    base_url: HttpUrl
    env_kind: Literal["local", "test", "staging", "production"]
    authorized_by: str = Field(min_length=1)
    authorized_at: AwareDatetime
    allow_private_network: bool = False
    allowed_methods: list[Method] = SAFE
    extra_allowed_hosts: list[str] = []

    @field_validator("base_url")
    @classmethod
    def origin(cls, url: HttpUrl) -> HttpUrl:
        if url.username or url.password or url.query or url.fragment:
            raise ValueError("Target URL cannot contain credentials, query or fragment")
        return url


class CredentialRef(Contract):
    """A custom header reference that states whether its value is secret."""

    ref: Ref
    secret: bool = True


# Parts of a scheme that name the caller. They are not secrets (D-log-54).
IDENTIFIERS = frozenset({("basic", "username"), ("oauth2_cc", "client_id")})


class AuthConfig(Contract):
    kind: Literal["none", "bearer", "api_key", "basic", "headers", "oauth2_cc"] = "none"
    values: dict[str, Ref | CredentialRef] = {}
    location: Literal["header", "query", "cookie"] | None = None
    name: str | None = None
    token_url: HttpUrl | None = None
    scopes: list[str] = []

    def references(self) -> dict[str, str]:
        return {
            key: value if isinstance(value, str) else value.ref
            for key, value in self.values.items()
        }

    def is_secret(self, key: str) -> bool:
        value = self.values[key]
        if (self.kind, key) in IDENTIFIERS:
            return False
        return value.secret if isinstance(value, CredentialRef) else True

    def secret_references(self) -> dict[str, str]:
        """The references whose values are masked and have a minimum length."""
        return {key: ref for key, ref in self.references().items() if self.is_secret(key)}

    def secret_names(self) -> list[str]:
        """The header, query and cookie names whose whole value is masked."""
        if self.kind == "headers":
            return [name for name in self.values if self.is_secret(name)]
        return self.credential_names()

    def credential_names(self) -> list[str]:
        """Every name that authentication writes, secret or not."""
        if self.kind == "headers":
            return list(self.values)
        if self.kind == "api_key" and self.name:
            return [self.name]
        return []

    @model_validator(mode="after")
    def credentials(self) -> Self:
        if self.kind != "none" and not self.values:
            raise ValueError("Credential references required")
        for key, value in self.values.items():
            if not isinstance(value, CredentialRef):
                continue
            if self.kind != "headers":
                raise ValueError("Only custom headers can state whether they are secret")
            if not value.secret and always_sensitive(key):
                raise ValueError("A header that carries credentials is always secret")
        if self.kind == "api_key" and not (self.location and self.name):
            raise ValueError("API key requires location and name")
        if self.token_url and (
            self.token_url.username
            or self.token_url.password
            or self.token_url.query
            or self.token_url.fragment
        ):
            raise ValueError("Invalid token URL")
        if self.kind == "oauth2_cc" and not self.token_url:
            raise ValueError("Missing token URL")
        return self


class Selection(Contract):
    operation_ids: list[str] = []
    tags: list[str] = []
    methods: list[Method] = []
    path_glob: str = "*"
    exclude: list[str] = []


class Limits(Contract):
    max_examples_per_op: int = Field(default=50, ge=1, le=10000)
    max_requests_total: int = Field(default=1000, ge=1, le=1440000)
    max_run_seconds: int = Field(default=300, ge=1, le=7200)
    request_timeout_s: float = Field(default=10, gt=0, le=120)
    rate_limit_rps: float = Field(default=2, gt=0, le=200)
    concurrency: int = Field(default=1, ge=1, le=32)
    max_request_bytes: int = Field(default=1048576, ge=1, le=16777216)
    max_response_bytes: int = Field(default=1048576, ge=1, le=16777216)
    max_stateful_steps: int = Field(default=10, ge=1, le=1000)


class Strategy(Contract):
    enabled: bool = False
    options: dict[str, JsonValue] = {}

    @model_validator(mode="after")
    def check_options(self) -> Self:
        require_safe_options(self.options)
        return self


class Strategies(Contract):
    examples: Strategy = Strategy(enabled=True)
    positive: Strategy = Strategy(enabled=True)
    negative: Strategy = Strategy()
    boundary: Strategy = Strategy()
    stateful: Strategy = Strategy()
    performance: Strategy = Strategy()


class InvariantSpec(Contract):
    name: str
    operation: str
    assertion: str = Field(alias="assert")


class Checks(Contract):
    enabled: list[str] = [
        "not_a_server_error",
        "status_code_conformance",
        "content_type_conformance",
        "response_schema_conformance",
        "response_headers_conformance",
        "negative_data_rejection",
        "positive_data_acceptance",
        "ignored_auth",
    ]
    invariants: list[InvariantSpec] = []
    ignore_volatile: list[str] = []


class RunConfig(Contract):
    project_id: str
    spec_version_id: str
    target: Target
    auth: AuthConfig = AuthConfig()
    selection: Selection = Selection()
    strategies: Strategies = Strategies()
    limits: Limits = Limits()
    checks: Checks = Checks()
    seed: int = Field(default_factory=lambda: secrets.randbits(53), ge=0, le=2**53 - 1)
    engine_versions: dict[str, str] = {}
    allow_unsafe_production: bool = False

    @model_validator(mode="after")
    def safety(self) -> Self:
        if names := self.auth.credential_names():
            for strategy in type(self.strategies).model_fields:
                require_safe_options(getattr(self.strategies, strategy).options, names)
        require_safe_options(self.engine_versions)
        t = self.target
        if self.auth.token_url and self.auth.token_url.host not in t.extra_allowed_hosts:
            raise ValueError("OAuth host must be explicitly allowed")
        if (
            t.env_kind == "production"
            and not self.allow_unsafe_production
            and (
                set(t.allowed_methods + self.selection.methods) - set(SAFE)
                or self.strategies.stateful.enabled
                or self.strategies.negative.enabled
                or self.strategies.boundary.enabled
                or self.strategies.performance.enabled
                or self.limits.rate_limit_rps > 2
            )
        ):
            raise ValueError("Unsafe production configuration")
        return self
