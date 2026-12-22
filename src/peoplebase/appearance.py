"""Light or dark. Every account can choose, otherwise the device decides.

Like the language, the choice is made at the start of each request and every page reads it from here.
"""

from contextvars import ContextVar

THEMES = ("", "light", "dark")  # "" follows the device
_current = ContextVar("theme", default="")


def current_theme() -> str:
    return _current.get()


def select_theme(theme: str) -> None:
    """For the rest of this request. The store remembers it for the next ones."""
    _current.set(theme if theme in THEMES else "")
