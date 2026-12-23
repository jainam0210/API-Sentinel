from pathlib import Path
from typing import Any

import pytest
import yaml
from jsonschema import Draft202012Validator
from openapi_spec_validator import validate

ROOT = Path(__file__).resolve().parents[2]
PAIRS = sorted(path for path in (ROOT / "demo/spec_pairs").iterdir() if path.is_dir())


def load(path: Path) -> dict[str, Any]:
    with path.open() as stream:
        return yaml.safe_load(stream)


@pytest.mark.parametrize("pair", PAIRS, ids=lambda path: path.name)
def test_pair_documents_and_label(pair: Path) -> None:
    assert {path.name for path in pair.iterdir()} == {"old.yaml", "new.yaml", "label.yaml"}
    for name in ("old.yaml", "new.yaml"):
        assert not any(
            isinstance(token, (yaml.tokens.AnchorToken, yaml.tokens.AliasToken))
            for token in yaml.scan((pair / name).read_text(encoding="utf-8"))
        ), f"{pair.name}/{name} must be accepted by Sentinel's YAML importer"
    old, new, label = (load(pair / name) for name in ("old.yaml", "new.yaml", "label.yaml"))
    for spec in (old, new):
        assert spec["openapi"] == "3.1.0"
        validate(spec)
    assert old["paths"] != new["paths"]
    assert old["info"]["version"] != new["info"]["version"]
    assert set(label) == {"breaking", "direction", "rationale", "direction_sensitive", "ambiguous"}
    assert type(label["breaking"]) is bool
    assert type(label["direction_sensitive"]) is bool
    assert type(label["ambiguous"]) is bool
    assert label["direction"] in {"request", "response", "both", "neither"}
    assert isinstance(label["rationale"], str) and label["rationale"].strip()


def test_corpus_includes_both_labels_and_ambiguous_cases() -> None:
    assert len(PAIRS) >= 30
    labels = [load(path / "label.yaml") for path in PAIRS]
    assert {label["breaking"] for label in labels} == {True, False}
    assert {label["direction"] for label in labels} == {"request", "response", "both", "neither"}
    assert {label["breaking"] for label in labels if label["ambiguous"]} == {True, False}
    assert {
        (label["direction"], label["breaking"]) for label in labels if label["direction_sensitive"]
    } == {("request", True), ("request", False), ("response", True), ("response", False)}


def contract_schema(spec: dict[str, Any], direction: str) -> dict[str, Any]:
    operations = spec["paths"]["/items"]
    if direction == "response":
        return operations["get"]["responses"]["200"]["content"]["application/json"]["schema"]
    if "post" in operations:
        return operations["post"]["requestBody"]["content"]["application/json"]["schema"]
    return operations["get"]["parameters"][0]["schema"]


WITNESSES = [
    ("05-request-enum-narrowed", "full", True, False),
    ("06-request-enum-widened", "full", False, True),
    ("07-response-enum-widened", "full", False, True),
    ("08-response-enum-narrowed", "full", True, False),
    ("09-request-maximum-lowered", 15, True, False),
    ("10-request-maximum-raised", 15, False, True),
    ("11-response-maximum-raised", 15, False, True),
    ("12-response-maximum-lowered", 15, True, False),
    ("13-request-property-required", {"sku": "A1"}, True, False),
    ("14-request-property-optional", {"sku": "A1"}, False, True),
    ("15-response-property-optional", {"sku": "A1"}, False, True),
    ("16-response-property-required", {"sku": "A1"}, True, False),
    ("24-response-object-closed", {"sku": "A1", "marker": 1}, True, False),
    ("35-request-null-allowed", None, False, True),
    ("36-response-null-allowed", None, False, True),
]


@pytest.mark.parametrize(
    "name,example,old_valid,new_valid", WITNESSES, ids=[row[0] for row in WITNESSES]
)
def test_direction_sensitive_schema_witness(
    name: str, example: Any, old_valid: bool, new_valid: bool
) -> None:
    path = ROOT / "demo/spec_pairs" / name
    label = load(path / "label.yaml")
    direction = label["direction"]
    assert label["direction_sensitive"]
    assert (
        Draft202012Validator(contract_schema(load(path / "old.yaml"), direction)).is_valid(example)
        == old_valid
    )
    assert (
        Draft202012Validator(contract_schema(load(path / "new.yaml"), direction)).is_valid(example)
        == new_valid
    )
    assert label["breaking"] == (old_valid if direction == "request" else new_valid)
