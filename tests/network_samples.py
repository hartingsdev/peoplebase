"""Erfundene Netze für Tests und Bildschirmfotos: (Personen, Beziehungen), Beziehung wie `a ist art von b`."""

# Vorname: (Nachname, Geschlecht, Kreis)
FAMILIEN = {
    **dict.fromkeys(("Walter", "Klaus", "Paul"), ("Berger", "m", "Familie")),
    **dict.fromkeys(("Hilde", "Sabine", "Monika", "Nina"), ("Berger", "w", "Familie")),
    **dict.fromkeys(("Ernst", "Martin", "Jan", "Tim", "Emil"), ("Sommer", "m", "Familie")),
    **dict.fromkeys(("Ruth", "Petra", "Lea", "Ida"), ("Sommer", "w", "Familie")),
    "Ute": ("Krüger", "w", "Familie"),
    "Frank": ("Krüger", "m", "Familie"),
    "Mia": ("Krüger", "w", "Familie"),
    "Yusuf": ("Demir", "m", "Familie"),
    "Elif": ("Demir", "w", "Familie"),
    "Sara": ("Demir", "w", "Familie"),
    "Cem": ("Beispiel", "m", "Freunde"),
    "Oskar": ("Reuter", "m", "Freunde"),
    "Greta": ("Voss", "w", "Chor"),
    "Marek": ("Novák", "m", "Arbeit"),
    "Özlem": ("Aydın", "", "Arbeit"),
}


def _paar(a, b, *kinder):
    return [(a, "verheiratet", b)] + [(p, "elternteil", k) for k in kinder for p in (a, b)]


BEZIEHUNGEN = [
    *_paar("Walter", "Hilde", "Petra", "Klaus", "Sabine"),
    *_paar("Ernst", "Ruth", "Martin", "Ute"),
    *_paar("Petra", "Martin", "Jan", "Lea", "Tim"),
    *_paar("Klaus", "Monika", "Nina", "Paul"),
    *_paar("Ute", "Frank", "Mia"),
    *_paar("Yusuf", "Elif", "Sara"),
    *_paar("Jan", "Sara", "Emil", "Ida"),
    ("Jan", "geschwister", "Lea"),
    ("Lea", "geschwister", "Tim"),
    ("Nina", "geschwister", "Paul"),
    ("Petra", "geschwister", "Klaus"),
    ("Walter", "grosselternteil", "Jan"),
    ("Hilde", "grosselternteil", "Lea"),
    ("Klaus", "onkel_tante", "Jan"),
    ("Nina", "cousin", "Lea"),
    ("Cem", "bester_freund", "Jan"),
    ("Greta", "freund", "Lea"),
    ("Oskar", "freund", "Cem"),
    ("Marek", "vorgesetzt", "Jan"),
    ("Özlem", "kollege", "Jan"),
]
ALLEIN = "Lena Tom Fatima Dora Henrik Aylin Moritz Svenja Pavel Judith Rafael Maximiliane".split()

NABE = [
    ("Nabe", art, f"P{n}")
    for n, art in enumerate(
        "kind kind elternteil elternteil geschwister geschwister verheiratet enkelkind neffe_nichte cousin"
        " freund freund bester_freund kollege unterstellt".split()
    )
]


def viele(anzahl):
    """Lauter kleine Familien über drei Generationen, jede mit einer befreundeten Familie."""
    namen, kanten = [f"V{n}" for n in range(anzahl)], []
    for n in range(0, anzahl - 9, 10):
        o, p, e, f, k, l, m, x, y, z = namen[n : n + 10]
        kanten += [*_paar(o, p, e, x), *_paar(e, f, k, l, m), (y, "freund", k), (z, "kollege", e)]
        if n:
            kanten.append((z, "freund", namen[n - 2]))
    return namen, kanten


def als_daten(kanten, namen=()):
    """Wie die Seite sie bekommt: Knoten mit Kennung, Kanten mit Plätzen."""
    alle = sorted({*namen, *(p for a, _, b in kanten for p in (a, b))})
    platz = {name: n for n, name in enumerate(alle)}
    return {
        "knoten": [{"kennung": n} for n in alle],
        "kanten": [{"a": platz[a], "b": platz[b], "art": art} for a, art, b in kanten],
    }


def anlegen(verwaltung, personen=FAMILIEN, kanten=BEZIEHUNGEN, allein=ALLEIN):
    uid = {}
    for name in dict.fromkeys([*personen, *(p for a, _, b in kanten for p in (a, b)), *allein]):
        nachname, geschlecht, kreis = personen.get(name, ("Muster", "", "Freunde"))
        felder = {"vorname": name, "nachname": nachname, "geschlecht": geschlecht, "kreise": [kreis]}
        uid[name] = verwaltung.anlegen(felder, "Beispiel")
    for a, art, b in kanten:
        verwaltung.beziehung_setzen(uid[a], art, uid[b], "Beispiel")
    return uid
