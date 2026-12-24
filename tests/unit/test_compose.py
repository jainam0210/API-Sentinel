"""Step 3M decision 5: credentials reach the container by name, never as values."""

import re
from datetime import timedelta
from pathlib import Path

import yaml

from api_sentinel.store.owner import STALE_AFTER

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


def test_readme_shows_how_docker_can_use_the_database_on_the_host():
    """I-26: the documented override must reach the file the host commands use."""
    section = (ROOT / "README.md").read_text().split("### Where Docker and `make dev` keep runs")[1]
    service = yaml.safe_load(re.search(r"```yaml\n(.*?)```", section, re.DOTALL)[1])
    (volume,) = service["volumes"]
    host, inside = volume.rsplit(":", 1)
    default = re.search(r'"(~[^"]+)"', (ROOT / "src/api_sentinel/store/database.py").read_text())[1]
    assert host.replace("${HOME}", "~") == str(Path(default).parent)
    assert service["environment"] == [f"API_SENTINEL_DB={inside}/{Path(default).name}"]
    assert re.fullmatch(r"\d+:\d+", service["user"])
    base = yaml.safe_load((ROOT / "docker-compose.yml").read_text())
    assert base["services"]["api-sentinel"]["volumes"][0].startswith("sentinel:")
    # Both may use it at once since R-24. The stated wait is the one the code applies.
    assert "ends\nonly the runs whose process is gone" in section
    assert STALE_AFTER == timedelta(minutes=5) and "five minutes" in section
