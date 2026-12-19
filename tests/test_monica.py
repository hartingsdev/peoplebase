"""Übernahme aus Monica. Alle Personen sind erfunden, der Tabellenaufbau ist der von Monica 4.1.2."""

import base64

import pytest
from hilfen import BUCH, feld

from kontakte.monica import NichtUebernehmbar, einlesen, uebernehmen
from kontakte.monica import tabellen as lies_tabellen

PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)
A, B, C, D = (f"00000000-0000-4000-8000-00000000000{n}" for n in "abcd")


def wert(w):
    if w is None:
        return "NULL"
    if isinstance(w, int):
        return str(w)
    return "'" + w.replace("\\", "\\\\").replace("'", "\\'").replace("\n", "\\n").replace('"', '\\"') + "'"


def tabelle(name, *zeilen):
    """Wie mysqldump: Spalten stehen nur in CREATE TABLE."""
    spalten = list(zeilen[0])
    kopf = ",\n".join(f"  `{s}` varchar(255) DEFAULT NULL COMMENT 'a, b (c)'" for s in spalten)
    werte = ",".join("(" + ",".join(wert(z[s]) for s in spalten) + ")" for z in zeilen)
    return (
        f"DROP TABLE IF EXISTS `{name}`;\nCREATE TABLE `{name}` (\n{kopf},\n  PRIMARY KEY (`id`)\n)"
        f" ENGINE=InnoDB;\nLOCK TABLES `{name}` WRITE;\nINSERT INTO `{name}` VALUES {werte};\nUNLOCK TABLES;\n"
    )


def kontakt(id, uuid, vorname, **mehr):
    leer = dict.fromkeys(
        "middle_name last_name nickname gender_id description deceased_special_date_id"
        " birthday_special_date_id first_met_through_contact_id first_met_special_date_id first_met_where"
        " first_met_additional_info job company food_preferences avatar_photo_id deleted_at".split()
    )
    return {"id": id, "uuid": uuid, "first_name": vorname, "is_dead": 0, **leer, **mehr}


def datum(id, contact_id, wann, alter=0, ohne_jahr=0):
    return {
        "id": id,
        "contact_id": contact_id,
        "is_age_based": alter,
        "is_year_unknown": ohne_jahr,
        "date": wann,
    }


TABELLEN = {
    "contacts": [
        kontakt(
            1,
            A,
            "Anna",
            middle_name="Maria",
            last_name='O\'Muster; "die" \\ Erste',
            nickname="Anni",
            gender_id=2,
            birthday_special_date_id=1,
            job="Tischlerin",
            company="Beispiel GmbH",
            first_met_additional_info="Chor",
            first_met_where="Aachen",
            first_met_special_date_id=5,
            first_met_through_contact_id=2,
            description="Nett,\n(sehr)",
            food_preferences="kein Koriander",
        ),
        kontakt(2, B, "Ben", gender_id=1, birthday_special_date_id=2, is_dead=1, deceased_special_date_id=4),
        kontakt(3, C, "Cem", birthday_special_date_id=3),
        kontakt(4, D, "Papierkorb", deleted_at="2026-01-05 10:00:00"),
    ],
    "special_dates": [
        datum(1, 1, "1990-05-06"),
        datum(2, 2, "2020-02-29", ohne_jahr=1),
        datum(3, 3, "1950-01-01", alter=1),
        datum(4, 2, "2024-03-01"),
        datum(5, 1, "2014-09-01"),
    ],
    "genders": [{"id": 1, "name": "Mann", "type": "M"}, {"id": 2, "name": "Frau", "type": "F"}],
    "contact_field_types": [
        {"id": 1, "name": "Phone", "type": "phone"},
        {"id": 2, "name": "Email", "type": "email"},
        {"id": 3, "name": "Telegram", "type": None},
    ],
    "contact_fields": [
        {"id": 1, "contact_id": 1, "contact_field_type_id": 1, "data": "+49 111"},
        {"id": 2, "contact_id": 1, "contact_field_type_id": 1, "data": "+49 222"},
        {"id": 3, "contact_id": 1, "contact_field_type_id": 2, "data": "anna@example.org"},
        {"id": 4, "contact_id": 1, "contact_field_type_id": 3, "data": "@anna"},
        {"id": 5, "contact_id": 4, "contact_field_type_id": 1, "data": "+49 999"},
    ],
    "contact_field_labels": [
        {"id": 1, "label_i18n": "cell", "label": None},
        {"id": 2, "label_i18n": None, "label": "Ferienhaus"},
    ],
    "contact_field_contact_field_label": [
        {"contact_field_label_id": 1, "contact_field_id": 1},
        {"contact_field_label_id": 2, "contact_field_id": 2},
    ],
    "addresses": [{"id": 1, "contact_id": 1, "place_id": 1, "name": "Zuhause"}],
    "places": [
        {
            "id": 1,
            "street": "Weg 1",
            "city": "Aachen",
            "province": None,
            "postal_code": "52062",
            "country": "DE",
        }
    ],
    "relationship_types": [
        {"id": 1, "name": "parent"},
        {"id": 2, "name": "child"},
        {"id": 3, "name": "friend"},
    ],
    "relationships": [
        # Auf Annas Seite steht Cem unter „Kind“, auf Cems Seite Anna unter „Elternteil“.
        {"id": 1, "relationship_type_id": 2, "contact_is": 1, "of_contact": 3},
        {"id": 2, "relationship_type_id": 1, "contact_is": 3, "of_contact": 1},
        {"id": 3, "relationship_type_id": 3, "contact_is": 1, "of_contact": 2},
        {"id": 4, "relationship_type_id": 3, "contact_is": 2, "of_contact": 1},
        {"id": 5, "relationship_type_id": 3, "contact_is": 1, "of_contact": 4},
    ],
    "notes": [{"id": 1, "contact_id": 1, "body": "Mag Tee"}],
    "gifts": [
        {
            "id": 1,
            "contact_id": 1,
            "name": "Buch",
            "comment": "",
            "url": None,
            "amount": "20",
            "status": "idea",
            "date": None,
        }
    ],
    "life_events": [
        {"id": 1, "contact_id": 1, "name": "Umzug", "note": "", "happened_at": "2020-01-01 00:00:00"}
    ],
    "photos": [{"id": 1, "new_filename": "photos/a.png"}],
    "contact_photo": [{"contact_id": 1, "photo_id": 1}],
    "pets": [{"id": 1, "contact_id": 1, "name": "Bello"}],
}


def sicherung(**anders):
    return "".join(tabelle(n, *z) for n, z in {**TABELLEN, **anders}.items() if z)


@pytest.fixture
def fotos(tmp_path):
    (tmp_path / "ablage" / "photos").mkdir(parents=True)
    (tmp_path / "ablage" / "photos" / "a.png").write_bytes(PNG)
    return tmp_path / "ablage"


@pytest.fixture
def uebernommen(verwaltung, fotos):
    uebernehmen(einlesen(sicherung(), fotos), verwaltung)
    return verwaltung


def test_versteht_auch_den_sql_export_mit_spalten_im_insert():
    sql = "# Export\nINSERT IGNORE INTO `a` (`x`,`y`) VALUES\n (1,'b;\\'(),c'),\n (NULL,'z''z');\n"
    assert lies_tabellen(sql) == {"a": [{"x": "1", "y": "b;'(),c"}, {"x": None, "y": "z'z"}]}


def test_kennungen_bleiben_und_der_papierkorb_fehlt(uebernommen):
    assert {k["uid"] for k in uebernommen.liste()} == {A, B, C}


def test_alle_angaben_eines_kontakts(uebernommen, pc):
    k = uebernommen.kontakt(A)
    assert (k["vorname"], k["zweiter_vorname"], k["nachname"]) == (
        "Anna",
        "Maria",
        'O\'Muster; "die" \\ Erste',
    )
    assert (k["spitzname"], k["beruf"], k["firma"], k["geschlecht"]) == (
        "Anni",
        "Tischlerin",
        "Beispiel GmbH",
        "w",
    )
    assert k["telefone"] == [
        {"wert": "+49 111", "label": "Mobil"},
        {"wert": "+49 222", "label": "Ferienhaus"},
    ]
    assert k["emails"] == [{"wert": "anna@example.org", "label": ""}]
    (adresse,) = k["adressen"]
    assert (adresse["strasse"], adresse["plz"], adresse["ort"], adresse["land"], adresse["label"]) == (
        "Weg 1",
        "52062",
        "Aachen",
        "DE",
        "Zuhause",
    )
    assert k["kennengelernt"] == "Chor\nOrt: Aachen\nSeit: 2014-09-01\nÜber: Ben"
    for stueck in (
        "Nett,\n(sehr)",
        "kein Koriander",
        "Mag Tee",
        "Telegram: @anna",
        "Buch",
        "20",
        "Umzug",
        "2020-01-01",
    ):
        assert stueck in k["notiz"]
    assert uebernommen.foto(A) == PNG


def test_geburtstage_kommen_genau_einmal_in_den_kalender(uebernommen, pc):
    assert uebernommen.kontakt(A)["geburtstag"] == "1990-05-06"
    assert uebernommen.kontakt(B)["geburtstag"] == "--02-29"
    assert sorted(feld(t, "DTSTART") for t in pc.termine().values()) == ["19900506", "20000229"]


def test_aus_dem_alter_geschaetztes_datum_wird_kein_falscher_geburtstag(uebernommen):
    k = uebernommen.kontakt(C)
    assert k["geburtstag"] == "" and "etwa 1950 geboren" in k["notiz"]


def test_verstorben(uebernommen):
    k = uebernommen.kontakt(B)
    assert k["verstorben"] is True and "2024-03-01" in k["notiz"]


def test_beziehungspaare_werden_ein_datensatz_in_richtiger_richtung(uebernommen, store):
    assert len(store.beziehungen()) == 2
    assert [(b["name"], b["art"]) for b in uebernommen.kontakt(A)["beziehungen"]] == [
        ("Cem", "kind"),
        ("Ben", "freund"),
    ]


def test_bericht_nennt_zahlen_und_was_fehlt(fotos):
    daten = einlesen(sicherung(), fotos)
    assert daten.zahlen == {
        "Kontakte": 3,
        "Telefonnummern": 2,
        "E-Mails": 1,
        "Adressen": 1,
        "Geburtstage": 2,
        "Beziehungen": 2,
        "Fotos": 1,
    }
    bericht = "\n".join(daten.hinweise)
    assert "Papierkorb: 1" in bericht and "pets: 1" in bericht and "aus dem Alter geschätzt: 1" in bericht
    assert "Anna" not in bericht


def test_fehlendes_foto_wird_gemeldet():
    daten = einlesen(sicherung(), None)
    assert daten.zahlen["Fotos"] == 0 and any("Fotos" in h for h in daten.hinweise)


def test_sql_export_aus_der_oberflaeche_reicht_nicht():
    ohne = [{s: w for s, w in z.items() if s != "deleted_at"} for z in TABELLEN["contacts"]]
    with pytest.raises(NichtUebernehmbar, match="mysqldump"):
        einlesen(sicherung(contacts=ohne), None)


def test_doppelte_kennung_bricht_ab():
    with pytest.raises(NichtUebernehmbar, match="Kennung"):
        einlesen(sicherung(contacts=[kontakt(1, A, "Anna"), kontakt(2, A, "Ben")], relationships=[]), None)


def test_unbekannte_beziehungsart_bricht_ab():
    arten = [{"id": i, "name": "erzfeind"} for i in (1, 2, 3)]
    with pytest.raises(NichtUebernehmbar, match="erzfeind"):
        einlesen(sicherung(relationship_types=arten), None)


def test_zweite_uebernahme_aendert_nichts(uebernommen, fotos, pc):
    vorher = pc.kontakte()
    with pytest.raises(NichtUebernehmbar, match="bereits"):
        uebernehmen(einlesen(sicherung(), fotos), uebernommen)
    assert pc.kontakte() == vorher


def test_geraet_kann_uebernommenen_kontakt_aendern(uebernommen, handy):
    name = next(p for p, t in handy.kontakte().items() if A in t).removeprefix(BUCH)
    text = handy.get(BUCH + name).text.replace("+49 111", "+49 112")
    assert handy.put(name, text, etag=handy.etag(name)).status_code == 204
    assert uebernommen.kontakt(A)["telefone"][0] == {"wert": "+49 112", "label": "Mobil"}
    assert len(uebernommen.liste()) == 3
