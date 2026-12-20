"""Kinds of relationships. `a is the <kind> of b`.

Each pair is stored in exactly one direction, the other one follows from it.
"""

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
}
# What two people with a mutual relationship are together, for the history.
MUTUAL = {
    "sibling": q("siblings"),
    "cousin": q("cousins"),
    "spouse": q("married"),
    "partner": q("partners"),
    "date": q("dating"),
    "lover": q("lovers"),
    "ex": q("exes"),
    "friend": q("friends"),
    "best_friend": q("close friends"),
    "colleague": q("colleagues"),
}


def word(kind: str, gender: str = "") -> str:
    """The label as it appears in the middle of a sentence."""
    _, neutral, male, female = KINDS[kind]
    return t({"m": male, "f": female}.get(gender, neutral))


def label(kind: str, gender: str = "") -> str:
    return capitalized(word(kind, gender))


def sentence(a: str, kind: str, b: str) -> str:
    """The relationship in words, with the names of both people."""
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
