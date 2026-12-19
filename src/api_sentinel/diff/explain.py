"""Describe compatibility in the direction data flows through the API."""

from typing import Literal

type Direction = Literal["request", "response", "both"]
type Severity = Literal["breaking", "potentially_breaking", "non_breaking"]


def direction(change_id: str) -> Direction:
    tokens = change_id.split("-")
    if "response" in tokens:
        return "response"
    if "request" in tokens or "security" in tokens or "auth" in tokens:
        return "request"
    return "both"


def explain(change_id: str, message: str, flow: Direction, severity: Severity) -> str:
    source = {
        "request": "Request (client → server)",
        "response": "Response (server → client)",
        "both": "API surface (client ↔ server)",
    }[flow]
    consequences = {
        "request": "Existing clients may send requests the new server rejects.",
        "response": "Existing clients may receive responses they cannot process.",
        "both": "Existing clients may rely on the prior operation or contract.",
    }
    if severity == "non_breaking":
        consequence = {
            "response-property-became-required": (
                "Existing clients already accept this property when it is present."
            ),
            "response-optional-property-added": (
                "Existing clients can continue using the previously documented response fields."
            ),
            "response-optional-property-removed": (
                "Existing clients already handle responses where this field is absent."
            ),
        }.get(
            change_id,
            {
                "request": "Existing clients can continue sending requests allowed by the previous contract.",
                "response": "Existing clients can still process responses under the previous contract.",
                "both": "Existing clients can continue using the previously documented operations.",
            }[flow],
        )
    else:
        consequence = consequences[flow]
    return f"{source}: {message.strip().rstrip('.')}. {consequence}"
