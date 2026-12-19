import socket

import pytest

from api_sentinel.contracts.config import RunConfig
from api_sentinel.security.fetch import exchange
from api_sentinel.security.targets import Pins, authorize, origin, selected


@pytest.mark.parametrize(
    "host",
    [
        "169.254.169.254",
        "[fd00:ec2::254]",
        "[::ffff:169.254.1.1]",
        "metadata.google.internal.",
        "0.0.0.0",
    ],
)
def test_block(host):
    with pytest.raises(ValueError):
        Pins(True).pin("http://" + host)


def test_pin(monkeypatch):
    for host in ["127.0.0.1", "[::1]", "10.1.2.3"]:
        with pytest.raises(ValueError):
            Pins().pin("http://" + host)
    answers = iter(["127.0.0.1", "127.0.0.2"])
    monkeypatch.setattr(socket, "getaddrinfo", lambda *a, **kw: [(0, 0, 0, 0, (next(answers), 80))])
    pins = Pins(True)
    url = "http://fixture.test"
    pin = pins.pin(url)
    assert pins.pin(url) == pin
    with pytest.raises(ValueError, match="changed"):
        pins.pin(url, verify=True)
    for other in ["https://fixture.test", url + ":81", "http://other.test"]:
        with pytest.raises(ValueError):
            exchange(pin, other, "GET", {}, b"", 1, 100)
    for header in [{"Host": "other"}, {"Transfer-Encoding": "chunked"}, {"A": "a\rb"}]:
        with pytest.raises(ValueError):
            exchange(pin, url, "GET", header, b"", 1, 100)
    with pytest.raises(ValueError):
        origin("http://user@fixture.test")


def test_controls():
    config = RunConfig.model_validate(
        {
            "project_id": "p",
            "spec_version_id": "s",
            "target": {
                "name": "t",
                "base_url": "http://10.0.0.1",
                "authorized_at": "2025-01-01T00:00:00Z",
                "authorized_by": " ",
                "env_kind": "production",
                "allow_private_network": True,
            },
        }
    )
    with pytest.raises(ValueError):
        authorize(config, Pins(True))
    config.target.authorized_by = "QA"
    config.selection.exclude = ["GET /admin*"]
    assert selected(config, "list", "GET", "/items", [])
    assert not selected(config, "list", "GET", "/admin", [])
    assert not selected(config, "list", "POST", "/items", [])
    config.limits.rate_limit_rps = 3
    with pytest.raises(ValueError):
        authorize(config, Pins(True))
    config.allow_unsafe_production = True
    assert authorize(config, Pins(True))


def test_dns_timeout(monkeypatch):
    from time import sleep

    def slow(*args, **kwargs):
        sleep(0.1)
        return [(0, 0, 0, 0, ("127.0.0.1", 80))]

    monkeypatch.setattr(socket, "getaddrinfo", slow)
    pins = Pins(True)
    with pytest.raises(TimeoutError):
        pins.pin("http://fixture.test", timeout=0.01)
    assert not pins.cache
