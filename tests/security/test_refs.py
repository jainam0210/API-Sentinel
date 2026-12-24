import pytest

from api_sentinel.spec.validate import load


def test_confined(tmp_path):
    root = tmp_path / "spec"
    root.mkdir()
    spec = root / "spec.yaml"
    (root / "ok.yaml").write_text("type: string")
    (tmp_path / "outside").write_text("type: integer")
    (root / "link").symlink_to(tmp_path / "outside")
    for ref in [
        "ok.yaml",
        "../outside",
        "link",
        "https://example.invalid/remote",
        "file:///outside",
    ]:
        spec.write_text(
            "openapi: 3.0.0\ninfo: {title: Test, version: v1}\npaths: {}\ncomponents:\n  schemas:\n    A:\n      $ref: "
            + ref
        )
        if ref == "ok.yaml":
            assert load(spec)["x-sentinel-files"]["1"]["type"] == "string"
        else:
            with pytest.raises(ValueError):
                load(spec)


def test_chain_depth_limit(tmp_path):
    import json

    from api_sentinel.spec.safe_refs import bundle

    path = tmp_path / "deep.json"
    path.write_text(json.dumps({str(i): {"$ref": f"#/{i + 1}"} for i in range(51)} | {"51": {}}))
    with pytest.raises(ValueError, match="depth"):
        bundle(path)


def test_recursive_schema(tmp_path):
    path = tmp_path / "recursive.yaml"
    path.write_text("""openapi: 3.0.3
info: {title: Recursive, version: v1}
paths: {}
components:
  schemas:
    Item:
      type: object
      properties:
        next: {$ref: '#/components/schemas/Item'}
""")
    assert load(path)["openapi"] == "3.0.3"


@pytest.mark.parametrize("split", [False, True])
def test_depth_counts_a_chain_that_was_already_measured(tmp_path, split):
    """R-30: each half is under the limit. Reaching the first through the second is not."""
    import json

    from api_sentinel.spec.safe_refs import bundle

    def chain(name, length, end):
        links = {f"{name}{i}": {"$ref": f"#/{name}{i + 1}"} for i in range(length)}
        return {**links, f"{name}{length}": end}

    first = chain("a", 30, {"type": "string"})
    root = tmp_path / "root.json"
    if split:
        (tmp_path / "first.json").write_text(json.dumps(first))
        start = {"$ref": "first.json#/a0"}
        document = {"measured": start, **chain("b", 30, start)}
    else:
        document = {**first, **chain("b", 30, {"$ref": "#/a0"})}
    root.write_text(json.dumps(document))
    with pytest.raises(ValueError, match="Reference depth exceeded"):
        bundle(root)
    shorter = {**document, **chain("b", 10, document["b30"])}
    del shorter["b30"]
    for i in range(11, 30):
        del shorter[f"b{i}"]
    root.write_text(json.dumps(shorter))
    assert bundle(root)
