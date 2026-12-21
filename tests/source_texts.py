"""Finds all texts of the interface in the code and in the templates."""

import ast
import re
from html.parser import HTMLParser
from pathlib import Path

from jinja2 import Environment, nodes

PACKAGE = Path(__file__).parent.parent / "src" / "peoplebase"
CALLS = {"t": slice(0, 1), "q": slice(0, 1), "plural": slice(1, 3)}  # which arguments are texts


def from_python() -> set[str]:
    texts = set()
    for file in PACKAGE.glob("*.py"):
        for k in ast.walk(ast.parse(file.read_text())):
            if isinstance(k, ast.Call) and isinstance(k.func, ast.Name) and k.func.id in CALLS:
                parts = (a for a in k.args[CALLS[k.func.id]] if isinstance(a, ast.Constant))
                texts |= {a.value for a in parts}
    return texts


def templates() -> dict[str, nodes.Template]:
    return {d.name: Environment().parse(d.read_text()) for d in (PACKAGE / "templates").glob("*.html")}


def from_templates() -> set[str]:
    texts = set()
    for template in templates().values():
        for k in template.find_all(nodes.Call):
            if isinstance(k.node, nodes.Name) and k.node.name in CALLS:
                texts |= {a.value for a in k.args[CALLS[k.node.name]] if isinstance(a, nodes.Const)}
    return texts


def all_texts() -> set[str]:
    return from_python() | from_templates()


ANNOUNCED = ("aria-label", "title", "placeholder", "alt", "data-name", "data-copied", "data-no-connection")


class _Visible(HTMLParser):
    def __init__(self):
        super().__init__()
        self.texts, self.quiet = [], None

    def handle_starttag(self, tag, attrs):
        # <code> only contains addresses and passwords, translate="no" names such as those of packages.
        if tag in ("script", "style", "code") or ("translate", "no") in attrs:
            self.quiet = tag
        self.texts += [w for name, w in attrs if name in ANNOUNCED and w]

    def handle_endtag(self, tag):
        if tag == self.quiet:
            self.quiet = None

    def handle_data(self, data):
        if not self.quiet and data.strip():
            self.texts.append(data.strip())


def visible(page: str) -> list[str]:
    """Everything that someone reads on a page or hears from a screen reader."""
    reader = _Visible()
    reader.feed(page)
    return reader.texts


def words(text: str) -> set[str]:
    return set(re.findall(r"[^\W\d_]{3,}", text.lower()))
