"""R-27: the published compatibility matrix is what the code does."""

from pathlib import Path

import pytest

from tests.unit.spec.compatibility import (
    ABSENT,
    CONSTRUCTS,
    DIFFS,
    OAS30,
    OAS31,
    OLD,
    VERSIONS,
    YES,
    measure,
    measure_diff,
    render,
)

XML = "Imports, flagged `XML`, `media type application/xml`"
# Everything else imports without a flag and generates a request.
LIMITED = {
    "XML request body": XML,
    "XML response": XML,
    "Unknown string format": "Imports, flagged `format: iban`",
    "Callbacks": "Imports, flagged `callbacks`",
    "Webhooks": "Imports, flagged `webhooks`",
    "`$ref` to a URL, by default": "Refused: Remote reference blocked",
    "`$dynamicRef`": "Refused: Dynamic references are unsupported",
}


@pytest.mark.parametrize("version", VERSIONS)
@pytest.mark.parametrize("name", CONSTRUCTS)
def test_construct_support(name, version):
    expected = LIMITED.get(name, YES) if version in CONSTRUCTS[name] else ABSENT
    assert measure(name, version) == expected


def test_diff_support():
    measured = {
        (name, version): measure_diff(name, version) for name in DIFFS for version in VERSIONS
    }
    missed = measured.pop(("Narrowed request enum", OLD))
    assert missed == "Missed"
    assert set(measured.values()) == {"breaking"}
    assert {version for _, version in measured} == {OLD, OAS30, OAS31}


def test_the_published_matrix_is_current():
    published = Path("docs/COMPATIBILITY.md").read_text()
    assert published == render(), "Run `make gen-compat` and commit docs/COMPATIBILITY.md"
