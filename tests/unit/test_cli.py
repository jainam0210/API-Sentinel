import json

import pytest
from typer.testing import CliRunner

from api_sentinel.cli.main import app

runner = CliRunner()


@pytest.mark.parametrize("version", ["swagger: '2.0'", "openapi: 3.0.3", "openapi: 3.1.0"])
def test_commands(tmp_path, version):
    path = tmp_path / "test.yaml"
    path.write_text(
        version
        + "\ninfo: {title: Test, version: v1}\npaths:\n  /items:\n    get:\n      operationId: listItems\n      responses: {'200': {description: OK}}"
    )
    assert runner.invoke(app, ["validate", str(path)]).exit_code == 0
    assert "GET /items" in runner.invoke(app, ["inspect", str(path)]).stdout
    result = runner.invoke(app, ["inspect", str(path), "--json"])
    assert json.loads(result.stdout)[0]["operation_id"] == "listItems"
    path.write_text(version)
    assert runner.invoke(app, ["validate", str(path)]).exit_code == 2


@pytest.mark.parametrize(
    "args",
    [
        "test a --base-url http://localhost --i-am-authorized --save",
        "diff a b",
        "replay a",
        "compare a b",
        "report r --format html",
        "serve",
        "perf a --base-url http://localhost --duration 30 --rps 50 --concurrency 4",
        "gc",
    ],
)
def test_stubs(args):
    assert isinstance(runner.invoke(app, args.split()).exception, NotImplementedError)
