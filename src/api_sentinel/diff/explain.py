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


def explain(message: str, flow: Direction, severity: Severity) -> str:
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
        consequence = "oasdiff rates this change as compatible."
    else:
        consequence = consequences[flow]
    return f"{source}: {message.strip().rstrip('.')}. {consequence}"
