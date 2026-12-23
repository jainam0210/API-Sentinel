import pytest
from pydantic import ValidationError

from api_sentinel.contracts.config import AuthConfig
from api_sentinel.security.redact import MASK, redact
from api_sentinel.store.capture import run_scope

FLAGGED = {"ref": "env:TENANT", "secret": False}


def test_what_each_scheme_keeps_secret():
    basic = AuthConfig(kind="basic", values={"username": "env:U", "password": "env:P"})
    assert basic.secret_references() == {"password": "env:P"}
    oauth = AuthConfig(
        kind="oauth2_cc",
        values={"client_id": "env:I", "client_secret": "env:S"},
        token_url="http://127.0.0.1/token",
    )
    assert oauth.secret_references() == {"client_secret": "env:S"}
    headers = AuthConfig(kind="headers", values={"X-Tenant": FLAGGED, "X-Key": "env:KEY"})
    assert headers.secret_names() == ["X-Key"]
    assert headers.credential_names() == ["X-Tenant", "X-Key"]  # Authentication writes both.
    assert headers.references() == {"X-Tenant": "env:TENANT", "X-Key": "env:KEY"}


@pytest.mark.parametrize(
    "name", ["Authorization", "Proxy-Authorization", "Cookie", "X-API-Key", "X-Session-Token"]
)
def test_a_credential_header_cannot_be_declared_public(name):
    with pytest.raises(ValidationError, match="always secret"):
        AuthConfig(kind="headers", values={name: FLAGGED})


@pytest.mark.parametrize(
    "kind,key", [("bearer", "token"), ("basic", "password"), ("basic", "username")]
)
def test_only_custom_headers_take_the_flag(kind, key):
    with pytest.raises(ValidationError, match="Only custom headers"):
        AuthConfig(kind=kind, values={key: FLAGGED})


def test_a_header_is_secret_unless_it_says_otherwise():
    headers = AuthConfig(kind="headers", values={"X-A": "env:A", "X-B": {"ref": "env:B"}})
    assert headers.secret_names() == ["X-A", "X-B"]
    assert headers.secret_references() == {"X-A": "env:A", "X-B": "env:B"}


def test_the_flag_accepts_nothing_but_a_reference_and_a_boolean():
    for value in ({"ref": "plaintext"}, {"ref": "env:A", "extra": 1}, {"secret": False}):
        with pytest.raises(ValidationError):
            AuthConfig(kind="headers", values={"X-Tenant": value})


def test_report_masking_leaves_identifiers_and_hides_the_rest(monkeypatch):
    monkeypatch.setenv("TENANT", "zq7")
    monkeypatch.setenv("KEY", "canary-key-value")
    headers = AuthConfig(kind="headers", values={"X-Tenant": FLAGGED, "X-Key": "env:KEY"})
    with run_scope(headers):
        safe = redact({"X-Tenant": "zq7", "X-Key": "canary-key-value", "note": "zq7"})
    assert safe == {"X-Tenant": "zq7", "X-Key": MASK, "note": "zq7"}
    monkeypatch.setenv("TENANT", "caller")
    basic = AuthConfig(kind="basic", values={"username": "env:TENANT", "password": "env:KEY"})
    with run_scope(basic):
        safe = redact({"who": "caller", "text": "Basic Y2FsbGVyOmNhbmFyeS1rZXktdmFsdWU="})
    assert safe == {"who": "caller", "text": f"Basic {MASK}"}
