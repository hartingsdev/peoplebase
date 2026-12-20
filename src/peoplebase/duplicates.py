"""Who is probably in the address book twice. A few good hits are better than many."""

import re
from itertools import combinations

from .i18n import in_all_languages, q
from .text import number, searchable
from .vcard import NO_NAME, UNREADABLE

SAME_NAME, SAME_NUMBER, SAME_EMAIL = q("same name"), q("same phone number"), q("same email")


def _is_mobile(entry: dict) -> bool:
    """In Germany the number says it. Phones like to call every number "Mobile"."""
    german = re.match(r"\+49(1[5-7])?", number(entry["value"]))
    return bool(german[1]) if german else entry["label"] in in_all_languages("Mobile")


def _words(name: str) -> list[str]:
    """Without case and accents. Mueller is Müller, so the e after a vowel is left out everywhere."""
    return re.findall(r"\w+", re.sub("(?<=[aou])e", "", searchable(name)))


def _first_names(k: dict) -> list[list[str]]:
    return [words for f in ("first_name", "nickname") if (words := _words(k[f]))]


def _is_person(k: dict) -> bool:
    return bool(_first_names(k) or k["last_name"])


def _same_name(a: dict, b: dict) -> bool:
    if any(k["name"] in (*in_all_languages(NO_NAME), *in_all_languages(UNREADABLE)) for k in (a, b)):
        return False
    last = _words(a["last_name"])
    same_last = last and last == _words(b["last_name"])
    if same_last and any(name in _first_names(b) for name in _first_names(a)):
        return True
    return sorted(_words(a["name"])) == sorted(_words(b["name"]))  # in any order


def _first_names_fit(a: dict, b: dict) -> bool | None:
    """Also "A." and "Anna", or "Anna" and "Anna Maria". None if one of them isn't known."""
    ours, theirs = _first_names(a), _first_names(b)
    if not ours or not theirs:
        return None
    return any(
        all(x == y or (1 in (len(x), len(y)) and x[0] == y[0]) for x, y in zip(one, other, strict=False))
        for one in ours
        for other in theirs
    )


def _last_names_fit(a: dict, b: dict) -> bool:
    ours, theirs = _words(a["last_name"]), _words(b["last_name"])
    return not ours or not theirs or ours == theirs


def _names_fit(a: dict, b: dict) -> bool:
    """Nothing speaks against one person. A last name can change, so the first name is enough."""
    if not (_is_person(a) and _is_person(b)):
        return _same_name(a, b) or bool({a["name"], b["name"]} & {*in_all_languages(NO_NAME)})
    first = _first_names_fit(a, b)
    return _last_names_fit(a, b) if first is None else first


def _birthdays_differ(a: dict, b: dict) -> bool:
    """Only what both know counts: the year, or the day."""
    ours, theirs = (
        (d[:4] if d[:4].isdecimal() else "", d[-5:] if len(d) == 10 or d.startswith("--") else "")
        for d in (a["birthday"], b["birthday"])
    )
    return any(x and y and x != y for x, y in zip(ours, theirs, strict=True))


def reasons(a: dict, b: dict) -> list[str]:
    """Why these two are probably the same person. Empty if they probably aren't."""
    same_name, found = _same_name(a, b), []
    if _names_fit(a, b) or same_name:
        ours, theirs = ({number(n["value"]): n for n in k["phones"]} for k in (a, b))
        # Who lives together shares the landline. So it only counts if the first names are known to fit.
        at_home = same_name or (_first_names_fit(a, b) and _last_names_fit(a, b))
        shared = (ours.keys() & theirs.keys()) - {""}
        if any(at_home or _is_mobile(ours[n]) or _is_mobile(theirs[n]) for n in shared):
            found.append(SAME_NUMBER)
        ours, theirs = ({e["value"].casefold() for e in k["emails"]} for k in (a, b))
        if ours & theirs:
            found.append(SAME_EMAIL)
    if _birthdays_differ(a, b):  # for example father and son, unless more than the name is the same
        return [SAME_NAME, *found] if same_name and found else []
    return [SAME_NAME, *found] if same_name else found


def pairs(contacts: list[dict]) -> list[tuple[dict, dict, list[str]]]:
    """Compares only contacts that have something in common."""
    groups: dict[tuple, list[int]] = {}
    for position, k in enumerate(contacts):
        keys = {("number", number(n["value"])) for n in k["phones"]}
        keys |= {("email", e["value"].casefold()) for e in k["emails"]}
        keys |= {("word", word) for f in ("name", "nickname") for word in _words(k[f])}
        for shared in keys:
            groups.setdefault(shared, []).append(position)
    candidates = {pair for group in groups.values() for pair in combinations(group, 2)}
    return [
        (contacts[a], contacts[b], why)
        for a, b in sorted(candidates)
        if (why := reasons(contacts[a], contacts[b]))
    ]
