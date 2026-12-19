"""Arten von Beziehungen. `a ist <art> von b`.

Je Paar wird genau eine Richtung gespeichert, die andere ergibt sich daraus.
"""

# art: (Gegenrichtung, Bezeichnung, männlich, weiblich)
ARTEN = {
    "elternteil": ("kind", "Elternteil", "Vater", "Mutter"),
    "kind": ("elternteil", "Kind", "Sohn", "Tochter"),
    "geschwister": ("geschwister", "Geschwister", "Bruder", "Schwester"),
    "grosselternteil": ("enkelkind", "Großelternteil", "Großvater", "Großmutter"),
    "enkelkind": ("grosselternteil", "Enkelkind", "Enkel", "Enkelin"),
    "onkel_tante": ("neffe_nichte", "Onkel oder Tante", "Onkel", "Tante"),
    "neffe_nichte": ("onkel_tante", "Neffe oder Nichte", "Neffe", "Nichte"),
    "cousin": ("cousin", "Cousin oder Cousine", "Cousin", "Cousine"),
    "stiefelternteil": ("stiefkind", "Stiefelternteil", "Stiefvater", "Stiefmutter"),
    "stiefkind": ("stiefelternteil", "Stiefkind", "Stiefsohn", "Stieftochter"),
    "pate": ("patenkind", "Pate oder Patin", "Pate", "Patin"),
    "patenkind": ("pate", "Patenkind", "Patensohn", "Patentochter"),
    "verheiratet": ("verheiratet", "Verheiratet", "Ehemann", "Ehefrau"),
    "partner": ("partner", "In Partnerschaft", "Partner", "Partnerin"),
    "date": ("date", "Date", "Date", "Date"),
    "liebhaber": ("liebhaber", "Liebschaft", "Liebhaber", "Liebhaberin"),
    "verliebt_in": ("geliebt_von", "Verliebt", "Verliebt", "Verliebt"),
    "geliebt_von": ("verliebt_in", "Schwarm", "Schwarm", "Schwarm"),
    "ex": ("ex", "Frühere Beziehung", "Ex-Partner", "Ex-Partnerin"),
    "freund": ("freund", "Befreundet", "Freund", "Freundin"),
    "bester_freund": ("bester_freund", "Eng befreundet", "Bester Freund", "Beste Freundin"),
    "kollege": ("kollege", "Aus der Arbeit", "Kollege", "Kollegin"),
    "vorgesetzt": ("unterstellt", "Vorgesetzt", "Chef", "Chefin"),
    "unterstellt": ("vorgesetzt", "Unterstellt", "Mitarbeiter", "Mitarbeiterin"),
    "mentor": ("mentee", "Mentor oder Mentorin", "Mentor", "Mentorin"),
    "mentee": ("mentor", "Mentee", "Mentee", "Mentee"),
}


def bezeichnung(art: str, geschlecht: str = "") -> str:
    _, neutral, m, w = ARTEN[art]
    return {"m": m, "w": w}.get(geschlecht, neutral)


def gegenrichtung(art: str) -> str:
    return ARTEN[art][0]


def normalform(a: str, art: str, b: str) -> tuple[str, str, str]:
    """Dieselbe Beziehung ergibt immer dieselbe Schreibweise, egal von welcher Seite."""
    gegen = gegenrichtung(art)
    arten = list(ARTEN)
    if gegen == art:
        return (a, art, b) if a < b else (b, art, a)
    return (a, art, b) if arten.index(art) < arten.index(gegen) else (b, gegen, a)
