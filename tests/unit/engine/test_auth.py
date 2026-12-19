import pytest

from api_sentinel.contracts.config import AuthConfig, Limits
from api_sentinel.engine.auth import Credentials
from api_sentinel.engine.budget import Budget
from api_sentinel.security.fetch import Reply
from api_sentinel.security.targets import Pins


def credentials(kind, values, **kw):
    return Credentials(
        AuthConfig(kind=kind, values=values, **kw),
        {"x": "fixture"},
        Pins(True),
        Budget(Limits(rate_limit_rps=200), lambda: False),
    )


@pytest.mark.parametrize(
    "kind,values,expected",
    [
        ("none", {}, {}),
        ("bearer", {"token": "session:x"}, {"Authorization": "Bearer fixture"}),
        (
            "basic",
            {"username": "env:FIXTURE", "password": "session:x"},
            {"Authorization": "Basic dTpmaXh0dXJl"},
        ),
        ("headers", {"X-Key": "session:x"}, {"X-Key": "fixture"}),
    ],
)
def test_kinds(monkeypatch, kind, values, expected):
    monkeypatch.setenv("FIXTURE", "u")
    headers = {}
    credentials(kind, values).apply(headers, {}, {})
    assert headers == expected


@pytest.mark.parametrize("i,location", list(enumerate(["header", "query", "cookie"])))
def test_key(i, location):
    destinations = [{}, {}, {}]
    credentials("api_key", {"value": "session:x"}, name="key", location=location).apply(
        *destinations
    )
    assert destinations[i] == {"key": "fixture"}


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
