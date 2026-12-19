"""Lesen und Ändern von vCards. Was hier niemand kennt, bleibt unangetastet."""

import re
from datetime import date

import vobject
from vobject.vcard import Address, Name

EINFACH = {"spitzname": "nickname", "beruf": "title", "firma": "org"}
NAMEN = {"vorname": "given", "zweiter_vorname": "additional", "nachname": "family"}
LISTEN = {"telefone": "tel", "emails": "email", "adressen": "adr"}
ADRESSE = {"strasse": "street", "plz": "code", "ort": "city", "region": "region", "land": "country"}
FELDER = {*EINFACH, *NAMEN, *LISTEN, "geburtstag"}

TYP_ZU_LABEL = {"cell": "Mobil", "mobile": "Mobil", "fax": "Fax", "home": "Privat", "work": "Arbeit"}
LABEL_ZU_TYP = {"Mobil": "CELL", "Fax": "FAX", "Privat": "HOME", "Arbeit": "WORK"}

BILDARTEN = {b"\x89PNG": "image/png", b"\xff\xd8\xff": "image/jpeg", b"GIF8": "image/gif"}


class Ungueltig(ValueError):
    """Eine Angabe passt nicht. Die Meldung ist für Menschen gedacht."""


def lesen(text: str):
    return vobject.readOne(text)


# --- Lesen ----------------------------------------------------------------


def _text(wert) -> str:
    if isinstance(wert, (list, tuple)):
        return " ".join(t for t in map(_text, wert) if t)
    return str(wert or "").strip()


def geburtstag(karte) -> str | None:
    """`JJJJ-MM-TT`, ohne bekanntes Jahr `--MM-TT`. Unlesbares ergibt None."""
    zeile = getattr(karte, "bday", None)
    if zeile is None:
        return None
    treffer = re.match(r"(\d{4}|--)-?(\d{2})-?(\d{2})(?:T.*)?$", str(zeile.value).strip())
    if not treffer:
        return None
    jahr, monat, tag = treffer.groups()
    # Apple schreibt 1604 und einen eigenen Parameter, wenn das Jahr fehlt.
    if jahr == "1604" or jahr in zeile.params.get("X-APPLE-OMIT-YEAR", []):
        jahr = "--"
    if not (1 <= int(monat) <= 12 and 1 <= int(tag) <= 31):
        return None
    return f"--{monat}-{tag}" if jahr == "--" else f"{jahr}-{monat}-{tag}"


def anzeigename(karte) -> str:
    name = getattr(karte, "fn", None)
    return (name.value.strip() if name else "") or "Ohne Namen"


def _labelzeile(karte, zeile):
    if zeile.group:
        for label in karte.contents.get("x-ablabel", []):
            if (label.group or "").lower() == zeile.group.lower():
                return label
    return None


def _label(karte, zeile) -> str:
    eigenes = _labelzeile(karte, zeile)
    if eigenes is not None:
        apple = re.fullmatch(r"_\$!<(.*)>!\$_", eigenes.value)
        name = apple[1] if apple else eigenes.value
        return TYP_ZU_LABEL.get(name.lower(), name) if apple else name
    typen = {t.lower() for wert in zeile.params.get("TYPE", []) for t in wert.split(",")}
    return next((label for typ, label in TYP_ZU_LABEL.items() if typ in typen), "")


def _wert(zeile):
    if zeile.name == "ADR":
        return {feld: _text(getattr(zeile.value, teil)) for feld, teil in ADRESSE.items()}
    return _text(zeile.value)


def als_dict(karte) -> dict:
    def eintraege(art):
        return [(_wert(z), _label(karte, z)) for z in karte.contents.get(art, [])]

    name = getattr(karte, "n", None)
    ergebnis = {"uid": karte.uid.value, "name": anzeigename(karte)}
    ergebnis |= {feld: _text(getattr(name.value, teil)) if name else "" for feld, teil in NAMEN.items()}
    for feld, art in EINFACH.items():
        zeile = getattr(karte, art, None)
        ergebnis[feld] = _text(zeile.value) if zeile else ""
    ergebnis["geburtstag"] = geburtstag(karte) or ""
    ergebnis["telefone"] = [{"wert": w, "label": label} for w, label in eintraege("tel")]
    ergebnis["emails"] = [{"wert": w, "label": label} for w, label in eintraege("email")]
    ergebnis["adressen"] = [{**w, "label": label} for w, label in eintraege("adr")]
    ergebnis["foto"] = bool(foto(karte))
    return ergebnis


def foto(karte) -> bytes | None:
    """Nur eingebettete Bilder. Verweise auf fremde Server werden nicht geladen."""
    zeile = getattr(karte, "photo", None)
    return zeile.value if zeile is not None and isinstance(zeile.value, bytes) else None


def bildart(bild: bytes) -> str | None:
    """Am Inhalt erkannt, nicht an der Angabe in der vCard."""
    return next((art for anfang, art in BILDARTEN.items() if bild.startswith(anfang)), None)


# --- Ändern ---------------------------------------------------------------


def foto_setzen(text: str, bild: bytes) -> str:
    karte = lesen(text)
    karte.contents.pop("photo", None)
    zeile = karte.add("photo")
    zeile.value = bild
    zeile.encoding_param = "b"
    zeile.type_param = bildart(bild).removeprefix("image/").upper()
    return karte.serialize()


def anwenden(text: str | None, felder: dict) -> str:
    """Setzt nur die genannten Felder. Listen ersetzen den bisherigen Inhalt des Feldes."""
    felder = dict(felder)
    if text is None:
        karte = vobject.vCard()
        karte.add("uid").value = felder.pop("uid")
        karte.add("n").value = Name()
        karte.add("fn").value = ""
    else:
        karte = lesen(text)
    if unbekannt := felder.keys() - FELDER:
        raise Ungueltig(f"Unbekannte Felder: {', '.join(sorted(unbekannt))}")

    for feld in EINFACH.keys() & felder.keys():
        _setzen(karte, EINFACH[feld], _zeile(feld, felder[feld]))
    if "geburtstag" in felder:
        _geburtstag_setzen(karte, _zeile("geburtstag", felder["geburtstag"]))
    for feld in LISTEN.keys() & felder.keys():
        _liste_setzen(karte, feld, felder[feld])
    if {*NAMEN, "firma"} & felder.keys():
        _name_setzen(karte, {f: _zeile(f, felder[f]) for f in NAMEN.keys() & felder.keys()})
    return karte.serialize()


def _zeile(feld: str, wert) -> str:
    wert = str(wert or "").strip()
    if any(ord(z) < 32 or ord(z) == 127 for z in wert):
        raise Ungueltig(f"{feld}: Zeilenumbrüche und Steuerzeichen sind nicht erlaubt.")
    return wert


def _setzen(karte, art: str, wert: str) -> None:
    if _text(getattr(getattr(karte, art, None), "value", "")) == wert:
        return
    if not wert:
        karte.contents.pop(art, None)
        return
    zeile = getattr(karte, art, None) or karte.add(art)
    zeile.value = [wert] if art == "org" else wert


def _name_setzen(karte, teile: dict) -> None:
    vorher = als_dict(karte)
    nachher = {f: teile.get(f, vorher[f]) for f in NAMEN}
    anzeige = " ".join(t for t in nachher.values() if t) or vorher["firma"]
    if not anzeige:
        raise Ungueltig("Ein Kontakt braucht einen Namen oder eine Firma.")
    if all(nachher[f] == vorher[f] for f in NAMEN) and vorher["name"] != "Ohne Namen":
        return
    if not hasattr(karte, "n"):
        karte.add("n").value = Name()
    for feld, teil in NAMEN.items():
        setattr(karte.n.value, teil, nachher[feld])
    (getattr(karte, "fn", None) or karte.add("fn")).value = anzeige


def _geburtstag_setzen(karte, wert: str) -> None:
    if wert == (geburtstag(karte) or ""):
        return
    treffer = re.fullmatch(r"(\d{4}|-)-(\d{2})-(\d{2})", wert)
    if wert:
        try:
            jahr, monat, tag = treffer.groups()
            # 2000 ist ein Schaltjahr, damit gilt auch der 29. Februar ohne Jahr.
            date(2000 if jahr == "-" else int(jahr), int(monat), int(tag))
        except (AttributeError, ValueError):
            raise Ungueltig("geburtstag: Erwartet wird JJJJ-MM-TT, ohne Jahr --MM-TT.") from None
    karte.contents.pop("bday", None)
    if not wert:
        return
    zeile = karte.add("bday")
    if jahr == "-":
        zeile.value = f"1604-{monat}-{tag}"
        zeile.params["X-APPLE-OMIT-YEAR"] = ["1604"]
    else:
        zeile.value = wert


def _liste_setzen(karte, feld: str, eintraege) -> None:
    art = LISTEN[feld]
    uebrig = list(karte.contents.get(art, []))
    neu = []
    for eintrag in eintraege:
        wert, label = _eintrag(feld, eintrag)
        zeile = next((z for z in uebrig if _wert(z) == wert), None)
        if zeile is not None:
            uebrig.remove(zeile)
        else:
            zeile = karte.add(art)
            zeile.value = Address(**{ADRESSE[f]: w for f, w in wert.items()}) if art == "adr" else wert
        if _label(karte, zeile) != label:
            _label_setzen(karte, zeile, label)
        neu.append(zeile)
    for zeile in uebrig:
        _label_entfernen(karte, zeile)
    if neu:
        karte.contents[art] = neu
    else:
        karte.contents.pop(art, None)


def _eintrag(feld: str, eintrag: dict):
    erlaubt = {"label", *(ADRESSE if feld == "adressen" else ("wert",))}
    if not isinstance(eintrag, dict) or eintrag.keys() - erlaubt:
        raise Ungueltig(f"{feld}: Erlaubt sind nur {', '.join(sorted(erlaubt))}.")
    teile = {k: _zeile(feld, eintrag.get(k)) for k in erlaubt}
    label = teile.pop("label")
    if not any(teile.values()):
        raise Ungueltig(f"{feld}: Ein Eintrag ist leer.")
    return ({f: teile[f] for f in ADRESSE} if feld == "adressen" else teile["wert"]), label


def _label_entfernen(karte, zeile) -> None:
    eigenes = _labelzeile(karte, zeile)
    if eigenes is not None:
        karte.contents["x-ablabel"].remove(eigenes)
        if not karte.contents["x-ablabel"]:
            del karte.contents["x-ablabel"]


def _label_setzen(karte, zeile, label: str) -> None:
    _label_entfernen(karte, zeile)
    rest = [
        t for wert in zeile.params.get("TYPE", []) for t in wert.split(",") if t.lower() not in TYP_ZU_LABEL
    ]
    if label in LABEL_ZU_TYP:
        rest.append(LABEL_ZU_TYP[label])
    elif label:
        if not zeile.group:
            belegt = {(z.group or "").lower() for zeilen in karte.contents.values() for z in zeilen}
            zeile.group = next(g for n in range(1, 10_000) if (g := f"item{n}") not in belegt)
        eigenes = karte.add("x-ablabel")
        eigenes.group, eigenes.value = zeile.group, label
    if rest:
        zeile.params["TYPE"] = rest
    else:
        zeile.params.pop("TYPE", None)
