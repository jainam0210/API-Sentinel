from pathlib import Path
from typing import Any

from openapi_spec_validator import validate

from .safe_refs import bundle


def load(path: Path) -> dict[str, Any]:
    doc = bundle(path)
    if not (str(doc.get("openapi")).startswith(("3.0.", "3.1.")) or doc.get("swagger") == "2.0"):
        raise ValueError("Expected Swagger 2.0 or OpenAPI 3.0/3.1")
    validate(doc)
    return doc
