"""Step 8 R-01 to R-03: only owned resources are deleted, and read-only runs send no writes."""

from copy import deepcopy
from uuid import uuid4

import pytest

from api_sentinel.engine import orchestrator
from api_sentinel.spec.registry import index

from .scripted import serve
from .test_run import Memory
from .test_stateful import DOC, ITEM, NEW, Items, content


def writable(root, doc):
    sink = Items(root)
    sink.doc = doc
    sink.config.limits.max_examples_per_op = 15
    return sink


def without_text():
    """Only an enumerated name can be sent, so the run cannot mark its rows."""
    doc = deepcopy(DOC)
    body = doc["paths"]["/items"]["post"]["requestBody"]["content"]["application/json"]
    del body["schema"]["properties"]["note"]
    return doc


class Shop:
    """Rows 1 to 3 exist. Only the first `page` rows in listing order are shown."""

    def __init__(self, upsert="", page=100, echo=True):
        self.rows = {key: {"id": key, "name": "existing"} for key in (1, 2, 3)}
        self.order = [1, 2]  # Row 3 exists but is not listed yet.
        self.upsert, self.page, self.echo = upsert, page, echo

    def __call__(self, method, path, body):
        if method == "POST" and not (
            isinstance(body, dict) and "name" in body and isinstance(body.get("note", ""), str)
        ):
            return 400, {}
        key = path.rpartition("/")[2]
        if path == "/items" and method == "GET":
            return 200, {"items": [self.rows[k] for k in self.order if k in self.rows][: self.page]}
        if method == "POST":
            if self.upsert:
                if self.upsert != "unchanged":
                    self.rows[3].update(body)
                if 3 not in self.order:
                    self.order.insert(0, 3)
                return 201, self.rows[3]
            new = max([*self.rows, 100]) + 1
            self.rows[new] = {"id": new, **(body if self.echo else {"name": body["name"]})}
            self.order.insert(0, new)
            return 201, self.rows[new]
        if not key.isdigit() or int(key) not in self.rows:
            return 404, {}
        if method == "DELETE":
            del self.rows[int(key)]
            self.order.remove(int(key))
            return 204, None
        return 200, self.rows[int(key)]


def cleanup(sink):
    assert sink.execute().status == "completed"
    return sink.done("stateful")["cleanup"]


@pytest.mark.parametrize(
    "shop",
    [
        Shop(upsert="unchanged"),  # An existing row moves onto the visible page.
        Shop(upsert="overwrites", page=2),  # The same, pushing another row off the page.
    ],
    ids=["page-change", "displaced"],
)
def test_an_existing_row_that_becomes_visible_is_never_deleted(shop):
    with serve(shop) as (url, calls):
        stats = cleanup(writable(url, DOC))
    assert ("POST", "/items") in calls and not [c for c in calls if c[0] == "DELETE"]
    assert set(shop.rows) == {1, 2, 3}
    assert stats["unconfirmed"] > 0 and stats["created"] == stats["deleted"] == 0


def test_a_matching_id_in_a_nested_object_is_not_ownership():
    """The upserted row stays hidden while another row now embeds an object with its ID."""
    shop = Shop()

    def answer(method, path, body):
        if method == "POST":
            shop.rows[1]["last_change"] = {"id": 3, **body}
            return 201, shop.rows[3]
        return shop(method, path, body)

    with serve(answer) as (url, calls):
        stats = cleanup(writable(url, DOC))
    assert not [c for c in calls if c[0] == "DELETE"] and set(shop.rows) == {1, 2, 3}
    assert stats["unconfirmed"] > 0


@pytest.mark.parametrize("why", ["enum", "not_echoed"])
def test_a_row_without_the_runs_value_is_left_behind(why):
    """Nothing tells this row from an existing one, so it is reported and not deleted."""
    shop = Shop(echo=why != "not_echoed")
    with serve(shop) as (url, calls):
        stats = cleanup(writable(url, without_text() if why == "enum" else DOC))
    assert not [c for c in calls if c[0] == "DELETE"]
    assert stats["unconfirmed"] == len(shop.rows) - 3 > 0


def test_a_row_carrying_the_runs_value_is_cleaned_up():
    shop = Shop()
    with serve(shop) as (url, _):
        sink = writable(url, DOC)
        stats = cleanup(sink)
        created = [c for c in sink.cases if c.operation_id == "create"]
        notes = [c.request.body["note"] for c in created if c.response.status == 201]
        assert len(set(notes)) == len(notes) > 1, "each create needs its own value"
        # Invalid bodies that the API accepted are marked without repairing them.
        assert any(set(c.request.body) - {"name", "note"} for c in created if c.request.body)
        assert set(shop.rows) == {1, 2, 3} and stats["unconfirmed"] == 0 < stats["deleted"]
        # A stored sequence proves ownership again with a new value.
        key = next(c.sequence_id for c in created)
        again = orchestrator.replay_sequence(sink.config, sink.cases, sink.doc, key)
    assert again[0].request.body["note"] not in notes and set(shop.rows) == {1, 2, 3}


def account_document(values):
    """Items live under an account. The declared delete link maps only the given parameters."""
    both = [
        {"in": "path", "name": name, "required": True, "schema": {"type": "integer"}}
        for name in ("account_id", "item_id")
    ]
    created = {"description": "created", **content(ITEM)}
    created["links"] = {"remove": {"operationId": "remove", "parameters": values}}
    return {
        "openapi": "3.0.3",
        "info": {"title": "Accounts", "version": "1"},
        "paths": {
            "/accounts/{account_id}/items": {
                "parameters": both[:1],
                "post": {
                    "operationId": "create",
                    "requestBody": {"required": True, **content(NEW)},
                    "responses": {"201": created},
                },
            },
            "/accounts/{account_id}/items/{item_id}": {
                "parameters": both,
                "delete": {
                    "operationId": "remove",
                    "responses": {"204": {"description": "gone"}, "404": {"description": "no"}},
                },
            },
        },
    }


class Steps:
    """One sequence against a live server, driven step by step."""

    def __init__(self, url, doc):
        import schemathesis as st

        from api_sentinel.engine.auth import Credentials
        from api_sentinel.engine.budget import Budget
        from api_sentinel.engine.phases.stateful import Sequence, cleanup_stats, discover
        from api_sentinel.engine.transport import Transport
        from api_sentinel.security.targets import Pins, authorize

        config = Items(url).config
        pins = Pins(True)
        budget = Budget(config.limits, lambda: False)
        transport = Transport(
            config, authorize(config, pins), Credentials(config.auth, {}, pins, budget), "r"
        )
        self.schema = st.openapi.from_dict(doc)
        registry = index(doc)
        links = discover(self.schema.as_state_machine(), registry)
        self.stats = cleanup_stats()
        self.steps = Sequence(
            config, transport, registry, links, self.schema, lambda _: None, self.stats, "stateful"
        )

    def call(self, method, path, body=None, **params):
        extra = {} if body is None else {"body": body, "media_type": "application/json"}
        case = self.schema[path][method].Case(path_parameters=params, **extra)
        return self.steps.call(case)[0]


COLLECTION = "/accounts/{account_id}/items"
MEMBER = COLLECTION + "/{item_id}"


@pytest.mark.parametrize("mapped", ["item", "unresolved", "both"])
def test_a_declared_link_grants_only_the_complete_key(mapped):
    """Two accounts hold an item 5. The link authorizes a delete in one of them."""
    from api_sentinel.engine.phases.stateful import NotOwned

    values = {"item_id": "$response.body#/id"}
    if mapped != "item":
        name = "account" if mapped == "both" else "missing"
        values["account_id"] = f"$response.body#/{name}"
    rows = {(1, 5), (2, 5)}

    def answer(method, path, body):
        parts = path.split("/")
        if method == "POST":
            rows.add((int(parts[2]), 5))
            return 201, {"id": 5, "account": int(parts[2]), **body}
        key = int(parts[2]), int(parts[4])
        if key not in rows:
            return 404, {}
        rows.discard(key)
        return 204, None

    with serve(answer) as (url, calls):
        run = Steps(url, account_document(values))
        run.call("POST", COLLECTION, {"name": "a"}, account_id=1)
        with pytest.raises(NotOwned):
            run.call("DELETE", MEMBER, account_id=2, item_id=5)
        assert (2, 5) in rows and len(calls) == 1
        if mapped == "unresolved":
            with pytest.raises(NotOwned):
                run.call("DELETE", MEMBER, account_id=1, item_id=5)
            return
        assert run.call("DELETE", MEMBER, account_id=1, item_id=5).response.status == 204
        # The identifier may be reused by a row that someone else created.
        rows.add((1, 5))
        with pytest.raises(NotOwned):
            run.call("DELETE", MEMBER, account_id=1, item_id=5)
        assert (1, 5) in rows
        # Creating it again grants a new delete.
        run.call("POST", COLLECTION, {"name": "a"}, account_id=1)
        run.steps.cleanup()
    assert rows == {(2, 5)} and run.stats["deleted"] == 2


def secured_document():
    def op(name):
        return {"operationId": name, "responses": {"200": {"description": "ok"}}}

    return {
        "openapi": "3.0.3",
        "info": {"title": "Secured", "version": "1"},
        "components": {"securitySchemes": {"login": {"type": "http", "scheme": "bearer"}}},
        "security": [{"login": []}],
        "paths": {"/x": {m: op(m) for m in ("get", "post", "put", "delete")}},
    }


@pytest.mark.parametrize("strategies", [["performance"], ["performance", "stateful"]])
def test_a_performance_only_run_sends_no_writes(strategies):
    with serve(lambda method, path, body: (200, {})) as (url, calls):
        sink = Memory(url)
        sink.document = lambda _: secured_document()
        sink.findings = lambda *_: None  # Failures are reproduced, as in a real run.
        sink.sessions["key"] = uuid4().hex
        sink.config.target.allowed_methods = ["GET", "POST", "PUT", "DELETE"]
        sink.config.auth = {"kind": "bearer", "values": {"token": "session:key"}}
        sink.config.limits.max_requests_total = 40
        for name in ("examples", "positive"):
            getattr(sink.config.strategies, name).enabled = False
        for name in strategies:
            getattr(sink.config.strategies, name).enabled = True
        assert sink.execute().status == "completed"
    probed = {c.request.method for c in sink.cases if len(c.checks) == 1}
    if strategies == ["performance"]:
        assert {method for method, _ in calls} == {"GET"} and probed == {"GET"}
    else:
        assert {"POST", "DELETE"} <= probed, "a functional phase still probes writes"
