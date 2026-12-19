"""Übernahme aus einer Datenbanksicherung (mysqldump) von Monica 4.1.2.

Der SQL-Export aus Monicas Oberfläche genügt nicht: Ihm fehlen die Labels und der Papierkorb-Vermerk.
"""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

from . import vcard
from .beziehungen import normalform
from .service import Verwaltung

WER = "Monica"
GESCHLECHT = {"M": "m", "F": "w", "O": "d"}
LABELS = {
    "home": "Privat",
    "work": "Arbeit",
    "cell": "Mobil",
    "fax": "Fax",
    "main": "Haupt",
    "other": "Andere",
    "pager": "Pager",
}
BEZIEHUNGEN = {
    "parent": "elternteil",
    "child": "kind",
    "sibling": "geschwister",
    "grandparent": "grosselternteil",
    "grandchild": "enkelkind",
    "uncle": "onkel_tante",
    "nephew": "neffe_nichte",
    "cousin": "cousin",
    "stepparent": "stiefelternteil",
    "stepchild": "stiefkind",
    "godfather": "pate",
    "godson": "patenkind",
    "spouse": "verheiratet",
    "partner": "partner",
    "date": "date",
    "lover": "liebhaber",
    "ex": "ex",
    "ex_husband": "ex",
    "friend": "freund",
    "bestfriend": "bester_freund",
    "colleague": "kollege",
    "boss": "vorgesetzt",
    "subordinate": "unterstellt",
    "mentor": "mentor",
    "protege": "mentee",
}
NICHT_UEBERNOMMEN = (
    "activities calls conversations debts documents entries journal_entries pets tasks tags companies occupations"
).split()
MASKIERT = {"n": "\n", "r": "\r", "t": "\t", "0": "\0", "Z": "\x1a", "b": "\b"}


class NichtUebernehmbar(Exception):
    pass


@dataclass
class Uebernahme:
    karten: dict[str, str] = field(default_factory=dict)
    zusatz: dict[str, dict] = field(default_factory=dict)
    beziehungen: set[tuple[str, str, str]] = field(default_factory=set)
    hinweise: list[str] = field(default_factory=list)

    @property
    def zahlen(self) -> dict[str, int]:
        return _zaehlen([vcard.als_dict(vcard.lesen(t)) for t in self.karten.values()], len(self.beziehungen))


def _zaehlen(kontakte: list[dict], beziehungen: int) -> dict[str, int]:
    return {
        "Kontakte": len(kontakte),
        "Telefonnummern": sum(len(k["telefone"]) for k in kontakte),
        "E-Mails": sum(len(k["emails"]) for k in kontakte),
        "Adressen": sum(len(k["adressen"]) for k in kontakte),
        "Geburtstage": sum(bool(k["geburtstag"]) for k in kontakte),
        "Beziehungen": beziehungen,
        "Fotos": sum(k["foto"] for k in kontakte),
    }


# --- SQL lesen ------------------------------------------------------------

WERT = re.compile(r"\s*(?:(?:_\w+\s*)?'((?:[^'\\]|\\.|'')*)'|([^\s,()']+))\s*([,)])", re.DOTALL)
TABELLE = re.compile(r"^CREATE TABLE `(\w+)` \((.*?)^\)", re.DOTALL | re.MULTILINE)
EINFUEGEN = re.compile(r"^INSERT (?:IGNORE )?INTO `(\w+)`\s*(?:\(([^)]*)\))?\s*VALUES\s*", re.MULTILINE)


def tabellen(sql: str) -> dict[str, list[dict[str, str | None]]]:
    spalten = {name: re.findall(r"^\s*`(\w+)`", rumpf, re.MULTILINE) for name, rumpf in TABELLE.findall(sql)}
    ergebnis = defaultdict(list)
    ab = 0
    while kopf := EINFUEGEN.search(sql, ab):
        name = kopf[1]
        felder = re.findall(r"`(\w+)`", kopf[2]) if kopf[2] else spalten.get(name)
        if not felder:
            raise NichtUebernehmbar(f"Die Spalten der Tabelle {name} stehen nicht in der Sicherung.")
        ab = kopf.end()
        while sql[ab] == "(":
            ab += 1
            zeile = []
            while True:
                treffer = WERT.match(sql, ab)
                if not treffer:
                    raise NichtUebernehmbar(f"Die Tabelle {name} ist nicht lesbar.")
                ab = treffer.end()
                text, roh, ende = treffer.groups()
                zeile.append(_entmaskieren(text) if text is not None else None if roh == "NULL" else roh)
                if ende == ")":
                    break
            if len(zeile) != len(felder):
                raise NichtUebernehmbar(f"Die Tabelle {name} hat eine unvollständige Zeile.")
            ergebnis[name].append(dict(zip(felder, zeile, strict=True)))
            trenner = re.compile(r"\s*,?\s*").match(sql, ab)
            ab = trenner.end()
            if ab >= len(sql):
                break
    return dict(ergebnis)


def _entmaskieren(text: str) -> str:
    return re.sub(r"\\(.)|''", lambda t: MASKIERT.get(t[1], t[1]) if t[1] else "'", text, flags=re.DOTALL)


# --- Umwandeln ------------------------------------------------------------


def einlesen(sql: str, fotos: Path | None) -> Uebernahme:
    t = defaultdict(list, tabellen(sql))
    if not t["contacts"]:
        raise NichtUebernehmbar("Die Datei enthält keine Kontakte.")
    if "deleted_at" not in t["contacts"][0]:
        raise NichtUebernehmbar(
            "Die Datei ist unvollständig: Labels und Papierkorb fehlen."
            " Nötig ist eine Sicherung der Datenbank mit mysqldump, nicht der Export aus der Oberfläche."
        )
    aktiv = {k["id"]: k for k in t["contacts"] if k["deleted_at"] is None}
    doppelt = [u for u, n in Counter(k["uuid"] for k in aktiv.values()).items() if n > 1 or not u]
    if doppelt:
        raise NichtUebernehmbar(f"{len(doppelt)} Kennung(en) fehlen oder sind doppelt vergeben.")

    je_id = {name: {z["id"]: z for z in t[name]} for name in TABELLEN_MIT_ID}
    je_kontakt = {name: _gruppieren(t[name]) for name in TABELLEN_JE_KONTAKT}
    feldlabels = _labels(t, je_id, "contact_field_contact_field_label", "contact_field_id")
    adresslabels = _labels(t, je_id, "address_contact_field_label", "address_id")

    ergebnis = Uebernahme()
    geschaetzt = ohne_foto = 0
    for nummer, k in aktiv.items():
        geburt = je_id["special_dates"].get(k["birthday_special_date_id"])
        notizen = [k["description"], *(n["body"] for n in je_kontakt["notes"][nummer])]
        felder = {
            "vorname": k["first_name"],
            "zweiter_vorname": k["middle_name"],
            "nachname": k["last_name"],
            "spitzname": k["nickname"],
            "beruf": k["job"],
            "firma": k["company"],
            "geburtstag": "",
            "telefone": [],
            "emails": [],
            "adressen": [],
        }
        if geburt and geburt["is_age_based"] == "1":
            # Monica speichert dann den 1. Januar. Als Geburtstag wäre das falsch.
            geschaetzt += 1
            notizen.append(f"Laut Monica etwa {geburt['date'][:4]} geboren")
        elif geburt:
            tag = geburt["date"][:10]
            felder["geburtstag"] = f"--{tag[5:]}" if geburt["is_year_unknown"] == "1" else tag

        for f in je_kontakt["contact_fields"][nummer]:
            art = je_id["contact_field_types"][f["contact_field_type_id"]]
            ziel = {"phone": "telefone", "email": "emails"}.get(art["type"])
            if ziel:
                felder[ziel].append({"wert": f["data"], "label": feldlabels.get(f["id"], "")})
            else:
                notizen.append(f"{art['name']}: {f['data']}")
        for a in je_kontakt["addresses"][nummer]:
            ort = je_id["places"][a["place_id"]]
            felder["adressen"].append(
                {
                    "strasse": _einzeilig(ort["street"]),
                    "plz": ort["postal_code"],
                    "ort": ort["city"],
                    "region": ort["province"],
                    "land": ort["country"],
                    "label": adresslabels.get(a["id"]) or a["name"] or "",
                }
            )

        if k["food_preferences"]:
            notizen.append(f"Essen: {k['food_preferences']}")
        for g in je_kontakt["gifts"][nummer]:
            teile = [g["name"], g["comment"], g["amount"] and f"Preis {g['amount']}", g["url"], g["status"]]
            notizen.append("Geschenk: " + ", ".join(x for x in teile if x))
        for e in je_kontakt["life_events"][nummer]:
            teile = [e["name"], (e["happened_at"] or "")[:10], e["note"]]
            notizen.append("Ereignis: " + ", ".join(x for x in teile if x))
        if gestorben := je_id["special_dates"].get(k["deceased_special_date_id"]):
            notizen.append(f"Verstorben: {gestorben['date'][:10]}")

        text = vcard.anwenden(None, {"uid": k["uuid"], **felder})
        bild = _foto(k, t, je_id, fotos)
        if bild:
            text = vcard.foto_setzen(text, bild)
        elif bild is not None:
            ohne_foto += 1
        ergebnis.karten[k["uuid"]] = text
        ergebnis.zusatz[k["uuid"]] = {
            "kennengelernt": _woher(k, je_id),
            "notiz": "\n".join(n.strip() for n in notizen if n and n.strip()).replace("\r\n", "\n"),
            "geschlecht": GESCHLECHT.get(je_id["genders"].get(k["gender_id"], {}).get("type"), ""),
            "verstorben": k["is_dead"] == "1",
        }

    verwaist = 0
    for r in t["relationships"]:
        if r["contact_is"] not in aktiv or r["of_contact"] not in aktiv:
            verwaist += 1
            continue
        art = je_id["relationship_types"][r["relationship_type_id"]]["name"]
        if art not in BEZIEHUNGEN:
            raise NichtUebernehmbar(f"Unbekannte Beziehungsart: {art}")
        # Monica zeigt auf der Seite von contact_is, was of_contact für diese Person ist.
        person, von = aktiv[r["of_contact"]]["uuid"], aktiv[r["contact_is"]]["uuid"]
        ergebnis.beziehungen.add(normalform(person, BEZIEHUNGEN[art], von))

    papierkorb = len(t["contacts"]) - len(aktiv)
    hinweise = {
        "Nicht übernommen, Kontakte im Papierkorb": papierkorb,
        "Nicht übernommen, Beziehungszeilen zu Kontakten im Papierkorb": verwaist,
        "Als Notiz statt als Geburtstag, aus dem Alter geschätzt": geschaetzt,
        "Kontakte mit Fotos, deren Datei fehlt oder kein PNG/JPEG ist": ohne_foto,
        **{f"Nicht übernommen, Tabelle {n}": len(t[n]) for n in NICHT_UEBERNOMMEN},
    }
    ergebnis.hinweise = [f"{text}: {zahl}" for text, zahl in hinweise.items() if zahl]
    return ergebnis


TABELLEN_MIT_ID = (
    "special_dates contact_field_types contact_field_labels places genders relationship_types photos contacts"
).split()
TABELLEN_JE_KONTAKT = "contact_fields addresses notes gifts life_events".split()


def _gruppieren(zeilen: list[dict]) -> defaultdict:
    gruppen = defaultdict(list)
    for z in zeilen:
        gruppen[z["contact_id"]].append(z)
    return gruppen


def _labels(t, je_id, verbindung: str, spalte: str) -> dict[str, str]:
    ergebnis = {}
    for v in t[verbindung]:
        label = je_id["contact_field_labels"][v["contact_field_label_id"]]
        name = label["label"] or LABELS.get(label["label_i18n"], label["label_i18n"])
        ergebnis[v[spalte]] = ", ".join(x for x in (ergebnis.get(v[spalte]), name) if x)
    return ergebnis


def _einzeilig(text: str | None) -> str:
    return ", ".join(z.strip() for z in (text or "").splitlines() if z.strip())


def _woher(k: dict, je_id: dict) -> str:
    seit = je_id["special_dates"].get(k["first_met_special_date_id"])
    ueber = je_id["contacts"].get(k["first_met_through_contact_id"])
    teile = [
        k["first_met_additional_info"],
        k["first_met_where"] and f"Ort: {k['first_met_where']}",
        seit and f"Seit: {seit['date'][:10]}",
        ueber and "Über: " + " ".join(x for x in (ueber["first_name"], ueber["last_name"]) if x),
    ]
    return "\n".join(x.strip() for x in teile if x).replace("\r\n", "\n")


def _foto(k: dict, t, je_id: dict, ordner: Path | None) -> bytes | None:
    """None: kein Foto vorhanden. Leer: Es gibt eines, aber keine brauchbare Datei."""
    nummern = [
        k["avatar_photo_id"],
        *(z["photo_id"] for z in t["contact_photo"] if z["contact_id"] == k["id"]),
    ]
    foto = next((je_id["photos"][n] for n in nummern if n in je_id["photos"]), None)
    if foto is None:
        return None
    if ordner is None:
        return b""
    datei = (ordner / foto["new_filename"]).resolve()
    if not datei.is_relative_to(ordner.resolve()) or not datei.is_file():
        return b""
    bild = datei.read_bytes()
    return bild if vcard.bildart(bild) else b""


# --- Schreiben ------------------------------------------------------------


def uebernehmen(daten: Uebernahme, verwaltung: Verwaltung) -> dict[str, int]:
    """Schreibt alles und liest es zur Kontrolle wieder ein."""
    dav, store = verwaltung.dav, verwaltung.store
    with dav.sperre:
        if schon_da := dav.karten().keys() & daten.karten.keys():
            raise NichtUebernehmbar(f"{len(schon_da)} dieser Kontakte sind bereits vorhanden.")
        for uid, text in daten.karten.items():
            dav.speichern(uid, text, None, WER)
            store.zusatz_setzen(uid, daten.zusatz[uid], WER)
        for a, art, b in sorted(daten.beziehungen):
            store.beziehung_setzen(a, art, b, WER)

        angekommen = [k for k in verwaltung.liste() if k["uid"] in daten.karten]
        paare = {(b["a"], b["art"], b["b"]) for b in store.beziehungen()} & daten.beziehungen
        ist = _zaehlen(angekommen, len(paare))
    if ist != daten.zahlen:
        raise NichtUebernehmbar(f"Die Zahlen stimmen nicht: erwartet {daten.zahlen}, angekommen {ist}.")
    return ist
