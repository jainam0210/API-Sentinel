import base64
import json
import os
from collections.abc import Mapping
from time import monotonic
from urllib.parse import quote, quote_plus, urlencode

from api_sentinel.contracts.config import AuthConfig
from api_sentinel.security.credentials import named, require_length
from api_sentinel.security.fetch import exchange
from api_sentinel.security.targets import Pins

from .budget import Budget


def basic(user: str, password: str) -> str:
    return "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()


class Credentials:
    def __init__(self, auth: AuthConfig, session: Mapping[str, str], pins: Pins, budget: Budget):
        self.auth = auth
        self.budget = budget
        self.pins = pins
        self.values = {}
        for key, ref in auth.references().items():
            source, name = ref.split(":", 1)
            value = (os.environ if source == "env" else session).get(name)
            if not value:
                raise ValueError("Missing credential")
            if auth.is_secret(key):
                require_length(named(key, ref), value)
            self.values[key] = value
        self.token = ""
        self.expires = 0.0
        self.secrets = {value for key, value in self.values.items() if auth.is_secret(key)}
        # An identifier is public on its own, but not inside the Authorization header.
        match auth.kind:
            case "basic":
                header = basic(self.values["username"], self.values["password"])
                self.secrets.add(header.split()[1])
            case "oauth2_cc":
                header = basic(
                    quote_plus(self.values["client_id"]), quote_plus(self.values["client_secret"])
                )
                self.secrets.add(header.split()[1])

    def masks(self) -> set[str]:
        return {
            encoded
            for value in self.secrets
            for encoded in (value, quote(value, safe=""), quote_plus(value))
        }

    def refresh(self) -> None:
        url = str(self.auth.token_url)
        authorization = basic(
            quote_plus(self.values["client_id"]), quote_plus(self.values["client_secret"])
        )
        self.secrets.add(authorization.split()[1])
        body = urlencode(
            {"grant_type": "client_credentials", "scope": " ".join(self.auth.scopes)}
        ).encode()
        limits = self.budget.limits
        reply = exchange(
            self.pins.pin(
                url, timeout=min(limits.request_timeout_s, self.budget.end - monotonic())
            ),
            url,
            "POST",
            {"Authorization": authorization, "Content-Type": "application/x-www-form-urlencoded"},
            body,
            self.budget.acquire(),
            min(limits.max_response_bytes, 65536),
            limits.max_request_bytes,
        )
        if not 200 <= reply.status < 300 or reply.truncated:
            raise OSError("Token acquisition failed")
        try:
            data = json.loads(reply.content)
            token = data["access_token"]
            if not isinstance(token, str) or not token:
                raise ValueError
            self.expires = monotonic() + float(data.get("expires_in", 300))
        except (KeyError, ValueError, TypeError):
            raise OSError("Invalid token response") from None
        self.token = token
        self.secrets.add(token)

    def apply(
        self,
        headers: dict[str, str],
        query: dict[str, str],
        cookies: dict[str, str],
        *,
        retry: bool = False,
    ) -> None:
        auth = self.auth
        match auth.kind:
            case "oauth2_cc":
                if retry or monotonic() >= self.expires:
                    self.refresh()
                headers["Authorization"] = "Bearer " + self.token
            case "headers":
                headers.update(self.values)
            case "api_key":
                assert auth.name and auth.location
                dest = {"header": headers, "query": query, "cookie": cookies}[auth.location]
                dest[auth.name] = self.single()
            case "basic":
                authorization = basic(self.values["username"], self.values["password"])
                self.secrets.add(authorization.split()[1])
                headers["Authorization"] = authorization
            case "bearer":
                headers["Authorization"] = "Bearer " + self.single()

    def single(self) -> str:
        if len(self.values) != 1:
            raise ValueError("Expected one credential")
        return next(iter(self.values.values()))
