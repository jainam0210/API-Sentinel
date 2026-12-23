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


def operation_doc(version="3.0.3"):
    doc = {
        "swagger" if version == "2.0" else "openapi": version,
        "info": {"title": "Test", "version": "1"},
        "paths": {"/x": {"post": {"responses": {"200": {"description": "ok"}}}}},
    }
    return doc


def put(doc, path, value):
    *parents, last = path
    for part in parents:
        doc = doc.setdefault(part, {})
    doc[last] = value


ODD = {"type": "string", "format": "odd"}
OP = ("paths", "/x", "post")
BODY = (*OP, "requestBody", "content", "application/json", "schema")
REPLY = (*OP, "responses", "200")


@pytest.mark.parametrize(
    "version,changes,expected",
    [
        ("3.0.3", {(*OP, "requestBody"): {"content": {"text/xml": {}}}}, ["XML"]),
        ("3.0.3", {(*OP, "requestBody"): {"content": {"application/soap+xml": {}}}}, ["XML"]),
        ("3.1.0", {(*REPLY, "content"): {"application/xml": {}}}, ["XML"]),
        (
            "3.0.3",
            {
                (*OP, "responses", "default"): {
                    "description": "d",
                    "content": {"application/xml": {}},
                }
            },
            ["XML"],
        ),
        ("2.0", {("consumes",): ["application/soap+xml"]}, ["XML"]),
        ("2.0", {(*OP, "produces"): ["text/xml"]}, ["XML"]),
        ("3.0.3", {(*OP, "callbacks"): {}}, ["callbacks"]),
        (
            "3.0.3",
            {(*OP, "parameters"): [{"in": "query", "name": "q", "schema": ODD}]},
            ["format: odd"],
        ),
        (
            "3.0.3",
            {("paths", "/x", "parameters"): [{"in": "header", "name": "h", "schema": ODD}]},
            ["format: odd"],
        ),
        ("3.1.0", {BODY: {"type": "array", "items": ODD}}, ["format: odd"]),
        (
            "3.0.3",
            {BODY: {"type": "object", "properties": {"example": ODD, "default": ODD}}},
            ["format: odd"],
        ),
        (
            "3.0.3",
            {(*REPLY, "content"): {"application/json": {"schema": {"anyOf": [ODD]}}}},
            ["format: odd"],
        ),
        ("3.0.3", {(*REPLY, "headers"): {"X-Id": {"schema": ODD}}}, ["format: odd"]),
        ("2.0", {(*REPLY, "schema"): ODD}, ["format: odd"]),
        # Sample data and extensions are not schema keywords.
        ("3.0.3", {BODY: {"type": "object", "example": {"format": "hardcover"}}}, []),
        ("3.0.3", {BODY: {"type": "object", "default": {"format": "pdf"}}}, []),
        ("3.0.3", {BODY: {"enum": [{"format": "pdf", "callbacks": 1}, "text/xml"]}}, []),
        ("3.1.0", {BODY: {"const": {"format": "pdf"}, "examples": [{"format": "a"}]}}, []),
        ("3.0.3", {(*OP, "x-note"): {"format": "weekly", "application/xml": 1}}, []),
        ("3.0.3", {BODY: {"type": "object", "properties": {"callbacks": {"type": "string"}}}}, []),
    ],
)
def test_unsupported_construct_matrix(version, changes, expected):
    doc = operation_doc(version)
    for path, value in changes.items():
        put(doc, path, value)
    registry = index(load(json.dumps(doc)))
    assert registry.operations["POST /x"].unsupported == expected
    assert registry.unsupported == [f"POST /x: {item}" for item in expected]


SITE = "/paths/~1x/post/requestBody/content/application~1json/schema"


@pytest.mark.parametrize(
    "schema,message",
    [
        ({"$ref": "#/components/missing"}, f"{SITE}/$ref Unresolved JSON pointer"),
        ({"$ref": "https://example.invalid/s"}, f"{SITE}/$ref Remote reference blocked"),
        ({"$ref": "../outside.json"}, f"{SITE}/$ref Unconfined reference blocked"),
        ({"$ref": "#anchor"}, f"{SITE}/$ref Only JSON pointer fragments are supported"),
        ({"$ref": 7}, f"{SITE}/$ref Expected a string reference"),
        ({"$dynamicRef": "#x"}, f"{SITE} Dynamic references are unsupported"),
        ({"allOf": [{"$id": "urn:x"}]}, f"{SITE}/allOf/0 Dynamic references are unsupported"),
    ],
)
def test_reference_errors_are_located(schema, message):
    doc = operation_doc()
    put(doc, BODY, schema)
    with pytest.raises(ValueError) as caught:
        load(json.dumps(doc))
    assert str(caught.value) == message


def test_depth_alias_and_size_errors_are_located():
    nested = {"type": "string"}
    for _ in range(60):
        nested = {"items": nested}
    doc = operation_doc()
    put(doc, BODY, nested)
    with pytest.raises(ValueError, match=rf"^{SITE}(/items)+ Maximum depth exceeded$"):
        load(json.dumps(doc))
    chain = operation_doc()
    chain["components"] = {
        "schemas": {f"S{i}": {"$ref": f"#/components/schemas/S{i + 1}"} for i in range(60)}
    }
    chain["components"]["schemas"]["S60"] = {"type": "string"}
    with pytest.raises(
        ValueError, match=r"^/components/schemas/S\d+/\$ref Reference depth exceeded$"
    ):
        load(json.dumps(chain))
    with pytest.raises(ValueError, match="^/ YAML aliases are unsupported at line 2$"):
        load("a: &x {b: 1}\nc: *x\n")
    with pytest.raises(ValueError, match="^/ Spec bundle exceeds 5 MiB$"):
        load("x" * 5242881)


def test_errors_in_referenced_files_name_both_places(tmp_path):
    doc = operation_doc()
    put(doc, BODY, {"$ref": "part.json#/A"})
    (tmp_path / "root.json").write_text(json.dumps(doc))
    part = {"A": {"type": "object", "properties": {"b": {"$ref": "absent.json#/B"}}}}
    (tmp_path / "part.json").write_text(json.dumps(part))
    with pytest.raises(ValueError) as caught:
        load(tmp_path / "root.json")
    message = str(caught.value)
    assert message.startswith(f"{SITE}/$ref /x-sentinel-files/1/A/properties/b/$ref ")
