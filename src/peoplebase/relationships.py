"""Kinds of relationships. `a is the <kind> of b`.

Each pair is stored in exactly one direction, the other one follows from it.
"""

from itertools import product

from .dates import format_date
from .i18n import capitalized, q, t

# kind: (inverse, label, male, female)
KINDS = {
    "parent": ("child", q("parent"), q("father"), q("mother")),
    "child": ("parent", q("child"), q("son"), q("daughter")),
    "sibling": ("sibling", q("sibling"), q("brother"), q("sister")),
    "grandparent": ("grandchild", q("grandparent"), q("grandfather"), q("grandmother")),
    "grandchild": ("grandparent", q("grandchild"), q("grandson"), q("granddaughter")),
    "aunt_uncle": ("niece_nephew", q("uncle or aunt"), q("uncle"), q("aunt")),
    "niece_nephew": ("aunt_uncle", q("nephew or niece"), q("nephew"), q("niece")),
    "cousin": ("cousin", q("cousin"), q("cousin|male"), q("cousin|female")),
    "step_parent": ("step_child", q("step-parent"), q("stepfather"), q("stepmother")),
    "step_child": ("step_parent", q("stepchild"), q("stepson"), q("stepdaughter")),
    "godparent": ("godchild", q("godparent"), q("godfather"), q("godmother")),
    "godchild": ("godparent", q("godchild"), q("godson"), q("goddaughter")),
    "spouse": ("spouse", q("spouse"), q("husband"), q("wife")),
    "engaged": ("engaged", q("fiancé or fiancée"), q("fiancé"), q("fiancée")),
    "partner": ("partner", q("partner"), q("partner|male"), q("partner|female")),
    "date": ("date", q("date"), q("date"), q("date")),
    "lover": ("lover", q("lover"), q("lover|male"), q("lover|female")),
    "in_love_with": ("loved_by", q("admirer"), q("admirer"), q("admirer")),
    "loved_by": ("in_love_with", q("crush"), q("crush"), q("crush")),
    "ex": ("ex", q("ex"), q("ex-partner|male"), q("ex-partner|female")),
    "friend": ("friend", q("friend"), q("friend|male"), q("friend|female")),
    "best_friend": ("best_friend", q("close friend"), q("best friend|male"), q("best friend|female")),
    "colleague": ("colleague", q("colleague"), q("colleague|male"), q("colleague|female")),
    "manager": ("report", q("manager"), q("manager|male"), q("manager|female")),
    "report": ("manager", q("team member"), q("team member|male"), q("team member|female")),
    "mentor": ("mentee", q("mentor"), q("mentor|male"), q("mentor|female")),
    "mentee": ("mentor", q("mentee"), q("mentee"), q("mentee")),
    "landlord": ("tenant", q("landlord"), q("landlord|male"), q("landlord|female")),
    "tenant": ("landlord", q("tenant"), q("tenant|male"), q("tenant|female")),
    "neighbour": ("neighbour", q("neighbour"), q("neighbour|male"), q("neighbour|female")),
    "acquaintance": ("acquaintance", q("acquaintance"), q("acquaintance|male"), q("acquaintance|female")),
    # What it is, the user says in their own words.
    "other": ("other", q("something else"), q("something else"), q("something else")),
}
# What two people with a mutual relationship are together, for the history.
MUTUAL = {
    "sibling": q("siblings"),
    "cousin": q("cousins"),
    "spouse": q("married"),
    "engaged": q("engaged"),
    "partner": q("partners"),
    "date": q("dating"),
    "lover": q("lovers"),
    "ex": q("exes"),
    "friend": q("friends"),
    "best_friend": q("close friends"),
    "colleague": q("colleagues"),
    "neighbour": q("neighbours"),
    "acquaintance": q("acquaintances"),
    "other": q("connected"),  # only without a description of its own
}
OWN_WORDS = "other"
LONGEST_LABEL = 40


def word(kind: str, gender: str = "") -> str:
    """The label as it appears in the middle of a sentence."""
    _, neutral, male, female = KINDS[kind]
    return t({"m": male, "f": female}.get(gender, neutral))


def label(kind: str, gender: str = "") -> str:
    return capitalized(word(kind, gender))


def sentence(a: str, kind: str, b: str, custom_label: str = "") -> str:
    """The relationship in words, with the names of both people."""
    if custom_label:
        return t("{a} and {b} ({relationship})", a=a, b=b, relationship=custom_label)
    if kind in MUTUAL:
        return t("{a} and {b} ({relationship})", a=a, b=b, relationship=t(MUTUAL[kind]))
    return t("{a} is the {relationship} of {b}", a=a, b=b, relationship=t(KINDS[kind][1]))


def inverse(kind: str) -> str:
    return KINDS[kind][0]


def normalized(a: str, kind: str, b: str) -> tuple[str, str, str]:
    """The same relationship always gives the same notation, no matter from which side."""
    opposite = inverse(kind)
    order = list(KINDS)
    if opposite == kind:
        return (a, kind, b) if a < b else (b, kind, a)
    return (a, kind, b) if order.index(kind) < order.index(opposite) else (b, opposite, a)


# --- Period ---


def is_before(a: str, b: str) -> bool:
    """Certainly earlier. 2015 and June 2015 could be the same time, and so could anything unknown."""
    n = min(len(a), len(b))
    return a[:n] < b[:n]


def period(since: str, until: str) -> str:
    if since and until:
        return t("{since} to {until}", since=format_date(since), until=format_date(until))
    if until:
        return t("until {date}", date=format_date(until))
    return t("since {date}", date=format_date(since)) if since else ""


def combined_period(a: dict, b: dict) -> dict:
    """One period for the same relationship known twice: the more precise dates, if in doubt those of `a`."""
    new = {f: b[f] if b[f].startswith(a[f]) else a[f] for f in ("since", "until")}
    return {f: a[f] for f in new} if is_before(new["until"], new["since"]) else new


def full_sentence(b: dict, names: dict[str, str]) -> str:
    """A stored relationship with both names and its period."""
    a, c = names.get(b["a"], "?"), names.get(b["b"], "?")
    text = sentence(a, b["kind"], c, b.get("custom_label", ""))
    # The history has entries from before there were periods.
    return ", ".join(filter(None, (text, period(b.get("since", ""), b.get("until", "")))))


# --- What can't be true ---
# Only what is certainly wrong. All kinds here are written the way they are stored, see `normalized`.

ANCESTORS = {"parent", "grandparent"}
# Nobody is one of these for someone who is one of these for them.
ONE_WAY = (ANCESTORS | {"aunt_uncle"}, {"step_parent"}, {"godparent"})
_CLOSE_FAMILY = ("parent", "grandparent", "sibling")
_COUPLES = ("spouse", "engaged", "partner", "date", "lover", "ex")
NEVER_BOTH = {
    *map(frozenset, product(_CLOSE_FAMILY, _COUPLES)),
    frozenset(("parent", "sibling")),
    frozenset(("grandparent", "sibling")),
}
ONE_AFTER_THE_OTHER = {frozenset(("ex", kind)) for kind in ("spouse", "engaged", "partner")}
# Who counts as a couple now, for example to show them side by side.
TOGETHER = ("spouse", "engaged", "partner")
YOUNGEST_PARENT = 12  # years


def contradiction(new: dict, others: list[dict], people: dict[str, dict]) -> str:
    """Why `new` can't be true next to the `others`, or nothing. `people` has names and birthdays."""
    names = {uid: k["name"] for uid, k in people.items()}
    text = full_sentence(new, names)
    for old in others:
        if {old["a"], old["b"]} != {new["a"], new["b"]}:
            continue
        kinds, existing = frozenset((old["kind"], new["kind"])), full_sentence(old, names)
        opposite = old["a"] == new["b"] and any(kinds <= group for group in ONE_WAY)
        if opposite or kinds in NEVER_BOTH:
            return t("“{new}” doesn’t fit with “{old}”, which is already there.", new=text, old=existing)
        if kinds in ONE_AFTER_THE_OTHER and not (_over_before(old, new) or _over_before(new, old)):
            return t(
                "“{new}” doesn’t fit with “{old}”, which is already there."
                " If one came after the other, enter until when the earlier one lasted.",
                new=text,
                old=existing,
            )
    if new["kind"] in ANCESTORS and (line := _descent(new["b"], new["a"], others)):
        return t(
            "“{new}” doesn’t fit, {name} would be among their own ancestors: {line}.",
            new=text,
            name=names[new["b"]],
            line=", ".join(full_sentence(b, names) for b in line),
        )
    return too_young(new, people)


def too_young(b: dict, people: dict[str, dict]) -> str:
    """Why someone can't be a parent yet, or nothing."""
    born, child_born = (people[uid]["birthday"] for uid in (b["a"], b["b"]))
    both_known = len(born) == len(child_born) == 10  # otherwise without a year, or nothing
    if b["kind"] == "parent" and both_known and _years_after(born, YOUNGEST_PARENT) > child_born:
        return t(
            "“{new}” doesn’t fit the birthdays, {born} and {child_born}."
            " A parent is at least {n} years older.",
            new=full_sentence(b, {uid: k["name"] for uid, k in people.items()}),
            born=format_date(born),
            child_born=format_date(child_born),
            n=YOUNGEST_PARENT,
        )
    return ""


def _years_after(iso: str, years: int) -> str:
    return f"{int(iso[:4]) + years}{iso[4:]}"


def _over_before(a: dict, b: dict) -> bool:
    return bool(a["until"]) and not is_before(b["since"], a["until"])


def _descent(ancestor: str, descendant: str, relationships: list[dict]) -> list[dict]:
    """The relationships that lead from someone down to one of their descendants."""
    ways, reached = [(ancestor, [])], {ancestor}
    for person, way in ways:
        for b in relationships:
            if b["kind"] in ANCESTORS and b["a"] == person and b["b"] not in reached:
                if b["b"] == descendant:
                    return [*way, b]
                reached.add(b["b"])
                ways.append((b["b"], [*way, b]))
    return []
