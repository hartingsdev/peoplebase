"""Übersetzt zwischen einem Kontakt und dem Bearbeiten-Formular."""

from itertools import zip_longest

from .daten import als_text
from .eintraege import ARTEN
from .sprache import t
from .vcard import Ungueltig

TEXTE = (
    "vorname",
    "zweiter_vorname",
    "nachname",
    "spitzname",
    "firma",
    "beruf",
    "kennengelernt",
    "kennengelernt_ort",
    "kennengelernt_ueber",
    "essen",
    "notiz",
    "geschlecht",
)
DATEN = ("kennengelernt_am", "todestag")
ADRESSTEILE = ("strasse", "zusatz", "postfach", "plz", "ort", "region", "land", "label")


def aus_kontakt(k: dict) -> dict:
    """Die Werte, mit denen das Formular vorbelegt wird."""
    jahr, monat, tag = "", "", ""
    if k["geburtstag"]:
        jahr, monat, tag = k["geburtstag"][:-6].strip("-"), k["geburtstag"][-5:-3], k["geburtstag"][-2:]
    return {
        **{f: k[f] for f in TEXTE},
        **{f: als_text(k[f]) for f in DATEN},
        "tag": tag.lstrip("0"),
        "monat": monat.lstrip("0"),
        "jahr": jahr,
        "verstorben": k["verstorben"],
        "telefone": k["telefone"],
        "emails": k["emails"],
        "adressen": k["adressen"],
        "kreise": k["kreise"],
        "kontaktwege": k["kontaktwege"],
    }


LEER = aus_kontakt(
    {**dict.fromkeys((*TEXTE, *DATEN), ""), "geburtstag": "", "verstorben": False}
    | {"telefone": [], "emails": [], "adressen": [], "kreise": [], "kontaktwege": []}
)


def aus_formular(f) -> dict:
    """Die Eingabe, wie sie ist. So lässt sie sich bei einem Fehler unverändert wieder anzeigen."""

    def zeilen(art: str, teile: tuple) -> list[dict]:
        spalten = [[w.strip() for w in f.getlist(f"{art}_{teil}")] for teil in teile]
        alle = [dict(zip(teile, werte, strict=True)) for werte in zip_longest(*spalten, fillvalue="")]
        # Ein Label allein ist noch kein Eintrag.
        return [z for z in alle if any(w for teil, w in z.items() if teil != "label")]

    adressen = zeilen("adresse", ADRESSTEILE)
    for a in adressen:
        a["strasse"] = a["strasse"].replace("\r\n", "\n")
    return {
        **{x: f.get(x, "").replace("\r\n", "\n").strip() for x in (*TEXTE, *DATEN, "tag", "monat", "jahr")},
        "verstorben": f.get("verstorben") == "ja",
        "telefone": zeilen("telefon", ("wert", "label")),
        "emails": zeilen("email", ("wert", "label")),
        "adressen": adressen,
        "kontaktwege": zeilen("kontaktweg", ("wert", "label")),
        "kreise": [w for w in (*f.getlist("kreise"), f.get("kreis_neu", "").strip()) if w],
    }


def felder(eingabe: dict) -> dict:
    """Die Eingabe als Felder für die Verwaltung."""
    rest = {f: w for f, w in eingabe.items() if f not in ("tag", "monat", "jahr")}
    return {**rest, "geburtstag": _geburtstag(eingabe["tag"], eingabe["monat"], eingabe["jahr"])}


def eintrag(f) -> tuple[str, dict, int | None]:
    """Art, Angaben und Nummer eines Eintrags aus seinem Formular."""
    art, nummer = f.get("art", ""), f.get("nummer", "")
    if art not in ARTEN:
        raise Ungueltig(t("That type of entry doesn’t exist."))
    angaben = {feld: f.get(feld, "") for feld in ARTEN[art].felder}
    if "erledigt" in angaben:
        angaben["erledigt"] = angaben["erledigt"] == "ja"
    return art, angaben, int(nummer) if nummer else None


def einzeln(k: dict, feld: str, nr: str, wert: str) -> dict:
    """Ein einzelner, direkt auf der Seite geänderter Wert als Feld für die Verwaltung."""
    if feld in ("kennengelernt", "notiz", "essen", "beruf", "firma", "spitzname"):
        return {feld: wert}
    if feld not in ("telefone", "emails") or not nr.isdecimal() or int(nr) > len(k[feld]):
        raise Ungueltig(t("That field can’t be changed here."))
    liste = [dict(e) for e in k[feld]] + [{"wert": "", "label": ""}]
    liste[int(nr)]["wert"] = wert.strip()
    return {feld: [e for e in liste if e["wert"]]}


def _geburtstag(tag: str, monat: str, jahr: str) -> str:
    if not (tag or monat or jahr):
        return ""
    if not (tag.isdecimal() and monat.isdecimal()):
        raise Ungueltig(t("A birthday needs a day and a month. The year is optional."))
    if jahr and not (jahr.isdecimal() and len(jahr) == 4):
        raise Ungueltig(t("The year of birth needs four digits. You can also leave it out."))
    return f"{jahr or '-'}-{int(monat):02}-{int(tag):02}"
