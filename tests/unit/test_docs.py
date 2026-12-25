"""Step 9: the documents match the repository. Offline, so external links are not opened."""

import ast
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
LISTED = subprocess.run(
    ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
    cwd=ROOT,
    capture_output=True,
    text=True,
    check=True,
).stdout.split("\0")
FILES = sorted({ROOT / name for name in LISTED if name and (ROOT / name).is_file()})
DOCS = [path for path in FILES if path.suffix == ".md"]
GUIDES = ("ARCHITECTURE.md", "LEARNING_GUIDE.md", "TECHNICAL_QA.md")
LINK = re.compile(r"!?\[(?:[^\[\]]|\[[^\]]*\])*\]\(([^()\s]+)\)")
FENCE = re.compile(r"^(```|~~~).*?^\1", re.DOTALL | re.MULTILINE)
REFERENCE = re.compile(r"`([\w./-]+\.(?:py|tsx?|yml|toml|sh))(?::([\w.]+))?`")
# Container users and an example, not a person's home directory.
HOME = re.compile(r"/(?:home|Users)/(?!sentinel\b|user\b|runner\b)[A-Za-z0-9_][\w.-]*/")


def name(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def anchors(text: str) -> set[str]:
    """Heading anchors as GitHub writes them."""
    found: dict[str, int] = {}
    result = set()
    for heading in re.findall(r"^#{1,6} +(.+?) *$", FENCE.sub("", text), re.MULTILINE):
        plain = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", heading).lower()
        slug = re.sub(r"[^\w\- ]", "", plain).replace(" ", "-")
        count = found.get(slug, 0)
        found[slug] = count + 1
        result.add(f"{slug}-{count}" if count else slug)
    return result


def definitions(path: Path) -> set[str]:
    found = set()
    for node in ast.parse(path.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef):
            found.add(node.name)
        if isinstance(node, ast.ClassDef):
            found |= {
                f"{node.name}.{item.name}"
                for item in node.body
                if isinstance(item, ast.FunctionDef | ast.AsyncFunctionDef)
            }
    return found


def attribution(path: Path) -> list[str]:
    section = path.read_text(encoding="utf-8").split("\n## Attribution\n")[1].split("\n## ")[0]
    return [line for line in section.splitlines() if line.startswith("|")]


@pytest.mark.parametrize("path", DOCS, ids=name)
def test_local_links_and_anchors_exist(path):
    dead = []
    for target in LINK.findall(FENCE.sub("", path.read_text(encoding="utf-8"))):
        if re.match(r"[a-z][a-z0-9+.-]*:", target):
            continue
        file, _, anchor = target.partition("#")
        destination = (path.parent / file).resolve() if file else path
        if not destination.exists() or (
            anchor
            and destination.suffix == ".md"
            and anchor not in anchors(destination.read_text(encoding="utf-8"))
        ):
            dead.append(target)
    assert dead == []


@pytest.mark.parametrize("guide", GUIDES)
def test_code_references_name_real_files_and_functions(guide):
    references = REFERENCE.findall((ROOT / "docs" / guide).read_text(encoding="utf-8"))
    assert references
    wrong = []
    for file, symbol in references:
        places = (ROOT / "src/api_sentinel" / file, ROOT / file)
        path = next((place for place in places if place.is_file()), None)
        if path is None:
            wrong.append(file)
        elif symbol and symbol not in (
            definitions(path) if path.suffix == ".py" else re.findall(r"\w+", path.read_text())
        ):
            wrong.append(f"{file}:{symbol}")
    assert wrong == []


def test_documents_leave_nothing_to_do():
    marker = re.compile(r"\b(?:TODO|FIXME|TBD|XXX)\b")
    # The brief is the original request, kept as it was written.
    found = [name(p) for p in DOCS if p.name != "BRIEF.md" and marker.search(p.read_text())]
    assert found == []


def test_no_file_names_a_personal_home_directory():
    found = []
    for path in FILES:
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        if HOME.search(text):
            found.append(name(path))
    assert found == []


def test_agent_instructions_are_identical():
    assert (ROOT / "CLAUDE.md").read_bytes() == (ROOT / "AGENTS.md").read_bytes()


def test_attribution_tables_match():
    table = attribution(ROOT / "README.md")
    assert len(table) > 2
    assert table == attribution(ROOT / "docs/DESIGN_DECISIONS.md")


def test_every_decision_is_in_the_index_once():
    text = (ROOT / "docs/DESIGN_DECISIONS.md").read_text(encoding="utf-8")
    index = text.split("\n## Index\n")[1].split("\n## ")[0]
    entries = re.findall(r"^## D-log-(\d+) ", text, re.MULTILINE)
    assert sorted(re.findall(r"^- \[(\d+)\]", index, re.MULTILINE), key=int) == entries


def test_every_example_is_linked_from_the_readme_and_the_index():
    examples = [p.name for p in (ROOT / "examples").iterdir() if p.suffix in (".toml", ".yml")]
    assert examples
    readme, index = (ROOT / file for file in ("README.md", "examples/README.md"))
    assert [e for e in examples if f"(examples/{e})" not in readme.read_text()] == []
    assert [e for e in examples if f"({e})" not in index.read_text()] == []


def test_media_is_used_and_the_recording_is_under_5_mb():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    media = list((ROOT / "docs/media").iterdir())
    assert [p.name for p in media if f"(docs/media/{p.name})" not in readme] == []
    assert 0 < (ROOT / "docs/media/demo.gif").stat().st_size < 5_000_000


def test_every_hands_on_issue_has_a_status():
    lines = (ROOT / "ISSUES.md").read_text(encoding="utf-8").splitlines()
    issues = [i for i, line in enumerate(lines) if re.match(r"- I-\d\d ", line)]
    assert len(issues) == 39
    status = {lines[i].split()[1]: lines[i + 1] for i in issues}
    deferred = [n for n, line in status.items() if line.startswith("  - **Open, deferred.**")]
    assert deferred == ["I-37", "I-38"]  # Only what the owner agreed to defer stays open.
    assert [n for n in status if n not in deferred and "**Fixed in " not in status[n]] == []
