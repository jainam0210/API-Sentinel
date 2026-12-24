import pytest
from pydantic import ValidationError

from api_sentinel.contracts.config import AuthConfig, Limits, RunConfig
from tests.fixtures.mock_data import config


@pytest.mark.parametrize("value", ["env:TOKEN", "session:id-1"])
def test_references(value):
    AuthConfig(kind="bearer", values={"token": value})
    with pytest.raises(ValidationError):
        AuthConfig(kind="bearer", values={"token": "plaintext"})


@pytest.mark.parametrize(
    "key,value",
    [
        ("rate_limit_rps", 201),
        ("concurrency", 33),
        ("max_examples_per_op", 10001),
        ("max_run_seconds", 7201),
    ],
)
def test_ceiling(key, value):
    with pytest.raises(ValidationError):
        Limits(**{key: value})


def test_production():
    doc = config.model_dump(exclude={"seed"})
    doc["target"]["env_kind"] = "production"
    # The local fixture starts with the writable local defaults.
    doc["target"]["allowed_methods"] = ["GET", "HEAD", "OPTIONS"]
    doc["limits"]["rate_limit_rps"] = 2
    assert isinstance(RunConfig.model_validate(doc).seed, int)
    doc["strategies"]["stateful"]["enabled"] = True
    with pytest.raises(ValidationError):
        RunConfig.model_validate(doc)
