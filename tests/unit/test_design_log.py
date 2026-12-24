import re
from collections import Counter
from pathlib import Path

LOG = Path(__file__).resolve().parents[2] / "docs/DESIGN_DECISIONS.md"


def test_decision_numbers_are_unique_and_in_order():
    """Parallel lanes once took the same number. Proposals are renumbered on integration."""
    text = LOG.read_text(encoding="utf-8")
    numbers = [int(n) for n in re.findall(r"^## D-log-(\d+) ", text, re.MULTILINE)]
    assert numbers
    assert [n for n, count in Counter(numbers).items() if count > 1] == []
    assert numbers == sorted(numbers)


def test_no_document_promises_or_claims_screen_reader_support():
    """I-27: the manual review of D-log-55 is superseded."""
    assert "## D-log-55 (superseded by D-log-56) " in LOG.read_text(encoding="utf-8")
    root = LOG.parents[1]
    for name in ("README.md", "tests/README.md", "examples/README.md"):
        assert not re.search(r"screen[\s-]+reader", (root / name).read_text(), re.IGNORECASE), name
