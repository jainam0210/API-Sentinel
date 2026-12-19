# Spec comparison corpus

Each case provides two standalone OpenAPI 3.1 documents and an independent label. Compare
`old.yaml` to `new.yaml` in that order. A label's `breaking` value applies to existing clients
of the old version. `direction` identifies the affected side of the contract.

| Direction | Meaning |
| --- | --- |
| `request` | Client to server |
| `response` | Server to client |
| `both` | An operation is added or removed, affecting both sides |
| `neither` | Only metadata changes |

`direction_sensitive` identifies cases where request and response compatibility must be reasoned
about separately. `ambiguous` marks labels that depend on client assumptions or documented
behavior beyond schema validation. Each rationale states the applicable assumption. The binary
label is used for scoring. The labels are independent judgments and may differ from a tool's
classification.
