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
