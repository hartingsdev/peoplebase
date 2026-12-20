"""Alle Aktionen der Anwendung. Weboberfläche und KI benutzen dieselben."""

import hashlib
import io
import json
import re
import unicodedata
import uuid
import zipfile
from collections import Counter
from datetime import date, timedelta

from . import beziehungen as bez
from . import eintraege as eintr
from . import vcard
from .daten import als_iso
from .dav import Dav, Konflikt
from .fotos import verkleinern
from .store import LEER, Store, als_json
from .vcard import Ungueltig

BEZEICHNUNGEN = {
    "vorname": "Vorname",
    "zweiter_vorname": "Zweiter Vorname",
    "nachname": "Nachname",
    "spitzname": "Spitzname",
    "firma": "Firma",
    "beruf": "Beruf",
    "geburtstag": "Geburtstag",
    "telefone": "Telefon",
    "emails": "E-Mail",
    "adressen": "Adresse",
    "kontaktwege": "Kontaktwege",
    "kreise": "Kreise",
    "foto": "Foto",
    "kennengelernt": "Woher",
    "kennengelernt_am": "Kennengelernt am",
    "kennengelernt_ort": "Kennengelernt in",
    "kennengelernt_ueber": "Kennengelernt über",
    "essen": "Essen",
    "notiz": "Notiz",
    "geschlecht": "Geschlecht",
    "verstorben": "Verstorben",
    "todestag": "Todestag",
    "uebersprungen": "Nicht ergänzen",
}


# Wer eine dieser Angaben hat, muss nicht mehr ergänzt werden.
ERGAENZT = (
    "kennengelernt",
    "kennengelernt_am",
    "kennengelernt_ort",
    "kennengelernt_ueber",
    "verstorben",
    "uebersprungen",
)
UEBLICHE_KREISE = ("Familie", "Freunde", "Arbeit")


class NichtGefunden(LookupError):
    pass


# Diese Buchstaben zerlegt Unicode nicht in Grundbuchstabe und Zeichen.
GRUNDBUCHSTABEN = str.maketrans(
    {"ł": "l", "ø": "o", "đ": "d", "ð": "d", "þ": "th", "æ": "ae", "œ": "oe", "ı": "i"}
)


def suchform(text: str) -> str:
    zerlegt = unicodedata.normalize("NFKD", text.casefold()).translate(GRUNDBUCHSTABEN)
    return "".join(z for z in zerlegt if not unicodedata.combining(z))


class Verwaltung:
    def __init__(self, dav: Dav, store: Store):
        self.dav, self.store = dav, store
        self._gelesen: dict[tuple[str, str], dict] = {}  # Versionsstand -> gelesene Karte

    # --- Lesen ---

    def _alle(self) -> dict[str, dict]:
        """Alle Kontakte mit Zusatzangaben, dazu intern Versionsstand und vCard."""
        zusatz, karten = self.store.zusatz(), self.dav.karten()
        gelesen = {
            (uid, etag): self._gelesen.get((uid, etag)) or vcard.als_dict_sicher(text, uid)
            for uid, (_, etag, text) in karten.items()
        }
        self._gelesen = gelesen
        eintraege = {uid: {art: [] for art in eintr.ARTEN} for uid in karten}
        for e in self.store.eintraege():
            if e["uid"] in eintraege:
                stand = hashlib.sha256(als_json(e).encode()).hexdigest()[:16]
                eintraege[e["uid"]][e["art"]].append({**e, "stand": stand})
        ergebnis = {}
        for uid, (_, etag, text) in karten.items():
            extra = zusatz.get(uid, LEER)
            stand = hashlib.sha256((etag + als_json(extra)).encode()).hexdigest()[:16]
            ergebnis[uid] = {
                **gelesen[uid, etag],
                **extra,
                "eintraege": {art: eintr.sortiert(art, e) for art, e in eintraege[uid].items()},
                "stand": stand,
                "_etag": etag,
                "_text": text,
            }
        return ergebnis

    def liste(self, suche: str = "") -> list[dict]:
        """Kontakte nach Name. Jedes Wort der Suche muss irgendwo vorkommen."""
        treffer = []
        for k in self._alle().values():
            texte = (
                *vcard.NAMEN,
                *vcard.EINFACH,
                "name",
                "kennengelernt",
                "kennengelernt_ort",
                "essen",
                "notiz",
            )
            werte = [k[f] for f in texte] + k["kreise"]
            werte += [e["wert"] for f in ("telefone", "emails", "kontaktwege") for e in k[f]]
            werte += [
                e[f] for liste in k["eintraege"].values() for e in liste for f in ("titel", "wert", "text")
            ]
            werte += [w for a in k["adressen"] for w in a.values()]
            heuhaufen = suchform(" ".join(werte))
            nummern = " ".join(
                re.sub(r"\D", "", form)
                for t in k["telefone"]
                for form in (t["wert"], t["wert"].replace("(0)", ""))
            )
            worte = suchform(suche).split()
            if all(w in heuhaufen or (w.isdigit() and w in nummern) for w in worte):
                treffer.append(self._oeffentlich(k))
        return sorted(treffer, key=lambda k: suchform(k["name"]))

    def kontakt(self, uid: str) -> dict:
        alle = self._alle()
        if uid not in alle:
            raise NichtGefunden("Diesen Kontakt gibt es nicht.")
        liste = []
        for b in self.store.beziehungen():
            if b["a"] == uid:
                anderer, art = b["b"], bez.gegenrichtung(b["art"])
            elif b["b"] == uid:
                anderer, art = b["a"], b["art"]
            else:
                continue
            if anderer in alle:
                k = alle[anderer]
                liste.append(
                    {
                        "id": b["id"],
                        "uid": anderer,
                        "name": k["name"],
                        "art": art,
                        "bezeichnung": bez.bezeichnung(art, k["geschlecht"]),
                    }
                )
        reihenfolge = list(bez.ARTEN)
        liste.sort(key=lambda b: (reihenfolge.index(b["art"]), suchform(b["name"])))
        ueber = alle.get(alle[uid]["kennengelernt_ueber"])
        return {
            **self._oeffentlich(alle[uid]),
            "beziehungen": liste,
            "ueber_name": ueber["name"] if ueber else "",
        }

    def kreise(self) -> list[tuple[str, int]]:
        """Alle Kreise mit der Zahl ihrer Kontakte, die üblichen zuerst."""
        zahl = Counter(name for k in self._alle().values() for name in k["kreise"])
        eigene = sorted(zahl.keys() - set(UEBLICHE_KREISE), key=suchform)
        return [(name, zahl[name]) for name in (*UEBLICHE_KREISE, *eigene)]

    def _verbunden(self, alle: dict) -> list[dict]:
        return [b for b in self.store.beziehungen() if b["a"] in alle and b["b"] in alle]

    def zu_ergaenzen(self) -> list[dict]:
        """Kontakte, von denen man noch nicht weiß, woher man sie kennt. Die neuesten zuerst."""
        alle, angelegt = self._alle(), self.store.angelegt()
        verbunden = {uid for b in self._verbunden(alle) for uid in (b["a"], b["b"])}
        offen = [
            {**self._oeffentlich(k), **angelegt.get(uid, {"seit": None, "von": "", "nummer": 0})}
            for uid, k in alle.items()
            if not (any(k[f] for f in ERGAENZT) or uid in verbunden)
        ]
        return sorted(offen, key=lambda k: -k["nummer"])

    def herkunft(self, anzahl: int) -> list[str]:
        """Die häufigsten bisherigen Antworten auf „Woher?“, als Vorschläge."""
        erste = (k["kennengelernt"].split("\n")[0] for k in self._alle().values())
        return [wert for wert, _ in Counter(e for e in erste if e).most_common(anzahl)]

    def netz(self) -> dict:
        alle = self._alle()
        kanten = [
            {
                "a": b["a"],
                "b": b["b"],
                "art": b["art"],
                "a_ist": bez.bezeichnung(b["art"], alle[b["a"]]["geschlecht"]),
                "b_ist": bez.bezeichnung(bez.gegenrichtung(b["art"]), alle[b["b"]]["geschlecht"]),
            }
            for b in self._verbunden(alle)
        ]
        dabei = {uid for k in kanten for uid in (k["a"], k["b"])}
        sortiert = sorted(alle.values(), key=lambda k: suchform(k["name"]))
        return {
            "personen": [self._oeffentlich(k) for k in sortiert if k["uid"] in dabei],
            "allein": [self._oeffentlich(k) for k in sortiert if k["uid"] not in dabei],
            "kanten": kanten,
        }

    def foto(self, uid: str) -> bytes | None:
        karte = self.dav.karten().get(uid)
        return karte and vcard.foto(vcard.lesen(karte[2]))

    def geburtstage(self, tage: int = 60, heute: date | None = None) -> list[dict]:
        heute = heute or date.today()
        ergebnis = []
        for k in self._alle().values():
            if not k["geburtstag"] or k["verstorben"]:
                continue
            monat, tag = int(k["geburtstag"][-5:-3]), int(k["geburtstag"][-2:])
            wann = _am(heute.year, monat, tag)
            if wann < heute:
                wann = _am(heute.year + 1, monat, tag)
            in_tagen = (wann - heute).days
            if in_tagen <= tage:
                ohne_jahr = k["geburtstag"].startswith("--")
                ergebnis.append(
                    {
                        "uid": k["uid"],
                        "name": k["name"],
                        "datum": wann.isoformat(),
                        "in_tagen": in_tagen,
                        "wird": None if ohne_jahr else wann.year - int(k["geburtstag"][:4]),
                    }
                )
        return sorted(ergebnis, key=lambda g: (g["in_tagen"], suchform(g["name"])))

    @staticmethod
    def _oeffentlich(k: dict) -> dict:
        return {f: w for f, w in k.items() if not f.startswith("_")}

    # --- Ändern ---

    def anlegen(self, felder: dict, wer: str) -> str:
        felder, zusatz = self._aufteilen(felder)
        uid = str(uuid.uuid4())
        text = vcard.anwenden(None, {"vorname": "", **felder, "uid": uid})
        with self.dav.sperre:
            self._ueber_pruefen(uid, zusatz, {}, self.dav.karten())
            self.dav.speichern(uid, text, None, wer)
            try:
                self.store.zusatz_setzen(uid, {**LEER, **zusatz}, wer)
            except Exception:
                self.dav.loeschen(uid, self.dav.karten()[uid][1], wer)
                raise
        return uid

    def aendern(self, uid: str, felder: dict, stand: str | None, wer: str) -> dict:
        """Ändert nur die genannten Felder. Passt `stand` nicht mehr, passiert nichts."""
        felder, zusatz = self._aufteilen(felder)
        with self.dav.sperre:
            k = self._alle().get(uid)
            if k is None:
                raise NichtGefunden("Diesen Kontakt gibt es nicht.")
            if stand is not None and stand != k["stand"]:
                raise Konflikt(
                    "Der Kontakt wurde inzwischen geändert. Bitte neu laden und noch einmal versuchen."
                )
            self._ueber_pruefen(uid, zusatz, k, self.dav.karten())
            if any(k[f] != w for f, w in felder.items()):
                self.dav.speichern(uid, vcard.anwenden(k["_text"], felder), k["_etag"], wer)
            self.store.zusatz_setzen(uid, {**{f: k[f] for f in LEER}, **zusatz}, wer)
            return self.kontakt(uid)

    def foto_setzen(self, uid: str, bild: bytes | None, wer: str) -> None:
        klein = verkleinern(bild) if bild is not None else None
        with self.dav.sperre:
            karte = self.dav.karten().get(uid)
            if karte is None:
                raise NichtGefunden("Diesen Kontakt gibt es nicht.")
            self.dav.speichern(uid, vcard.foto_setzen(karte[2], klein), karte[1], wer)

    @staticmethod
    def _aufteilen(felder: dict) -> tuple[dict, dict]:
        zusatz = {f: w for f, w in felder.items() if f in LEER}
        rest = {f: w for f, w in felder.items() if f not in LEER}
        for ziel, f in ((zusatz, "kennengelernt"), (zusatz, "essen"), (rest, "notiz")):
            if f in ziel:
                ziel[f] = vcard.pruefen(BEZEICHNUNGEN[f], ziel[f], mehrzeilig=True)
        if "kennengelernt_ort" in zusatz:
            zusatz["kennengelernt_ort"] = vcard.pruefen("Ort", zusatz["kennengelernt_ort"])
        for f in {"kennengelernt_am", "todestag"} & zusatz.keys():
            zusatz[f] = als_iso(zusatz[f])
        if zusatz.get("todestag"):
            zusatz["verstorben"] = True
        if zusatz.get("geschlecht", "") not in ("", "m", "w", "d"):
            raise Ungueltig("geschlecht: Erlaubt sind m, w, d oder leer.")
        for f in {"verstorben", "uebersprungen"} & zusatz.keys():
            zusatz[f] = bool(zusatz[f])
        return rest, zusatz

    @staticmethod
    def _ueber_pruefen(uid: str, zusatz: dict, bisher: dict, vorhanden) -> None:
        neu = zusatz.get("kennengelernt_ueber")
        if neu and neu != bisher.get("kennengelernt_ueber") and (neu == uid or neu not in vorhanden):
            raise Ungueltig("Kennengelernt über: Wähle eine andere, vorhandene Person.")

    def eintrag_setzen(
        self, uid: str, art: str, angaben: dict, wer: str, nummer: int | None = None, stand: str | None = None
    ) -> None:
        """Legt einen Eintrag an oder ersetzt den mit dieser Nummer."""
        neu = {"uid": uid, "art": art, **eintr.geprueft(art, angaben)}
        with self.dav.sperre:
            k = self._alle().get(uid)
            if k is None:
                raise NichtGefunden("Diesen Kontakt gibt es nicht.")
            if nummer is not None:
                alt = next((e for e in k["eintraege"][art] if e["id"] == nummer), None)
                if alt is None:
                    raise NichtGefunden("Diesen Eintrag gibt es nicht.")
                if stand is not None and stand != alt["stand"]:
                    raise Konflikt(
                        "Der Eintrag wurde inzwischen geändert. Bitte neu laden und noch einmal versuchen."
                    )
                neu["id"] = nummer
            self.store.eintrag_setzen(neu, wer)

    def eintrag_entfernen(self, uid: str, nummer: int, wer: str) -> None:
        if not any(e["id"] == nummer and e["uid"] == uid for e in self.store.eintraege()):
            raise NichtGefunden("Diesen Eintrag gibt es nicht.")
        self.store.eintrag_entfernen(nummer, wer)

    def loeschen(self, uid: str, wer: str) -> None:
        """Zusatzangaben und Beziehungen bleiben verborgen, damit Wiederherstellen vollständig ist."""
        with self.dav.sperre:
            karte = self.dav.karten().get(uid)
            if karte is None:
                raise NichtGefunden("Diesen Kontakt gibt es nicht.")
            self.dav.loeschen(uid, karte[1], wer)

    def beziehung_setzen(self, person: str, art: str, von: str, wer: str) -> None:
        """`person` ist `art` von `von`, zum Beispiel: Ben ist Kind von Anna."""
        if art not in bez.ARTEN:
            raise Ungueltig(f"Unbekannte Beziehung. Möglich sind: {', '.join(bez.ARTEN)}.")
        if person == von:
            raise Ungueltig("Eine Beziehung braucht zwei verschiedene Personen.")
        with self.dav.sperre:
            if not {person, von} <= self.dav.karten().keys():
                raise NichtGefunden("Mindestens eine der beiden Personen gibt es nicht.")
            self.store.beziehung_setzen(*bez.normalform(person, art, von), wer)

    def beziehung_entfernen(self, nummer: int, wer: str) -> None:
        for b in self.store.beziehungen():
            if b["id"] == nummer:
                return self.store.beziehung_entfernen(b["a"], b["art"], b["b"], wer)
        raise NichtGefunden("Diese Beziehung gibt es nicht.")

    # --- Verlauf ---

    def verlauf(self, uid: str | None = None, anzahl: int = 100) -> list[dict]:
        eintraege = self.store.verlauf(uid, anzahl)
        namen = {u: vcard.anzeigename(vcard.lesen(t)) for u, (_, _, t) in self.dav.karten().items()}
        for e in eintraege:
            if e["art"] == "kontakt":
                namen.setdefault(e["uid"], vcard.anzeigename(vcard.lesen(e["vorher"] or e["nachher"])))
        return [
            {
                "id": e["id"],
                "zeit": e["zeit"],
                "wer": e["wer"],
                "uid": e["uid"],
                "name": namen.get(e["uid"], "Gelöschter Kontakt"),
                "text": _beschreibung(e, namen),
            }
            for e in eintraege
        ]

    def wiederherstellen(self, nummer: int, wer: str) -> None:
        """Stellt den Stand vor dieser Änderung her. Auch das steht danach im Verlauf."""
        e = self.store.verlaufseintrag(nummer)
        if e is None:
            raise NichtGefunden("Diesen Eintrag gibt es nicht.")
        uid = e["uid"]
        with self.dav.sperre:
            if e["art"] == "zusatz":
                self.store.zusatz_setzen(uid, {**LEER, **json.loads(e["vorher"])}, wer)
            elif e["art"] == "eintrag":
                if e["vorher"]:
                    self.store.eintrag_setzen(json.loads(e["vorher"]), wer)
                else:
                    self.store.eintrag_entfernen(json.loads(e["nachher"])["id"], wer)
            elif e["art"] == "beziehung":
                b = json.loads(e["vorher"] or e["nachher"])
                aktion = self.store.beziehung_setzen if e["vorher"] else self.store.beziehung_entfernen
                aktion(b["a"], b["art"], b["b"], wer)
            else:
                karte = self.dav.karten().get(uid)
                if e["vorher"]:
                    self.dav.speichern(uid, e["vorher"], karte and karte[1], wer)
                elif karte:
                    self.dav.loeschen(uid, karte[1], wer)

    # --- Export ---

    def export(self) -> bytes:
        alle = self._alle()
        kontakte = sorted(alle.values(), key=lambda k: suchform(k["name"]))
        daten = {
            "kontakte": [{f: w for f, w in self._oeffentlich(k).items() if f != "stand"} for k in kontakte],
            "beziehungen": [
                {"person": b["a"], "ist": b["art"], "von": b["b"]}
                for b in self.store.beziehungen()
                if b["a"] in alle and b["b"] in alle
            ],
        }
        ziel = io.BytesIO()
        with zipfile.ZipFile(ziel, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("kontakte.vcf", "".join(k["_text"].rstrip() + "\r\n" for k in kontakte))
            z.writestr("kontakte.json", json.dumps(daten, ensure_ascii=False, indent=2))
        return ziel.getvalue()


def _am(jahr: int, monat: int, tag: int) -> date:
    try:
        return date(jahr, monat, tag)
    except ValueError:  # 29. Februar
        return date(jahr, 3, 1) - timedelta(days=1)


def _beschreibung(e: dict, namen: dict) -> str:
    if e["art"] == "beziehung":
        b = json.loads(e["vorher"] or e["nachher"])
        a, art, von = namen.get(b["a"], "?"), bez.bezeichnung(b["art"]), namen.get(b["b"], "?")
        gegenseitig = bez.gegenrichtung(b["art"]) == b["art"]
        satz = f"{a} und {von} ({art[0].lower()}{art[1:]})" if gegenseitig else f"{a} ist {art} von {von}"
        return ("Beziehung hinzugefügt: " if e["nachher"] else "Beziehung entfernt: ") + satz
    if e["art"] == "eintrag":
        inhalt = json.loads(e["nachher"] or e["vorher"])
        was = "geändert" if e["vorher"] and e["nachher"] else "hinzugefügt" if e["nachher"] else "entfernt"
        return f"{eintr.ARTEN[inhalt['art']].name} {was}: {eintr.kurz(inhalt)}"
    if e["art"] == "kontakt":
        if e["vorher"] is None:
            return "Kontakt angelegt"
        if e["nachher"] is None:
            return "Kontakt gelöscht"
        alt, neu = (vcard.als_dict(vcard.lesen(e[s])) for s in ("vorher", "nachher"))
    else:
        alt, neu = json.loads(e["vorher"]), json.loads(e["nachher"])
    felder = [name for f, name in BEZEICHNUNGEN.items() if alt.get(f) != neu.get(f)]
    return "Geändert: " + (", ".join(felder) or "sonstige Angaben")
