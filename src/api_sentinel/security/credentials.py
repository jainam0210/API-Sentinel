"""The length rule for configured credentials (D-log-54).

A very short value also occurs inside times, identifiers and ordinary text, where
masking cannot tell it apart. Messages here never contain a value.
"""

import os
from collections.abc import Mapping

MINIMUM_CREDENTIAL = 8


class WeakCredential(ValueError):
    """A configured credential is shorter than the minimum."""


def require_length(subject: str, value: str) -> None:
    if len(value) < MINIMUM_CREDENTIAL:
        raise WeakCredential(f"{subject} is shorter than {MINIMUM_CREDENTIAL} characters")


def named(key: str, reference: str) -> str:
    """Name a credential by its configuration key, and by its variable when it has one."""
    source, name = reference.split(":", 1)
    return f"Credential '{key}'" + (f" from env:{name}" if source == "env" else "")


def check_credentials(references: Mapping[str, str], session: Mapping[str, str]) -> None:
    """Reject short values. A missing value is reported where it is first needed."""
    for key, reference in references.items():
        source, name = reference.split(":", 1)
        if value := (os.environ if source == "env" else session).get(name):
            require_length(named(key, reference), value)
