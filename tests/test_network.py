"""Das Netz: wie es sich ordnet und wie man sich darin bewegt. Alles läuft im Browser."""

import math
from itertools import combinations

import network_samples as nb
import pytest
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401

ORDNEN = """async ([daten, hoch, vorher]) => {
  const { anordnen } = await import("/statisch/network-layout.js");
  const start = performance.now();
  return { ...anordnen(daten.knoten, daten.kanten, { hoch, vorher }), dauer: performance.now() - start };
}"""
RING = """async ([daten, mitte, form]) => {
  const o = await import("/statisch/network-layout.js");
  return o.umfeld(mitte, daten.kanten, o.anordnen(daten.knoten, daten.kanten).orte, form);
}"""


@pytest.fixture
def ordnen(browser):  # noqa: F811
    def machen(kanten, namen=(), hoch=False, vorher=None):
        daten = nb.als_daten(kanten, namen)
        ergebnis = browser.evaluate(ORDNEN, [daten, hoch, vorher or {}])
        ergebnis["ort"] = {
            k["kennung"]: (o["x"], o["y"]) for k, o in zip(daten["knoten"], ergebnis["orte"], strict=True)
        }
        return ergebnis

    return machen


def ohne_ueberdeckung(orte):
    return all(abs(a[0] - b[0]) >= 60 or abs(a[1] - b[1]) >= 60 for a, b in combinations(orte, 2))


# --- Anordnung ---


@pytest.mark.parametrize("hoch", [False, True])
def test_familie_steht_nach_generationen_und_paare_nebeneinander(ordnen, hoch):
    ort = ordnen(nb.BEZIEHUNGEN, hoch=hoch)["ort"]
    assert ohne_ueberdeckung(ort.values())
    for a, art, b in nb.BEZIEHUNGEN:
        if art in ("elternteil", "grosselternteil", "onkel_tante"):
            assert ort[a][1] < ort[b][1], f"{a} steht nicht über {b}"
        elif art in ("verheiratet", "geschwister", "cousin"):
            assert ort[a][1] == ort[b][1]
        if art == "verheiratet":
            zwischen = [n for n, (x, y) in ort.items() if y == ort[a][1] and ort[a][0] < x < ort[b][0]]
            assert not zwischen and abs(ort[a][0] - ort[b][0]) < 100


def test_familienlinien_kreuzen_sich_nicht(ordnen):
    """Geschwister stehen beieinander, und keine Familie schiebt sich in eine andere."""
    ort = ordnen(nb.BEZIEHUNGEN)["ort"]
    eltern = {}
    for a, art, b in nb.BEZIEHUNGEN:
        if art == "elternteil":
            eltern.setdefault(b, []).append(a)
    striche = [(sum(ort[e][0] for e in es) / 2, ort[k][0], ort[k][1]) for k, es in eltern.items()]
    kreuzungen = [
        (p, q) for p, q in combinations(striche, 2) if p[2] == q[2] and (p[0] - q[0]) * (p[1] - q[1]) < -1
    ]
    assert kreuzungen == []


def test_freunde_und_arbeit_stehen_ausserhalb_der_familie(ordnen):
    ergebnis = ordnen(nb.BEZIEHUNGEN)
    ort = ergebnis["ort"]
    draussen = {"Cem", "Oskar", "Greta", "Marek", "Özlem"}
    for f in draussen:
        for name in ort.keys() - draussen:
            dx, dy = abs(ort[f][0] - ort[name][0]), abs(ort[f][1] - ort[name][1])
            assert dx >= 115 or dy >= 140, f"{f} steht in der Familie bei {name}"


def test_gleiche_daten_gleiches_bild_und_abgeleitetes_aendert_nichts(ordnen):
    erst = ordnen(nb.BEZIEHUNGEN)["ort"]
    assert ordnen(nb.BEZIEHUNGEN[::-1])["ort"] == erst
    assert ordnen([*nb.BEZIEHUNGEN, ("Ruth", "grosselternteil", "Tim")])["ort"] == erst


@pytest.mark.parametrize(
    "neu",
    [
        ("Neu", "freund", "Mia"),
        ("Neu", "kind", "Sabine"),
        ("Neu", "partner", "Lea"),
        ("Cem", "freund", "Lea"),
    ],
)
def test_eine_neue_beziehung_wirbelt_nicht_alles_durcheinander(ordnen, neu):
    def reihen(ort):
        namen = [n for n in nb.FAMILIEN if n not in ("Cem", "Oskar", "Greta", "Marek", "Özlem")]
        zeilen = {}
        for n in sorted(namen, key=lambda n: ort[n][0]):
            zeilen.setdefault(ort[n][1] - ort["Jan"][1], []).append(n)
        return zeilen

    erst = ordnen(nb.BEZIEHUNGEN)["ort"]
    danach = ordnen([*nb.BEZIEHUNGEN, neu], vorher=erst)["ort"]
    assert reihen(danach) == reihen(erst)
    # Auch Freunde und Arbeit bleiben auf ihrer Seite.
    for name in ("Cem", "Oskar", "Greta", "Marek", "Özlem"):
        assert (
            math.dist(
                [danach[name][n] - danach["Jan"][n] for n in (0, 1)],
                [erst[name][n] - erst["Jan"][n] for n in (0, 1)],
            )
            < 260
        ), name
    assert ordnen(nb.BEZIEHUNGEN, vorher=erst)["ort"] == erst


@pytest.mark.parametrize(
    "kanten",
    [
        [],
        [("A", "freund", "B")],
        [("A", "elternteil", "B"), ("B", "elternteil", "C"), ("C", "elternteil", "A")],
        [("A", "elternteil", "B"), ("B", "elternteil", "A"), ("A", "verheiratet", "B")],
        [("A", "partner", x) for x in "BCDEF"] + [("B", "partner", "C")],
        [("A", "elternteil", "B"), ("A", "geschwister", "B"), ("A", "enkelkind", "B"), ("C", "ex", "A")],
        [(a, "geschwister", b) for a, b in combinations("ABCDEFG", 2)],
        nb.NABE,
    ],
)
def test_widerspruechliche_und_besondere_daten(ordnen, kanten):
    ergebnis = ordnen(kanten, ["A"])
    assert all(math.isfinite(w) for o in ergebnis["ort"].values() for w in o)
    assert ohne_ueberdeckung(ergebnis["ort"].values())
    assert "NaN" not in str(ergebnis)


@pytest.mark.parametrize("anzahl, hoechstens", [(30, 400), (200, 1500)])
def test_viele_personen(ordnen, anzahl, hoechstens):
    namen, kanten = nb.viele(anzahl)
    ergebnis = ordnen(kanten, namen)
    assert len(ergebnis["ort"]) == anzahl and ohne_ueberdeckung(ergebnis["ort"].values())
    assert ergebnis["dauer"] < hoechstens


def test_abgeleitete_beziehungen_werden_nicht_gezeichnet(ordnen):
    """Großmutter, Onkel, Cousine ergeben sich aus dem Stammbaum. Eigene Linien würden ihn nur zudecken."""
    ohne = [
        k for k in nb.BEZIEHUNGEN if k[1] not in ("geschwister", "grosselternteil", "onkel_tante", "cousin")
    ]
    assert len(ordnen(nb.BEZIEHUNGEN)["linien"]) == len(ordnen(ohne)["linien"])
    allein = [("Oma", "grosselternteil", "Kind")]
    assert len(ordnen(allein)["linien"]) == 1


# --- Eine Person und ihr Umfeld ---


@pytest.mark.parametrize("form", [0.6, 1, 1.5])
def test_umfeld_aeltere_oben_juengere_unten_ohne_ueberdeckung(browser, form):  # noqa: F811
    daten = nb.als_daten(nb.NABE)
    namen = [k["kennung"] for k in daten["knoten"]]
    ring = browser.evaluate(RING, [daten, namen.index("Nabe"), form])
    ort = {namen[p["i"]]: (p["x"], p["y"]) for p in ring["plaetze"]}
    assert len(ort) == 15 and ohne_ueberdeckung(
        [*ort.values(), (0, 0), (ring["plus"]["x"], ring["plus"]["y"])]
    )
    for a, art, b in nb.NABE:
        if art in ("kind", "enkelkind", "neffe_nichte"):
            assert ort[b][1] < -30, b
        if art == "elternteil":
            assert ort[b][1] > 30, b


def test_weg_zwischen_zweien(browser):  # noqa: F811
    daten = nb.als_daten(nb.BEZIEHUNGEN, ["Allein"])
    namen = [k["kennung"] for k in daten["knoten"]]
    suchen = """async ([kanten, a, b]) => (await import("/statisch/network-layout.js")).weg(kanten, a, b)"""

    def weg(a, b):
        gefunden = browser.evaluate(suchen, [daten["kanten"], namen.index(a), namen.index(b)])
        return gefunden and [namen[i] for i in gefunden]

    assert weg("Emil", "Oskar") == ["Emil", "Jan", "Cem", "Oskar"]
    assert weg("Emil", "Allein") is None
    assert weg("Jan", "Sara") == ["Jan", "Sara"]


# --- Bedienung ---


@pytest.fixture
def familie(verwaltung):
    return nb.anlegen(verwaltung)


def ruhig(seite):
    seite.locator("#buehne.bereit:not([data-bewegt])").wait_for()


def person(seite, name):
    """Der Kreis einer Person, die gerade zu sehen ist."""
    return seite.locator(f'#netz .knoten:not(.weg, .perle)[aria-label^="{name}"]')


def rollen(seite):
    return sorted(filter(None, seite.locator("#netz .knoten:not(.weg) .rolle").all_text_contents()))


def test_person_oeffnen_weitergehen_und_zurueck(browser, familie):  # noqa: F811
    browser.goto("/netz")
    person(browser, "Emil").click()
    browser.locator("#netzinhalt h1", has_text="Emil Sommer").wait_for()
    ruhig(browser)
    assert rollen(browser) == ["Mutter", "Vater"]
    expect(person(browser, "Walter")).to_have_count(0)
    assert browser.url.endswith(f"/netz?person={familie['Emil']}")
    person(browser, "Jan").click()
    browser.locator("#netzinhalt h1", has_text="Jan Sommer").wait_for()
    browser.locator("#netzganz").click()
    ruhig(browser)
    expect(person(browser, "Walter")).to_be_visible()
    expect(browser.locator("#netzperson")).to_be_hidden()
    browser.go_back()
    browser.locator("#netzinhalt h1", has_text="Jan Sommer").wait_for()


def test_verbinden_nur_mit_der_tastatur(browser, verwaltung, familie):  # noqa: F811
    browser.goto(f"/netz?person={familie['Lena']}")
    browser.locator("#netz .plus").focus()
    browser.keyboard.press("Enter")
    expect(browser.locator("#netzfrage")).to_contain_text("Wer gehört zu Lena?")
    expect(browser.locator("#netzsuche input")).to_be_focused()
    browser.keyboard.type("sabi")
    browser.keyboard.press("Enter")
    auswahl = browser.locator("#netzpaar select")
    expect(browser.locator("#netzpaar")).to_contain_text("Noch keine Verbindung.")
    auswahl.select_option(label="Lena ist Kind von Sabine")
    expect(browser.locator("#netzpaar .umgekehrt")).to_have_text("Sabine ist Mutter von Lena.")
    auswahl.focus()
    browser.keyboard.press("Tab")
    browser.keyboard.press("Enter")
    browser.locator("#netzinhalt h1", has_text="Lena").wait_for()
    ruhig(browser)
    assert rollen(browser) == ["Mutter"]
    assert [(b["name"], b["art"]) for b in verwaltung.kontakt(familie["Lena"])["beziehungen"]] == [
        ("Sabine Berger", "elternteil")
    ]
    browser.keyboard.press("Escape")
    expect(browser.locator("#alleintitel")).to_have_text("11 noch ohne Verbindung")
    expect(person(browser, "Lena")).to_be_focused()


def test_jede_art_steht_als_satz_zur_auswahl_und_wird_so_gespeichert(browser, verwaltung):  # noqa: F811
    from peoplebase.relationships import ARTEN

    uid = nb.anlegen(verwaltung, {}, [("Ada", "freund", "Bo")], [])
    browser.goto(f"/netz?person={uid['Ada']}&mit={uid['Bo']}")
    saetze = browser.locator("#netzpaar select option:not([value=''])")
    assert sorted(saetze.evaluate_all("e => e.map((o) => o.value)")) == sorted(ARTEN)
    assert all("Ada" in s and "Bo" in s and "{" not in s for s in saetze.all_text_contents())
    expect(browser.locator("#netzpaar li")).to_have_text(["Ada ist mit Bo befreundet."])
    browser.locator("#netzpaar select").select_option("mentor")
    browser.locator("#netzpaar button").click()
    browser.locator("#netzinhalt h1", has_text="Ada").wait_for()
    assert {b["art"] for b in verwaltung.kontakt(uid["Bo"])["beziehungen"]} == {"mentor", "freund"}


def test_wie_zwei_zusammenhaengen(browser, familie):  # noqa: F811
    browser.goto(f"/netz?person={familie['Emil']}&mit={familie['Oskar']}")
    expect(browser.locator("#netzpaar h2")).to_have_text("Emil und Oskar")
    expect(browser.locator("#netzpaar .wie")).to_have_text("Verbunden über Jan und Cem.")
    expect(browser.locator("#netzpaar li")).to_have_text(
        ["Emil ist Sohn von Jan.", "Jan ist mit Cem eng befreundet.", "Cem ist mit Oskar befreundet."]
    )


def test_beziehung_in_der_personenansicht_entfernen_bleibt_im_netz(browser, verwaltung, familie):  # noqa: F811
    browser.goto(f"/netz?person={familie['Greta']}")
    browser.evaluate("window.dieselbeSeite = true")
    browser.locator("#netzinhalt .umfeld li").hover()
    browser.locator("#netzinhalt .umfeld .weg").click()
    expect(browser.locator("#netzinhalt .umfeld")).to_have_count(0)
    assert browser.evaluate("window.dieselbeSeite") and "/netz" in browser.url
    assert verwaltung.kontakt(familie["Greta"])["beziehungen"] == []


def test_fehler_beim_verbinden_steht_im_formular(browser, verwaltung, familie):  # noqa: F811
    browser.goto(f"/netz?person={familie['Lena']}&mit={familie['Tom']}")
    verwaltung.loeschen(familie["Tom"], "Handy")
    browser.locator("#netzpaar select").select_option("freund")
    browser.locator("#netzpaar button").click()
    expect(browser.locator("#netzpaar .fehler")).to_contain_text("gibt es nicht")
    browser.erlaubte_fehler = ("404",)


def test_filter_und_kreis(browser, familie):  # noqa: F811
    browser.goto("/netz")
    hell = browser.locator("#netz .knoten:not(.weg, .blass)")
    expect(hell).to_have_count(27)
    browser.locator("#netzfilter button", has_text="Arbeit").click()
    expect(hell).to_have_count(3)
    browser.keyboard.press("Escape")
    expect(hell).to_have_count(27)
    browser.keyboard.press("/")
    browser.keyboard.type("chor")
    expect(browser.locator("#netztreffer [role=option]")).to_have_count(1)
    browser.keyboard.press("Enter")
    expect(hell).to_have_count(1)
    browser.locator("#netzfilter [data-kreis]").click()
    expect(hell).to_have_count(27)


def test_pfeiltasten_gehen_zur_naechsten_person(browser, familie):  # noqa: F811
    browser.goto("/netz")
    person(browser, "Emil").focus()
    browser.keyboard.press("ArrowUp")
    oben = browser.evaluate("document.activeElement.getAttribute('aria-label')")
    assert oben in ("Jan Sommer", "Sara Demir")
    browser.keyboard.press("ArrowDown")
    assert browser.evaluate("document.activeElement.getAttribute('aria-label')") in (
        "Emil Sommer",
        "Ida Sommer",
    )
    assert browser.locator('#netz .knoten[tabindex="0"]').count() == 1
    browser.keyboard.press("Enter")
    browser.locator("#netzinhalt h1").wait_for()


def test_liste_statt_bild(browser, familie):  # noqa: F811
    browser.goto("/netz")
    browser.locator("#alsliste").click()
    emil = browser.locator("#netzliste > ul > li", has=browser.locator("a", has_text="Emil Sommer"))
    expect(emil.locator("li")).to_have_text(["Vater Jan Sommer", "Mutter Sara Demir"])
    emil.locator("a").click()
    browser.locator("#netzinhalt h1", has_text="Emil").wait_for()
    expect(browser.locator("#netzliste")).to_be_hidden()


def test_namen_sind_nur_text(browser, verwaltung):  # noqa: F811
    boese = "<img src=x onerror=alert(1)>"
    a = verwaltung.anlegen({"vorname": boese, "nachname": "<b>A"}, "Test")
    b = verwaltung.anlegen({"vorname": "Bo", "kreise": [boese]}, "Test")
    verwaltung.beziehung_setzen(a, "freund", b, "Test")
    browser.goto(f"/netz?person={a}&mit={b}")
    expect(browser.locator("#netzpaar h2")).to_have_text(f"{boese} und Bo")
    browser.keyboard.press("/")
    browser.keyboard.type("<img")
    expect(browser.locator("#netztreffer [role=option]").first).to_contain_text(boese)
    assert browser.locator("#buehne img[src=x], #buehne b").count() == 0


def test_am_handy_passt_alles_und_laesst_sich_treffen(browser, familie):  # noqa: F811
    browser.set_viewport_size({"width": 390, "height": 844})
    for pfad in (
        "/netz",
        f"/netz?person={familie['Jan']}",
        f"/netz?person={familie['Emil']}&mit={familie['Oskar']}",
    ):
        browser.goto(pfad)
        ruhig(browser)
        assert browser.evaluate("document.documentElement.scrollWidth") <= 390
        zu_klein = browser.locator("#buehne :is(button, select, .allein a, .suche)").evaluate_all(
            "es => es.filter(e => e.checkVisibility() && !e.closest('#netzinhalt') && !e.matches('.griff'))"
            ".map(e => [e.outerHTML.slice(0, 60), e.getBoundingClientRect()])"
            ".filter(([, r]) => r.width < 43.5 || r.height < 43.5).map(([t]) => t)"
        )
        assert zu_klein == []
    browser.goto(f"/netz?person={familie['Jan']}")
    ruhig(browser)
    blatt = browser.locator("#netzperson").bounding_box()
    for name in ("Emil", "Petra", "Lea", "Cem", "Walter"):
        ort = person(browser, name).locator(".scheibe").bounding_box()
        assert ort["x"] >= 0 and ort["x"] + ort["width"] <= 390 and ort["y"] + ort["height"] < blatt["y"]
    browser.locator("#netzgriff").click()
    expect(browser.locator("#netzgriff")).to_have_attribute("aria-expanded", "true")
    expect(browser.locator("#netzperson")).to_have_class("netzperson glas offen")


def test_weniger_bewegung_springt_sofort(browser, familie):  # noqa: F811
    browser.emulate_media(reduced_motion="reduce")
    browser.goto("/netz")
    ruhig(browser)
    person(browser, "Lea").dispatch_event("click")
    assert browser.locator("#buehne[data-bewegt]").count() == 0


def test_noch_nichts_und_noch_niemand_verbunden(browser, verwaltung):  # noqa: F811
    browser.goto("/netz")
    expect(browser.locator(".karte-netz")).to_contain_text("entsteht hier dein Netz")
    verwaltung.anlegen({"vorname": "Lena"}, "Test")
    browser.goto("/netz")
    expect(browser.locator("#netzleer")).to_be_visible()
    browser.locator("#netzallein a").click()
    browser.locator("#netzinhalt h1", has_text="Lena").wait_for()
    expect(browser.locator("#netz .plus")).to_be_visible()


def test_gleiche_rufnamen_bekommen_den_nachnamen_dazu():
    from peoplebase.web import rufnamen

    def p(uid, vorname, nachname="", verstorben=False):
        return {
            "uid": uid,
            "vorname": vorname,
            "nachname": nachname,
            "name": vorname or "Werkstatt",
            "verstorben": verstorben,
        }

    leute = [p("1", "Anna", "Muster"), p("2", "Anna", "Brandt"), p("3", "Ernst", "Muster", True), p("4", "")]
    assert list(rufnamen(leute).values()) == ["Anna M.", "Anna B.", "Ernst †", "Werkstatt"]


def test_bogen_geht_ueber_wen_hinweg_der_dazwischen_steht(ordnen):
    """Drei gemeinsame Freunde in einer Reihe, die äußeren kennen sich auch."""
    vorher = {"A": [0, 0], "B": [102, 0], "C": [204, 0]}
    linien = ordnen([("A", "freund", "B"), ("B", "freund", "C"), ("A", "freund", "C")], vorher=vorher)
    ort = linien["ort"]
    reihe = sorted("ABC", key=lambda n: ort[n][0])
    hoehen = [float(li["d"].split("Q")[1].split()[1]) - ort[reihe[0]][1] for li in linien["linien"]]
    assert len({y for _, y in ort.values()}) == 1
    assert min(hoehen) <= -70  # Der Scheitel liegt auf halber Höhe, also über dem Kreis.


AUF_LINIE = """() => {
  const linien = [...document.querySelectorAll("#netz .linie")];
  for (const l of linien) l.style.strokeWidth = "6px";
  const daneben = [];
  const wege = [...document.querySelectorAll("#netz .speichen path")];
  for (const w of wege)
    for (let n = 0; n <= 20; n++) {
      const p = w.getPointAtLength((w.getTotalLength() * n) / 20);
      if (!linien.some((l) => l.isPointInStroke(p))) daneben.push([p.x, p.y]);
    }
  for (const l of linien) l.style.strokeWidth = "";
  return { wege: wege.length, daneben };
}"""


# Wie viele gezeichnete Linien an einer Person hängen. Onkel, Cousins und Großeltern haben keine eigene.
@pytest.mark.parametrize("name, linien", [("Özlem", 1), ("Cem", 2), ("Jan", 8), ("Petra", 6), ("Greta", 1)])
def test_zeigen_mit_der_maus_hebt_vorhandene_linien_hervor(browser, verwaltung, familie, name, linien):  # noqa: F811
    browser.goto("/netz")
    ruhig(browser)
    kreis = person(browser, verwaltung.kontakt(familie[name])["name"]).locator(".scheibe").bounding_box()
    x, y = kreis["x"] + kreis["width"] / 2, kreis["y"] + kreis["height"] / 2
    browser.mouse.move(x - 5, y - 5)
    browser.mouse.move(x, y)
    ergebnis = browser.evaluate(AUF_LINIE)
    assert ergebnis["wege"] == linien
    assert ergebnis["daneben"] == []


def test_hinter_den_personen_liegen_keine_flaechen(browser, familie):  # noqa: F811
    browser.goto("/netz")
    browser.locator("#netz .linie").first.wait_for(state="attached")
    assert browser.locator("#netz .gebiet").count() == 0
