import json
from pathlib import Path
from typing import Any

import yaml
from openapi_spec_validator import validate
from openapi_spec_validator.validation.exceptions import OpenAPIValidationError

from api_sentinel.security.targets import Pins

from .safe_refs import bundle


def checked(doc: dict[str, Any]) -> dict[str, Any]:
    if not (str(doc.get("openapi")).startswith(("3.0.", "3.1.")) or doc.get("swagger") == "2.0"):
        raise ValueError("/ Expected Swagger 2.0 or OpenAPI 3.0/3.1")
    try:
        normalized: dict[str, Any] = json.loads(json.dumps(doc, allow_nan=False))
        validate(normalized)
        return normalized
    except OpenAPIValidationError as exc:
        pointer = "/" + "/".join(
            str(i).replace("~", "~0").replace("/", "~1") for i in exc.absolute_path
        )
        keyword = exc.absolute_schema_path[-1] if exc.absolute_schema_path else "OpenAPI"
        reason = f"Failed {keyword} validation"
        if keyword == "required":
            reason = exc.message.splitlines()[0]
        raise ValueError(f"{pointer} {reason}") from None
    except (TypeError, RecursionError) as exc:
        raise ValueError("/ Invalid JSON-compatible document") from exc


def load(
    path: Path | str | bytes,
    *,
    stored: bool = False,
    url: bool = False,
    hosts: tuple[str, ...] = (),
    pins: Pins | None = None,
) -> dict[str, Any]:
    """Path for confined CLI files, bytes/text for uploads and paste, url=True for URLs."""
    try:
        if isinstance(path, Path) or (isinstance(path, str) and url):
            return checked(bundle(path, hosts=hosts, pins=pins))
        return checked(
            bundle(
                None,
                stored=stored,
                data=path.encode() if isinstance(path, str) else path,
                hosts=hosts,
                pins=pins,
            )
        )
    except yaml.MarkedYAMLError as exc:
        mark = exc.problem_mark
        raise ValueError(
            f"/ Malformed YAML or JSON at line {mark.line + 1 if mark else 1}"
        ) from None
    except (yaml.YAMLError, RecursionError):
        raise ValueError("/ Malformed or excessively nested YAML") from None
    except ValueError as exc:
        # Every input error starts with a pointer. Errors about the whole document use "/".
        if type(exc) is not ValueError or str(exc).startswith("/"):
            raise
        raise ValueError(f"/ {exc}") from None
