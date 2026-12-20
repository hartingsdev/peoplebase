"""Arten von Beziehungen. `a ist <art> von b`.

Je Paar wird genau eine Richtung gespeichert, die andere ergibt sich daraus.
"""

from .sprache import gross, q, t

# art: (Gegenrichtung, Bezeichnung, männlich, weiblich)
ARTEN = {
    "elternteil": ("kind", q("parent"), q("father"), q("mother")),
    "kind": ("elternteil", q("child"), q("son"), q("daughter")),
    "geschwister": ("geschwister", q("sibling"), q("brother"), q("sister")),
    "grosselternteil": ("enkelkind", q("grandparent"), q("grandfather"), q("grandmother")),
    "enkelkind": ("grosselternteil", q("grandchild"), q("grandson"), q("granddaughter")),
    "onkel_tante": ("neffe_nichte", q("uncle or aunt"), q("uncle"), q("aunt")),
    "neffe_nichte": ("onkel_tante", q("nephew or niece"), q("nephew"), q("niece")),
    "cousin": ("cousin", q("cousin"), q("cousin|male"), q("cousin|female")),
    "stiefelternteil": ("stiefkind", q("step-parent"), q("stepfather"), q("stepmother")),
    "stiefkind": ("stiefelternteil", q("stepchild"), q("stepson"), q("stepdaughter")),
    "pate": ("patenkind", q("godparent"), q("godfather"), q("godmother")),
    "patenkind": ("pate", q("godchild"), q("godson"), q("goddaughter")),
    "verheiratet": ("verheiratet", q("spouse"), q("husband"), q("wife")),
    "partner": ("partner", q("partner"), q("partner|male"), q("partner|female")),
    "date": ("date", q("date"), q("date"), q("date")),
    "liebhaber": ("liebhaber", q("lover"), q("lover|male"), q("lover|female")),
    "verliebt_in": ("geliebt_von", q("admirer"), q("admirer"), q("admirer")),
    "geliebt_von": ("verliebt_in", q("crush"), q("crush"), q("crush")),
    "ex": ("ex", q("ex"), q("ex-partner|male"), q("ex-partner|female")),
    "freund": ("freund", q("friend"), q("friend|male"), q("friend|female")),
    "bester_freund": ("bester_freund", q("close friend"), q("best friend|male"), q("best friend|female")),
    "kollege": ("kollege", q("colleague"), q("colleague|male"), q("colleague|female")),
    "vorgesetzt": ("unterstellt", q("manager"), q("manager|male"), q("manager|female")),
    "unterstellt": ("vorgesetzt", q("team member"), q("team member|male"), q("team member|female")),
    "mentor": ("mentee", q("mentor"), q("mentor|male"), q("mentor|female")),
    "mentee": ("mentor", q("mentee"), q("mentee"), q("mentee")),
}
# Was zwei gegenseitig Verbundene zusammen sind, für den Verlauf.
PAARE = {
    "geschwister": q("siblings"),
    "cousin": q("cousins"),
    "verheiratet": q("married"),
    "partner": q("partners"),
    "date": q("dating"),
    "liebhaber": q("lovers"),
    "ex": q("exes"),
    "freund": q("friends"),
    "bester_freund": q("close friends"),
    "kollege": q("colleagues"),
}


def wort(art: str, geschlecht: str = "") -> str:
    """Die Bezeichnung, wie sie mitten in einem Satz steht."""
    _, neutral, m, w = ARTEN[art]
    return t({"m": m, "w": w}.get(geschlecht, neutral))


def bezeichnung(art: str, geschlecht: str = "") -> str:
    return gross(wort(art, geschlecht))


def satz(a: str, art: str, b: str) -> str:
    """Die Beziehung in Worten, mit den Namen der beiden."""
    if art in PAARE:
        return t("{a} and {b} ({relationship})", a=a, b=b, relationship=t(PAARE[art]))
    return t("{a} is the {relationship} of {b}", a=a, b=b, relationship=t(ARTEN[art][1]))


def gegenrichtung(art: str) -> str:
    return ARTEN[art][0]


def normalform(a: str, art: str, b: str) -> tuple[str, str, str]:
    """Dieselbe Beziehung ergibt immer dieselbe Schreibweise, egal von welcher Seite."""
    gegen = gegenrichtung(art)
    arten = list(ARTEN)
    if gegen == art:
        return (a, art, b) if a < b else (b, art, a)
    return (a, art, b) if arten.index(art) < arten.index(gegen) else (b, gegen, a)
