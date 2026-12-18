import json
import subprocess
from pathlib import Path

import pytest


@pytest.mark.e2e
def test_installed_commands(tmp_path):
    spec = tmp_path / "api.json"
    spec.write_text(
        json.dumps(
            {
                "openapi": "3.1.0",
                "info": {"title": "Demo", "version": "1"},
                "paths": {"/health": {"get": {"responses": {"200": {"description": "OK"}}}}},
            }
        )
    )
    cli = Path(".venv/bin/api-sentinel").resolve()
    subprocess.run([cli, "validate", spec], cwd=tmp_path, check=True)
    result = subprocess.check_output([cli, "inspect", spec, "--json"], cwd=tmp_path)
    assert json.loads(result)[0]["path"] == "/health"


@pytest.mark.e2e
def test_mock_server_imports_outside_checkout(tmp_path):
    subprocess.run(
        [Path(".venv/bin/python").absolute(), "-c", "import api_sentinel.server.app"],
        cwd=tmp_path,
        check=True,
    )
