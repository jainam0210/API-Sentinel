"""R-34: how a request body that JSON cannot represent is recorded, masked and sent again.

Assertions compare lengths and digests where they can, so a failure prints no captured body.
"""

import json
import subprocess

import pytest

from api_sentinel.contracts.results import CaseRecord, RequestRecord
from api_sentinel.engine import orchestrator
from api_sentinel.engine.capture import bounded, recorded_body, request_size, sent_bytes, shrunk
from api_sentinel.reports.reproduction import curl
from api_sentinel.security.redact import MASK, credential_scope
from api_sentinel.store.capture import bounded_payload, safe_case
from tests.fixtures.mock_data import case as sample
from tests.integration.cli import test_raw_bodies
from tests.integration.cli.test_raw_bodies import digest
from tests.integration.engine.test_replay_fidelity import BODY_DOC
from tests.integration.engine.test_stateful import Items
from tests.unit.reports.test_exports import example
from tests.unit.store import test_repository
from tests.unit.store.test_repository import configured, record

CANARY = "canary-value-314159"
receiver = test_raw_bodies.receiver
repo = test_repository.repository


RAW = {
    "undecodable": (b"\x80", "application/json", "base64"),
    "inside JSON": (b'{"a": "\xff"}', "application/json", "base64"),
    "quotes, percent, backslash": (b"'\"%d\\n$(x)`\xfe", "text/plain", "base64"),
    "NUL": (b"a\x00b", "text/plain", "base64"),
    "UTF-16 JSON": (b"1\x00", "application/json", "base64"),
    "not JSON": (b"{", "application/json", "text"),
    "not JSON, not ASCII": ("é{".encode(), "application/json", "text"),
    "plain text": (b"1.50", "text/plain", None),
    "JSON": (b'{"a": 1}', "application/json", None),
}


@pytest.mark.parametrize("name", RAW)
def test_every_kind_of_body_survives_storage_replay_and_curl(name, receiver):
    raw, media, encoding = RAW[name]
    url, seen = receiver
    record = captured(raw, media)
    assert record.request.body_encoding == encoding
    stored = CaseRecord.model_validate_json(safe_case(record).model_dump_json())
    sink = Items(url)
    orchestrator.replay_cases(sink.config, [stored], BODY_DOC)
    assert digest(seen.pop()) == digest(raw)

    item = example()
    item.case, item.base_url = stored, url
    subprocess.run(["sh", "-c", curl(item)], check=True, capture_output=True, timeout=30)
    sent = seen.pop()
    # Parsed JSON is exported without spaces, as before.
    assert digest(sent) == digest(raw) or json.loads(sent) == json.loads(raw)


def captured(raw, media):
    request = {
        "method": "POST",
        "path_template": "/x",
        "content_type": media,
        **recorded_body(raw, media),
    }
    return sample.model_copy(
        update={
            "operation_id": "send",
            "phase": "negative",
            "kind": "negative",
            "checks": [],
            "sequence_id": None,
            "step_index": None,
            "request": RequestRecord.model_validate(bounded(request)),
        }
    )


@pytest.mark.parametrize(
    ("raw", "media", "configured", "expected"),
    [
        (b"\xff%s\xfe", "text/plain", True, b"\xff[REDACTED]\xfe"),
        (b'{"bad %s', "application/json", True, b'{"bad [REDACTED]'),
        (
            b'{"password": "%s\xff", "x": "\xfe"}',
            "application/json",
            False,
            b'{"password": "[REDACTED]", "x": "\xfe"}',
        ),
        # A masked form is written percent-encoded, which means the same.
        (
            b"password=%s&x=\xff",
            "application/x-www-form-urlencoded",
            False,
            b"password=%5BREDACTED%5D&x=%FF",
        ),
        (b"--b\r\n\r\n%s\xff\r\n--b--", "multipart/form-data; boundary=b", False, None),
    ],
    ids=["value", "malformed JSON", "JSON field", "form field", "multipart"],
)
def test_credentials_are_masked_inside_raw_bodies(raw, media, configured, expected):
    with credential_scope(values=[CANARY] if configured else []):
        stored = safe_case(captured(raw.replace(b"%s", CANARY.encode()), media))
    assert sent_bytes(stored.request) == expected
    assert CANARY not in stored.model_dump_json()
    if expected is None:
        assert stored.request.body_truncated and stored.request.body == MASK


def test_a_large_raw_body_is_truncated_after_encoding():
    """Its base64 form counts towards the cap, and a cut body is never sent again."""
    raw = b"\xff" * 60_000
    assert safe_case(captured(raw, "application/octet-stream")).request.body_truncated
    cut = bounded_payload(
        {**recorded_body(raw, None), "content_type": None, "body_truncated": False}
    )
    assert cut["body_truncated"] and cut["body_encoding"] is None
    assert 0 < len(json.dumps(cut["body"], ensure_ascii=False).encode()) <= 65536


def test_raw_bodies_are_measured_in_bytes_sent():
    one, two = (captured(raw, "application/json").request for raw in (b"\xff", b"\xff\xfe"))
    assert request_size(one).body.json_bytes == 1
    assert shrunk(two, one) and not shrunk(one, two)


def test_a_row_stored_before_the_encoding_flag_still_loads(repo):
    """The request column holds JSON, so an older row only lacks the key. No migration."""
    _, _, config = configured(repo)
    run = repo.create_run(config)
    saved = repo.save_case(record(run.id, "old"))
    with repo.engine.begin() as db:
        [(stored,)] = db.exec_driver_sql("SELECT request_json FROM case_record")
        older = json.loads(stored)
        assert older.pop("body_encoding") is None
        db.exec_driver_sql("UPDATE case_record SET request_json = ?", (json.dumps(older),))
    assert repo.cases(run.id) == [saved]
