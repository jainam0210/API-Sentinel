"""Escaped spellings of a configured credential."""

import html
import json
from urllib.parse import quote, quote_plus

import pytest

from api_sentinel.security.redact import clean_text, credential_scope, redact

KEY = "k3y&<Zq/9 +'\"é\\v"


@pytest.mark.parametrize(
    "echoed",
    [
        KEY,
        quote(KEY, safe=""),
        quote(KEY, safe="").replace("%2F", "%2f").replace("%C3", "%c3"),
        quote(KEY),
        quote_plus(KEY),
        html.escape(KEY),
        html.escape(KEY, quote=False),
        html.escape(KEY).replace("&#x27;", "&#39;").replace("/", "&#x2F;"),
        "".join(f"&#{ord(c)};" if not c.isalnum() else c for c in KEY),
        json.dumps(KEY),
        json.dumps(KEY, ensure_ascii=False),
        json.dumps(KEY).replace("/", "\\/"),
        json.dumps(KEY).replace("&", "\\u0026").replace("<", "\\u003C").replace("+", "\\u002b"),
    ],
)
def test_an_escaped_echo_of_a_credential_is_masked(echoed):
    text = f"<p>key: {echoed} end</p>"
    with credential_scope(values=[KEY]):
        masked = clean_text(text)
        assert "k3y" not in masked and "Zq" not in masked
        assert masked.startswith("<p>key: ") and masked.endswith(" end</p>")
        assert "k3y" not in str(redact({"body": {"echo": [text]}}))


def test_similar_text_is_not_masked():
    with credential_scope(values=["abc.def+gh"]):
        for text in ("abcxdef+gh", "abc.defgh", "abc.def%2Cgh"):
            assert clean_text(text) == text
