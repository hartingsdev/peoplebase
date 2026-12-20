"""Lesen und Ändern von vCards. Was hier niemand kennt, bleibt unangetastet."""

import logging
import re
from datetime import date

import vobject
from vobject.vcard import Address, Name, VCardBehavior, VCardTextBehavior

OHNE_NAMEN = "Ohne Namen"
EINFACH = {"spitzname": "nickname", "beruf": "title", "firma": "org"}
NAMEN = {"vorname": "given", "zweiter_vorname": "additional", "nachname": "family"}
LISTEN = {"telefone": "tel", "emails": "email", "adressen": "adr"}
ADRESSE = {
    "postfach": "box",
    "zusatz": "extended",
    "strasse": "street",
    "plz": "code",
    "ort": "city",
    "region": "region",
    "land": "country",
}
FELDER = {*EINFACH, *NAMEN, *LISTEN, "geburtstag", "notiz", "kreise", "kontaktwege"}

TYP_ZU_LABEL = {"cell": "Mobil", "mobile": "Mobil", "fax": "Fax", "home": "Privat", "work": "Arbeit"}
LABEL_ZU_TYP = {"Mobil": "CELL", "Fax": "FAX", "Privat": "HOME", "Arbeit": "WORK"}

BILDARTEN = {b"\x89PNG": "image/png", b"\xff\xd8\xff": "image/jpeg", b"GIF8": "image/gif"}


JAHRE = range(1800, 2201)
# XML kennt diese Zeichen nicht. Eines davon macht die Antwort an ein Gerät unlesbar.
UNZULAESSIG = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")

log = logging.getLogger(__name__)


class Ungueltig(ValueError):
    """Eine Angabe passt nicht. Die Meldung ist für Menschen gedacht."""


class _Unangetastet(VCardTextBehavior):
    """Lässt Felder mit eigenem Aufbau, wie sie sind. vobject würde ihre Trennzeichen maskieren."""

    @classmethod
    def decode(cls, zeile):
        eigen = zeile.name.startswith("X-") and zeile.name != "X-ABLABEL"
        if (eigen or zeile.name in ("URL", "CATEGORIES", "IMPP")) and "\n" not in zeile.value:
            return  # bleibt als kodiert markiert und wird so wieder ausgegeben
        super().decode(zeile)


VCardBehavior.defaultBehavior = _Unangetastet


def lesen(text: str):
    return vobject.readOne(text)


def bereinigt(text: str, uid: str) -> str:
    """Ergänzt fehlende Pflichtangaben und entfernt unzulässige Zeichen. Sonst bleibt der Text gleich."""
    try:
        karte = lesen(text)
        vorher = karte.serialize(validate=False)
    except Exception:  # noqa: BLE001 - vobject wirft je nach Fehler Verschiedenes
        return text  # Radicale lehnt Unlesbares selbst ab.
    if not _text(getattr(getattr(karte, "uid", None), "value", "")):
        karte.contents.pop("uid", None)
        karte.add("uid").value = uid
    if anzeigename(karte) == OHNE_NAMEN:
        karte.contents.pop("fn", None)
        karte.add("fn").value = (
            _voller_name(karte) or _text(getattr(getattr(karte, "org", None), "value", "")) or OHNE_NAMEN
        )
    nachher = UNZULAESSIG.sub("", karte.serialize())
    return text if nachher == vorher else nachher


# --- Lesen ----------------------------------------------------------------


def _text(wert) -> str:
    if isinstance(wert, bytes):
        wert = wert.decode(errors="replace")
    if isinstance(wert, (list, tuple)):
        return " ".join(t for t in map(_text, wert) if t)
    return UNZULAESSIG.sub("", str(wert or "")).strip()


def geburtstag(karte) -> str | None:
    """`JJJJ-MM-TT`, ohne bekanntes Jahr `--MM-TT`. Unlesbares ergibt None."""
    zeile = getattr(karte, "bday", None)
    if zeile is None:
        return None
    treffer = re.match(r"(\d{4}|--)-?(\d{2})-?(\d{2})(?:T.*)?$", _text(zeile.value))
    if not treffer:
        return None
    jahr, monat, tag = treffer.groups()
    # Apple schreibt 1604 und einen eigenen Parameter, wenn das Jahr fehlt.
    # Andere Programme nehmen dafür Jahre wie 0001.
    if jahr != "--" and (int(jahr) not in JAHRE or jahr in zeile.params.get("X-APPLE-OMIT-YEAR", [])):
        jahr = "--"
    try:
        date(2000 if jahr == "--" else int(jahr), int(monat), int(tag))
    except ValueError:
        return None
    return f"--{monat}-{tag}" if jahr == "--" else f"{jahr}-{monat}-{tag}"


def anzeigename(karte) -> str:
    return _text(getattr(getattr(karte, "fn", None), "value", "")) or OHNE_NAMEN


def _voller_name(karte) -> str:
    name = getattr(getattr(karte, "n", None), "value", None)
    teile = ("prefix", "given", "additional", "family", "suffix")
    return " ".join(t for t in (_text(getattr(name, teil, "")) for teil in teile) if t)


def _labelzeile(karte, zeile):
    if zeile.group:
        for label in karte.contents.get("x-ablabel", []):
            if (label.group or "").lower() == zeile.group.lower():
                return label
    return None


def _label(karte, zeile) -> str:
    eigenes = _labelzeile(karte, zeile)
    if eigenes is not None:
        wert = _text(eigenes.value)
        apple = re.fullmatch(r"_\$!<(.*)>!\$_", wert)
        name = apple[1] if apple else wert
        return TYP_ZU_LABEL.get(name.lower(), name) if apple else name
    typen = {t.lower() for wert in zeile.params.get("TYPE", []) for t in wert.split(",")}
    return next((label for typ, label in TYP_ZU_LABEL.items() if typ in typen), "")


def _wert(zeile):
    if zeile.name == "ADR":
        return {feld: _text(getattr(zeile.value, teil)) for feld, teil in ADRESSE.items()}
    return _text(zeile.value)


def _notiz(karte) -> str:
    texte = (_text(z.value).replace("\r\n", "\n") for z in karte.contents.get("note", []))
    return "\n".join(t for t in texte if t)


def _kreise(karte) -> list[str]:
    """Die Kategorien der vCard, jede einmal."""
    werte = (
        z.value if isinstance(z.value, list) else [z.value] for z in karte.contents.get("categories", [])
    )
    return list(dict.fromkeys(name for liste in werte for w in liste if (name := _text(w))))


def _kontaktweg(karte, zeile) -> dict:
    wert, label = _text(zeile.value), _label(karte, zeile)
    if zeile.name == "IMPP":
        schema, _, rest = wert.partition(":")
        wert = rest or wert
        label = next(iter(zeile.params.get("X-SERVICE-TYPE", [])), "") or label or schema.capitalize()
    return {"wert": wert, "label": label}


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
    ergebnis["notiz"] = _notiz(karte)
    ergebnis["kreise"] = _kreise(karte)
    wege = karte.contents.get("url", []) + karte.contents.get("impp", [])
    ergebnis["kontaktwege"] = [weg for z in wege if (weg := _kontaktweg(karte, z))["wert"]]
    ergebnis["telefone"] = [{"wert": w, "label": label} for w, label in eintraege("tel")]
    ergebnis["emails"] = [{"wert": w, "label": label} for w, label in eintraege("email")]
    ergebnis["adressen"] = [{**w, "label": label} for w, label in eintraege("adr")]
    ergebnis["foto"] = bool(foto(karte))
    return ergebnis


def als_dict_sicher(text: str, uid: str) -> dict:
    """Wie als_dict. Eine unlesbare Karte wird gemeldet und reißt die anderen nicht mit."""
    try:
        return als_dict(lesen(text))
    except Exception:
        log.exception("Der Kontakt %s ist nicht lesbar", uid)
        karte = vobject.vCard()
        karte.add("uid").value = uid
        karte.add("fn").value = "Nicht lesbarer Kontakt"
        return als_dict(karte)


def foto(karte) -> bytes | None:
    """Nur eingebettete Bilder. Verweise auf fremde Server werden nicht geladen."""
    zeile = getattr(karte, "photo", None)
    return zeile.value if zeile is not None and isinstance(zeile.value, bytes) else None


def bildart(bild: bytes) -> str | None:
    """Am Inhalt erkannt, nicht an der Angabe in der vCard."""
    return next((art for anfang, art in BILDARTEN.items() if bild.startswith(anfang)), None)


# --- Ändern ---------------------------------------------------------------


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

    alte_firma = als_dict(karte)["firma"]
    for feld in EINFACH.keys() & felder.keys():
        _setzen(karte, EINFACH[feld], pruefen(feld, felder[feld]))
    if "notiz" in felder and (notiz := pruefen("notiz", felder["notiz"], mehrzeilig=True)) != _notiz(karte):
        karte.contents.pop("note", None)
        if notiz:
            karte.add("note").value = notiz
    if "kontaktwege" in felder:
        _kontaktwege_setzen(karte, felder["kontaktwege"])
    if "kreise" in felder:
        _kreise_setzen(karte, felder["kreise"])
    if "geburtstag" in felder:
        _geburtstag_setzen(karte, pruefen("geburtstag", felder["geburtstag"]))
    for feld in LISTEN.keys() & felder.keys():
        _liste_setzen(karte, feld, felder[feld])
    if {*NAMEN, "firma"} & felder.keys():
        _name_setzen(karte, {f: pruefen(f, felder[f]) for f in NAMEN.keys() & felder.keys()}, alte_firma)
    return karte.serialize()


def foto_setzen(text: str, bild: bytes | None) -> str:
    """`bild` ist ein JPEG, None entfernt das Foto."""
    karte = lesen(text)
    karte.contents.pop("photo", None)
    if bild:
        zeile = karte.add("photo")
        zeile.value = bild
        zeile.encoding_param = "b"
        zeile.type_param = "JPEG"
    return karte.serialize()


def pruefen(feld: str, wert, mehrzeilig: bool = False) -> str:
    wert = str(wert or "").replace("\r\n", "\n").strip()
    if mehrzeilig:
        if UNZULAESSIG.search(wert):
            raise Ungueltig(f"{feld}: Steuerzeichen sind nicht erlaubt.")
    elif UNZULAESSIG.search(wert) or any(ord(z) < 32 or ord(z) == 127 for z in wert):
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


def _name_setzen(karte, teile: dict, alte_firma: str) -> None:
    vorher = als_dict(karte)
    nachher = {f: teile.get(f, vorher[f]) for f in NAMEN}
    neuer_name = any(nachher[f] != vorher[f] for f in NAMEN)
    hiess_wie_firma = vorher["name"] in (OHNE_NAMEN, alte_firma) and not any(nachher.values())
    if not neuer_name and not hiess_wie_firma and vorher["name"] != OHNE_NAMEN:
        return
    if not any(nachher.values()) and not vorher["firma"]:
        raise Ungueltig("Ein Kontakt braucht einen Namen oder eine Firma.")
    if not hasattr(karte, "n"):
        karte.add("n").value = Name()
    for feld, teil in NAMEN.items():
        setattr(karte.n.value, teil, nachher[feld])
    karte.contents.pop("sort-string", None)  # eM Client bildet ihn neu
    anzeige = _voller_name(karte) if any(nachher.values()) else vorher["firma"]
    (getattr(karte, "fn", None) or karte.add("fn")).value = anzeige


def _kontaktwege_setzen(karte, wege) -> None:
    """Webadressen werden zu URL, alles andere zu IMPP mit dem Namen des Dienstes."""
    uebrig = karte.contents.pop("url", []) + karte.contents.pop("impp", [])
    for eintrag in wege:
        wert, label = _eintrag("kontaktwege", eintrag)
        zeile = next((z for z in uebrig if _kontaktweg(karte, z) == {"wert": wert, "label": label}), None)
        if zeile is not None:
            uebrig.remove(zeile)
            karte.contents.setdefault(zeile.name.lower(), []).append(zeile)
            continue
        if re.fullmatch(r"[^\s@:/]+\.[a-zA-Z]{2,}(/\S*)?", wert):
            wert = "https://" + wert
        ist_adresse = re.match(r"https?://\S+$", wert)
        if not ist_adresse and not re.fullmatch(r"[^\";:,]+", label):
            raise Ungueltig("Kontaktweg: Schreib unter „Art“ den Namen des Dienstes, zum Beispiel Signal.")
        zeile = karte.add("url" if ist_adresse else "impp")
        zeile.encoded = True  # wird unverändert ausgegeben
        if ist_adresse:
            zeile.value = wert
            _label_setzen(karte, zeile, label)
        else:
            zeile.value = f"{re.sub('[^a-z0-9]', '', label.lower()) or 'x'}:{wert}"
            zeile.params["X-SERVICE-TYPE"] = [label]
    for zeile in uebrig:
        _label_entfernen(karte, zeile)


def _kreise_setzen(karte, kreise) -> None:
    neu = list(dict.fromkeys(k for k in (pruefen("kreise", k) for k in kreise) if k))
    if neu == _kreise(karte):
        return
    karte.contents.pop("categories", None)
    if neu:
        karte.add("categories").value = neu


def _geburtstag_setzen(karte, wert: str) -> None:
    if wert == (geburtstag(karte) or ""):
        return
    treffer = re.fullmatch(r"(\d{4}|-)-(\d{2})-(\d{2})", wert)
    if wert:
        try:
            jahr, monat, tag = treffer.groups()
            # 2000 ist ein Schaltjahr, damit gilt auch der 29. Februar ohne Jahr.
            date(2000 if jahr == "-" else int(jahr), int(monat), int(tag))
            if jahr != "-" and int(jahr) not in JAHRE:
                raise ValueError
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
    teile = {k: pruefen(feld, eintrag.get(k), k == "strasse") for k in erlaubt}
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
