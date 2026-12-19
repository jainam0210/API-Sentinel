import pytest

from api_sentinel.engine.capture import bounded
from api_sentinel.engine.transport import check_arrays
from api_sentinel.security.fetch import exchange
from api_sentinel.security.redact import credential_scope
from api_sentinel.security.targets import Pins


def test_limits():
    url = "http://127.0.0.1"
    with pytest.raises(ValueError, match="too large"):
        exchange(Pins(True).pin(url), url, "POST", {}, b"x" * 1025, 1, 100, 1024)
    with pytest.raises(ValueError, match="array"):
        check_arrays({"items": [0] * 10001}, 100000)
    assert bounded({"body": "x" * 65537}) == {"body": None, "body_truncated": True}


def test_mask():
    with credential_scope(values=["canary"], headers=["X-Rare"]):
        data = bounded(
            {
                "body": {"password": "secret-value", "x": "canary"},
                "headers": {"X-Rare": "secret-value", "Cookie": "s", "set-cookie": "s"},
            }
        )
    assert "canary" not in str(data) and "secret-value" not in str(data)
    assert set(data["headers"].values()) == {"[REDACTED]"}


def test_reference_shaped_secret():
    with credential_scope(values=["session:canary"]):
        assert "canary" not in str(bounded({"body": "session:canary"}))


def test_no_untyped_reference_exemption():
    data = bounded(
        {
            "body": {"password": "session:abc", "token": "env:TOKEN"},
            "headers": {"Authorization": "env:ACCESS"},
        }
    )
    assert set(data["body"].values()) == {"[REDACTED]"}
    assert data["headers"]["Authorization"] == "[REDACTED]"


def test_null_metrics():
    from api_sentinel.contracts.results import RequestRecord
    from api_sentinel.engine.capture import captured_metrics, metrics

    assert captured_metrics(RequestRecord(method="POST", path_template="/x", body=None)) == metrics(
        None
    )
