"""Comparing texts the way people do."""

import re
import unicodedata

# Unicode doesn't split these letters into a base letter and a mark.
BASE_LETTERS = str.maketrans(
    {"ł": "l", "ø": "o", "đ": "d", "ð": "d", "þ": "th", "æ": "ae", "œ": "oe", "ı": "i"}
)


def searchable(text: str) -> str:
    """Without case and accents."""
    decomposed = unicodedata.normalize("NFKD", text.casefold()).translate(BASE_LETTERS)
    return "".join(z for z in decomposed if not unicodedata.combining(z))


def number(value: str) -> str:
    """A phone number in one notation: `+49 (0) 171 23-45` and `0171/2345` are the same.

    Numbers without a country code are taken as German. Very short ones are nothing: `110`."""
    digits = re.sub(r"[^\d+]", "", value.replace("(0)", ""))
    digits = re.sub(r"^(00|\+)", "+", digits)
    digits = re.sub(r"^(0|\+490)", "+49", digits)
    return digits if len(digits) > 6 else ""
