"""Findet alle Texte der Oberfläche im Code und in den Vorlagen."""

import ast
import re
from html.parser import HTMLParser
from pathlib import Path

from jinja2 import Environment, nodes

PAKET = Path(__file__).parent.parent / "src" / "peoplebase"
AUFRUFE = {"t": slice(0, 1), "q": slice(0, 1), "mehrzahl": slice(1, 3)}  # welche Argumente Texte sind


def aus_python() -> set[str]:
    texte = set()
    for datei in PAKET.glob("*.py"):
        for k in ast.walk(ast.parse(datei.read_text())):
            if isinstance(k, ast.Call) and isinstance(k.func, ast.Name) and k.func.id in AUFRUFE:
                teile = (a for a in k.args[AUFRUFE[k.func.id]] if isinstance(a, ast.Constant))
                texte |= {a.value for a in teile}
    return texte


def vorlagen() -> dict[str, nodes.Template]:
    return {d.name: Environment().parse(d.read_text()) for d in (PAKET / "templates").glob("*.html")}


def aus_vorlagen() -> set[str]:
    texte = set()
    for vorlage in vorlagen().values():
        for k in vorlage.find_all(nodes.Call):
            if isinstance(k.node, nodes.Name) and k.node.name in AUFRUFE:
                texte |= {a.value for a in k.args[AUFRUFE[k.node.name]] if isinstance(a, nodes.Const)}
    return texte


def alle() -> set[str]:
    return aus_python() | aus_vorlagen()


ANGESAGT = ("aria-label", "title", "placeholder", "alt", "data-name", "data-kopiert", "data-keine-verbindung")


class _Sichtbar(HTMLParser):
    def __init__(self):
        super().__init__()
        self.texte, self.still = [], None

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "code"):  # in <code> stehen nur Adressen und Passwörter
            self.still = tag
        self.texte += [w for name, w in attrs if name in ANGESAGT and w]

    def handle_endtag(self, tag):
        if tag == self.still:
            self.still = None

    def handle_data(self, data):
        if not self.still and data.strip():
            self.texte.append(data.strip())


def sichtbar(seite: str) -> list[str]:
    """Alles, was jemand auf einer Seite liest oder vorgelesen bekommt."""
    leser = _Sichtbar()
    leser.feed(seite)
    return leser.texte


def woerter(text: str) -> set[str]:
    return set(re.findall(r"[^\W\d_]{3,}", text.lower()))
