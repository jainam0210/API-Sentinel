import json

import pytest
import yaml

from api_sentinel.spec.registry import index
from api_sentinel.spec.validate import load


@pytest.mark.parametrize("version", ["2.0", "3.0.3", "3.1.0"])
def test_sources(version):
    doc = {
        "swagger" if version == "2.0" else "openapi": version,
        "info": {"title": "Test", "version": "v1"},
        "paths": {},
    }
    assert index(load(json.dumps(doc).encode())).sha256 == index(load(yaml.safe_dump(doc))).sha256
    doc["info"].pop("title")
    with pytest.raises(ValueError, match="/info.*title"):
        load(json.dumps(doc))


def test_index():
    doc = load("""openapi: 3.1.0
info: {title: Books, version: v1}
components:
  securitySchemes: {key: {type: apiKey, in: header, name: X-Key}}
  schemas:
    Node:
      type: object
      properties: {child: {$ref: '#/components/schemas/Node'}, code: {type: string, format: odd}}
security: [{key: []}]
webhooks: {event: {}}
paths:
  /books:
    parameters: [{in: query, name: n, schema: {type: integer, minimum: 1}}]
    post:
      operationId: create
      callbacks: {}
      requestBody:
        content:
          application/xml: {schema: {allOf: [{$ref: '#/components/schemas/Node'}]}, example: foo}
      responses:
        '201': {description: ok, links: {again: {operationId: create}}}
""")
    registry = index(doc)
    op = registry.operations["create"]
    assert set(op.unsupported) == {"XML", "callbacks", "format: odd"}
    assert "webhooks" in registry.unsupported
    assert op.parameters[0]["schema"]["minimum"] == 1 and op.links["201"]["again"]
    assert op.request["content"]["application/xml"]["example"] == "foo"
    assert op.security and "key" in registry.security_schemes


@pytest.mark.parametrize(
    "raw,why",
    [
        ("[", "Malformed"),
        ("x" * 5242881, "5 MiB"),
        ("$ref: https://example.invalid/x", "blocked"),
        ("$ref: relative", "blocked"),
        (json.dumps({str(i): {"$ref": f"#/{i}"} for i in range(501)}), "Too many"),
    ],
)
def test_reject(raw, why):
    with pytest.raises(ValueError, match=why):
        load(raw)


def test_error_no_input():
    with pytest.raises(ValueError) as caught:
        load("openapi: 3.0.3\ninfo: {version: canary}\npaths: {}")
    assert "canary" not in str(caught.value)


@pytest.mark.parametrize(
    "ref", ["#/missing", "#/items/9", "https://example.invalid/value", "../outside"]
)
def test_ref_location(ref):
    with pytest.raises(ValueError, match=r"^/paths/~1x~0/items/0/\$ref "):
        load(json.dumps({"paths": {"/x~": {"items": [{"$ref": ref}]}}}))


@pytest.mark.parametrize("version", ["2.0", "3.0.3", "3.1.0"])
@pytest.mark.parametrize("dump", [json.dumps, yaml.safe_dump])
def test_operation_sources(version, dump):
    schema = {"allOf": [{"type": "string", "minLength": 2, "format": "odd"}]}
    response = {"description": "ok"}
    op = {"operationId": "create", "responses": {"200": response}}
    swagger = version == "2.0"
    doc = {
        "swagger" if swagger else "openapi": version,
        "info": {"title": "Test", "version": "1"},
        "paths": {"/x": {"post": op}},
    }
    if swagger:
        op["parameters"] = [{"in": "body", "name": "data", "schema": schema}]
        op["consumes"] = ["application/xml"]
        response["examples"] = {"application/json": "sample"}
    else:
        op["requestBody"] = {
            "content": {"application/xml": {"schema": schema, "example": "sample"}}
        }
        response["links"] = {"repeat": {"operationId": "create"}}
    indexed = index(load(dump(doc))).operations["create"]
    if swagger:
        body = indexed.request["parameters"][0]["schema"]
        assert indexed.responses["200"]["examples"]["application/json"] == "sample"
        assert indexed.links == {}
    else:
        media = indexed.request["content"]["application/xml"]
        body = media["schema"]
        assert media["example"] == "sample"
        assert indexed.links["200"]["repeat"]["operationId"] == "create"
    assert body["allOf"][0]["minLength"] == 2
    assert set(indexed.unsupported) == {"XML", "format: odd"}


def test_array_pointer():
    doc = load("""openapi: 3.1.0
info: {title: Test, version: v1}
components:
  schemas:
    Base: {allOf: [{type: string, format: odd}]}
paths:
  /x:
    get:
      responses:
        '200':
          description: ok
          content:
            application/json:
              schema: {$ref: '#/components/schemas/Base/allOf/0'}
""")
    assert index(doc).operations["GET /x"].unsupported == ["format: odd"]
