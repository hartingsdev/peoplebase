"""The language of the interface. Every account has its own, it is chosen at the start of each request.

Code and templates contain the English texts. Every other language is a file in `locales/`, for
example `de.json`: English text -> translation. The entry `English` says what the language calls
itself. Whatever is missing appears in English.

If the same English text needs two translations, it gets a suffix after a bar: `friend|female`.
The suffix is never shown.
"""

import json
from contextvars import ContextVar
from pathlib import Path

DEFAULT = "en"
CATALOGUES: dict[str, dict[str, str]] = {DEFAULT: {}} | {
    file.stem: json.loads(file.read_text(encoding="utf-8"))
    for file in sorted((Path(__file__).parent / "locales").glob("*.json"))
}
_current = ContextVar("language", default=DEFAULT)


def current() -> str:
    return _current.get()


def select_language(code: str) -> None:
    """For the rest of this request. The store remembers it for the next ones."""
    _current.set(code if code in CATALOGUES else DEFAULT)


def q(source: str) -> str:
    """Marks a text that `t` translates later, when it is shown."""
    return source


def in_language(code: str, source: str) -> str:
    return CATALOGUES[code].get(source) or source.partition("|")[0]


def t(source: str, **values) -> str:
    """The text in the current language, with the values filled in."""
    text = in_language(current(), source)
    return text.format(**values) if values else text


def plural(n: int, one: str, many: str, **values) -> str:
    return t(one if n == 1 else many, n=n, **values)


def in_all_languages(source: str) -> list[str]:
    """The text in every language, the current one first. This is how stored texts are recognised."""
    return list(dict.fromkeys(in_language(k, source) for k in (current(), *CATALOGUES)))


def capitalized(text: str) -> str:
    """Starts with a capital letter. English labels are lower case so that they fit into sentences."""
    return text[:1].upper() + text[1:]


def names() -> dict[str, str]:
    """All languages, each with its own name."""
    return {k: in_language(k, q("English")) for k in CATALOGUES}
