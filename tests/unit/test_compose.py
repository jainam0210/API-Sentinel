"""Step 3M decision 5: credentials reach the container by name, never as values."""

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).parents[2]


def test_override_example_passes_referenced_credentials_by_name():
    text = (ROOT / "docker-compose.override.example.yml").read_text()
    service = yaml.safe_load(text)["services"]["api-sentinel"]
    assert set(service) == {"environment"}
    names = service["environment"]
    assert all(re.fullmatch(r"[A-Z][A-Z0-9_]*", name) for name in names), "no inline values"
    referenced = {
        match
        for path in (ROOT / "examples").glob("*.toml")
        for match in re.findall(r'"env:([A-Za-z0-9_]+)"', path.read_text())
    }
    assert referenced and referenced | {"API_SENTINEL_TOKEN"} <= set(names)
    base = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    assert "api-sentinel" in base["services"]
    assert "docker-compose.override.yml" in (ROOT / ".gitignore").read_text().splitlines()
