import re
import secrets
from collections.abc import Mapping, Sequence
from typing import Annotated, Any, Literal, Self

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
# Every method a local or test target takes by default. TRACE stays opt-in.
WRITABLE: list[Method] = ["GET", "HEAD", "OPTIONS", "POST", "PUT", "PATCH", "DELETE"]


def full_url(url: HttpUrl) -> str:
    """The URL with its port written out, so two local targets never look alike."""
    path = (url.path or "").rstrip("/")
    return f"{url.scheme}://{url.host}:{url.port}{path}"


# Environments that may be written to by default, and the request rate they start with.
WRITABLE_ENVIRONMENTS = ("local", "test")
WRITABLE_RATE = 20


class Target(Contract):
    name: str
    base_url: HttpUrl
    env_kind: Literal["local", "test", "staging", "production"]
    authorized_by: str = Field(min_length=1)
    authorized_at: AwareDatetime
    allow_private_network: bool = False
    allowed_methods: list[Method] = SAFE
    extra_allowed_hosts: list[str] = []

    @model_validator(mode="before")
    @classmethod
    def environment_defaults(cls, data: Any) -> Any:
        """Local and test targets take every method except TRACE unless told otherwise."""
        if (
            isinstance(data, dict)
            and data.get("env_kind") in WRITABLE_ENVIRONMENTS
            and "allowed_methods" not in data
        ):
            return {**data, "allowed_methods": list(WRITABLE)}
        return data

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
# Carries the position of a header reference and nothing that was sent.
EXTRA_EQUALS = (
    "Header reference {} has an extra =. Write each header as Name=env:VARIABLE or Name=session:ID"
)
_EXTRA_EQUALS = re.compile(re.escape(EXTRA_EQUALS).replace(re.escape("{}"), r"\d+"))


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

    @model_validator(mode="before")
    @classmethod
    def one_equals_sign(cls, data: Any) -> Any:
        """A header reference written as Name=reference has one =. The message names the entry."""
        if not (isinstance(data, dict) and data.get("kind") == "headers"):
            return data
        values = data.get("values")
        for number, (name, value) in (
            enumerate(values.items(), 1) if isinstance(values, dict) else ()
        ):
            ref = value.get("ref") if isinstance(value, dict) else value
            if any(isinstance(part, str) and "=" in part for part in (name, ref)):
                raise ValueError(EXTRA_EQUALS.format(number))
        return data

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
        if self.kind == "api_key" and not (self.location and (self.name or "").strip()):
            raise ValueError(
                "API key requires a location and a key name, for example header X-API-Key"
            )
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
    label: str | None = Field(default=None, max_length=200, description="A name for people.")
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

    @model_validator(mode="before")
    @classmethod
    def environment_rate(cls, data: Any) -> Any:
        """A local or test run can finish its default budget at the default rate."""
        if not isinstance(data, dict):
            return data
        target, limits = data.get("target"), data.get("limits", {})
        kind = (
            target.get("env_kind")
            if isinstance(target, dict)
            else getattr(target, "env_kind", None)
        )
        if (
            kind in WRITABLE_ENVIRONMENTS
            and isinstance(limits, dict)
            and "rate_limit_rps" not in limits
        ):
            return {**data, "limits": {**limits, "rate_limit_rps": WRITABLE_RATE}}
        return data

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


REFERENCE_MESSAGE = "Use env:VARIABLE or session:ID"
# Messages written here, safe to show because none of them repeats what was sent.
SHOWN_MESSAGES = frozenset(
    {
        "Credential references required",
        "Only custom headers can state whether they are secret",
        "A header that carries credentials is always secret",
        "API key requires a location and a key name, for example header X-API-Key",
        "Invalid token URL",
        "Missing token URL",
        "OAuth host must be explicitly allowed",
        "Unsafe production configuration",
        "Target URL cannot contain credentials, query or fragment",
    }
)


def explain_invalid(errors: Sequence[Mapping[str, Any]]) -> list[tuple[list[str], str]]:
    """The validation errors that can be explained, as field location and message.

    Locations stop before anything the sender chose, so no input is echoed.
    """
    found: dict[tuple[tuple[str, ...], str], None] = {}
    for error in errors:
        loc = [part for part in error["loc"] if isinstance(part, str)]
        if "auth" in loc and "values" in loc[loc.index("auth") :]:
            fields = loc[: loc.index("values", loc.index("auth")) + 1]
            found[tuple(fields), REFERENCE_MESSAGE] = None
            continue
        message = str(error["msg"]).removeprefix("Value error, ")
        if message in SHOWN_MESSAGES or _EXTRA_EQUALS.fullmatch(message):
            found[tuple(loc), message] = None
    return [(list(fields), message) for fields, message in found]
