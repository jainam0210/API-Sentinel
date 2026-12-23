import pytest

from api_sentinel.contracts.config import AuthConfig, Limits
from api_sentinel.engine.auth import Credentials
from api_sentinel.engine.budget import Budget
from api_sentinel.security.credentials import WeakCredential
from api_sentinel.security.fetch import Reply
from api_sentinel.security.targets import Pins


def credentials(kind, values, **kw):
    return Credentials(
        AuthConfig(kind=kind, values=values, **kw),
        {"x": "fixture-value"},
        Pins(True),
        Budget(Limits(rate_limit_rps=200), lambda: False),
    )


@pytest.mark.parametrize("length,accepted", [(7, False), (8, True)])
def test_the_engine_requires_eight_characters(monkeypatch, length, accepted):
    monkeypatch.setenv("FIXTURE", "z" * length)
    if accepted:
        credentials("bearer", {"token": "env:FIXTURE"})
        return
    with pytest.raises(WeakCredential) as refused:
        credentials("bearer", {"token": "env:FIXTURE"})
    assert str(refused.value) == "Credential 'token' from env:FIXTURE is shorter than 8 characters"


@pytest.mark.parametrize(
    "kind,values,refused",
    [
        ("basic", {"username": "env:SHORT", "password": "env:LONG"}, None),
        ("basic", {"username": "env:LONG", "password": "env:SHORT"}, "password"),
        ("oauth2_cc", {"client_id": "env:SHORT", "client_secret": "env:LONG"}, None),
        ("oauth2_cc", {"client_id": "env:LONG", "client_secret": "env:SHORT"}, "client_secret"),
        ("headers", {"X-Tenant": {"ref": "env:SHORT", "secret": False}}, None),
        ("headers", {"X-Tenant": {"ref": "env:SHORT", "secret": True}}, "X-Tenant"),
        ("headers", {"X-Tenant": "env:SHORT"}, "X-Tenant"),
        # The object form is secret unless it says otherwise.
        ("headers", {"X-Tenant": {"ref": "env:SHORT"}}, "X-Tenant"),
        # An identifier's name means nothing outside its own scheme.
        ("headers", {"username": "env:SHORT"}, "username"),
        ("bearer", {"token": "env:SHORT"}, "token"),
    ],
)
def test_only_identifiers_may_be_short_and_only_they_are_unmasked(
    monkeypatch, kind, values, refused
):
    monkeypatch.setenv("SHORT", "zq7")
    monkeypatch.setenv("LONG", "long-enough")
    extra = {"token_url": "http://127.0.0.1/token"} if kind == "oauth2_cc" else {}
    if refused:
        with pytest.raises(WeakCredential, match=f"^Credential '{refused}' from env:SHORT is"):
            credentials(kind, values, **extra)
        return
    assert "zq7" not in credentials(kind, values, **extra).masks()


def test_the_encoded_pair_is_masked_before_anything_is_sent():
    """It holds the identifier, so it is secret although the username alone is not."""
    basic_pair = credentials("basic", {"username": "session:x", "password": "session:x"})
    assert "Zml4dHVyZS12YWx1ZTpmaXh0dXJlLXZhbHVl" in basic_pair.masks()
    oauth = credentials(
        "oauth2_cc",
        {"client_id": "session:x", "client_secret": "session:x"},
        token_url="http://127.0.0.1/token",
    )
    assert "Zml4dHVyZS12YWx1ZTpmaXh0dXJlLXZhbHVl" in oauth.masks()


@pytest.mark.parametrize(
    "kind,values,expected",
    [
        ("none", {}, {}),
        ("bearer", {"token": "session:x"}, {"Authorization": "Bearer fixture-value"}),
        (
            "basic",
            {"username": "env:FIXTURE", "password": "session:x"},
            {"Authorization": "Basic dXNlci1uYW1lOmZpeHR1cmUtdmFsdWU="},
        ),
        ("headers", {"X-Key": "session:x"}, {"X-Key": "fixture-value"}),
    ],
)
def test_kinds(monkeypatch, kind, values, expected):
    monkeypatch.setenv("FIXTURE", "user-name")
    headers = {}
    credentials(kind, values).apply(headers, {}, {})
    assert headers == expected


@pytest.mark.parametrize("i,location", list(enumerate(["header", "query", "cookie"])))
def test_key(i, location):
    destinations = [{}, {}, {}]
    credentials("api_key", {"value": "session:x"}, name="key", location=location).apply(
        *destinations
    )
    assert destinations[i] == {"key": "fixture-value"}


def test_expiry(monkeypatch):
    calls = []

    def token(*args):
        calls.append(args)
        return Reply(200, {}, b'{"access_token":"fresh","expires_in":0}', False)

    monkeypatch.setattr("api_sentinel.engine.auth.exchange", token)
    cred = credentials(
        "oauth2_cc",
        {"client_id": "session:x", "client_secret": "session:x"},
        token_url="http://127.0.0.1/token",
        scopes=["read"],
    )
    for _ in range(2):
        headers = {}
        cred.apply(headers, {}, {})
        assert headers["Authorization"] == "Bearer fresh"
    assert len(calls) == 2 and b"scope=read" in calls[0][4]
