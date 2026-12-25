"""I-35: the reserved credential names are the keys the tool's records use."""

import re
from pathlib import Path
from typing import get_args

from pydantic import BaseModel

from api_sentinel.contracts import results
from api_sentinel.contracts.record_keys import RECORD_KEYS
from api_sentinel.engine.phases.stateful import cleanup_stats
from api_sentinel.reports.reproduction import ReplayCase
from api_sentinel.security.redact import always_sensitive
from api_sentinel.store.repo import environment

ROOT = Path(__file__).resolve().parents[2]
# Every record that is masked under the configured header names.
MASKED = (
    results.Report,
    results.Failure,
    results.CaseRecord,
    results.RegressionReport,
    results.SpecDiffReport,
    results.RunWarning,
    results.DynamicKeys,
    results.Event,
    ReplayCase,
)
# Keys of event payloads, statistics and versions that no contract declares.
WRITTEN_KEYS = {
    *cleanup_stats(),
    *environment(),
    "api-sentinel",
    "schemathesis",
    "hypothesis",
    "openapi-spec-validator",
    "complete",
    "incomplete",
    "link_hits",
    "pruned",
    "tested_operations",
    "unevaluated_thresholds",
    "warning",
}


def field_names(model, seen):
    if model in seen:
        return set()
    seen.add(model)
    found = set()
    for name, field in model.model_fields.items():
        found |= {name, field.alias or name}
        pending = [field.annotation]
        while pending:
            annotation = pending.pop()
            pending.extend(get_args(annotation))
            if isinstance(annotation, type) and issubclass(annotation, BaseModel):
                found |= field_names(annotation, seen)
    return found


def test_the_reserved_names_are_the_record_keys():
    seen = set()
    declared = set().union(*(field_names(model, seen) for model in MASKED)) | WRITTEN_KEYS
    # A name that is masked whatever is configured changes nothing when a header has it.
    assert RECORD_KEYS == {name for name in declared if not always_sensitive(name)}


def test_the_dashboard_has_the_same_names():
    source = (ROOT / "web/src/recordKeys.ts").read_text(encoding="utf-8")
    (listed,) = re.findall(r"new Set\(`([^`]*)`", source)
    assert set(listed.split()) == RECORD_KEYS
