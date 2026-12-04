"""The user docs show real code, real flags and real links.

Adapted from pssc's tests/unit/test_doc_examples.py. A fenced block whose
first line is a `#` comment naming a repository file must appear VERBATIM in
that file. Other blocks are prose illustrations, checked for what can be
checked without a source of truth: every `--flag` a `psslift <command>` line
shows is one `psslift <command> --help` offers, and relative links resolve.
"""
from __future__ import annotations

import io
import re
from contextlib import redirect_stdout
from pathlib import Path

import pytest

from psslift import cli

_ROOT = Path(__file__).resolve().parents[2]
_DOCS = _ROOT / "docs"
#: The user pages and the examples' walkthroughs; docs/design and docs/plan
#: are working notes, not checked.
_PAGES = (sorted(p for p in _DOCS.glob("*.md"))
          + sorted((_ROOT / "examples").glob("*/README.md")))

_FENCE = re.compile(r"^```(\w*)\n(.*?)^```$", re.MULTILINE | re.DOTALL)
_SOURCE_HEADER = re.compile(r"^#\s+([\w./-]+\.(?:py|toml|yaml|json|pss|sv|svh|f))\s*$")


class Block:
    def __init__(self, page: Path, lang: str, text: str, index: int):
        self.page, self.lang, self.index = page, lang, index
        lines = text.splitlines()
        m = _SOURCE_HEADER.match(lines[0]) if lines else None
        self.source = _ROOT / m.group(1) if m else None
        self.body = "\n".join(lines[1:] if m else lines).rstrip("\n")

    def __repr__(self) -> str:
        where = self.source.relative_to(_ROOT) if self.source else "(prose)"
        return f"{self.page.relative_to(_ROOT)}#{self.index} [{self.lang}] {where}"


def _blocks(page: Path):
    return [Block(page, m.group(1), m.group(2), i)
            for i, m in enumerate(_FENCE.finditer(page.read_text()))]


_ALL = [b for page in _PAGES for b in _blocks(page)]
_QUOTED = [b for b in _ALL if b.source is not None]


def test_the_user_pages_exist():
    """The guard on the rest: an empty page list passes vacuously."""
    names = {p.name for p in _PAGES}
    assert {"quickstart.md", "cli.md"} <= names, names
    assert any(b.lang == "bash" for b in _ALL), "no command line is shown"


@pytest.mark.parametrize("block", _QUOTED, ids=repr)
def test_a_quoted_block_is_verbatim_from_its_source(block: Block):
    assert block.source.is_file(), f"{block} names a file that does not exist"
    assert block.body in block.source.read_text(), (
        f"{block} is not verbatim in {block.source.relative_to(_ROOT)}; "
        f"fix the doc, not the source")


def _help_flags(argv: list) -> set:
    buf = io.StringIO()
    with pytest.raises(SystemExit), redirect_stdout(buf):
        cli.main(argv + ["--help"])
    return set(re.findall(r"(?<![\w-])--?[\w-]+", buf.getvalue()))


def test_every_flag_the_docs_show_is_a_real_option():
    for block in _ALL:
        if block.lang != "bash":
            continue
        for line in block.body.replace("\\\n", " ").splitlines():
            words = line.split()
            if not words or words[0] != "psslift":
                continue
            sub = [words[1]] if len(words) > 1 and not words[1].startswith("-") else []
            known = _help_flags(sub)
            for flag in re.findall(r"(?<![\w-])--?[A-Za-z][\w-]*", line):
                assert flag in known, (
                    f"{block} shows `{flag}`, which `psslift {' '.join(sub)} "
                    f"--help` does not offer")


def test_every_doc_link_resolves():
    link = re.compile(r"\[[^\]]+\]\((?!https?:)([^)#]+)")
    for page in _PAGES + [_ROOT / "README.md"]:
        for target in link.findall(page.read_text()):
            assert (page.parent / target).exists(), (
                f"{page.name} links to '{target}', which does not exist")
