"""English by default, German and every other language as a catalogue."""

import json
import re
import sqlite3
import string

import pytest
from helpers import ADDRESS_BOOK, CALENDAR, field, read_form, vcard
from source_texts import PACKAGE, all_texts, templates, visible, words
from walkthrough import OWN_WORDS, empty_pages, populate, trigger, visit

from peoplebase import i18n
from peoplebase.dates import format_date, parse_date
from peoplebase.relationships import KINDS, MUTUAL
from peoplebase.store import Store
from peoplebase.vcard import InvalidInput, apply, as_dict, parse

TRANSLATED = [k for k in i18n.CATALOGUES if k != i18n.DEFAULT]
ACTOR = "Browser"


# --- Catalogues are complete ---


@pytest.mark.parametrize("code", TRANSLATED)
def test_catalogue_contains_every_text_and_none_too_many(code):
    catalogue, texts = i18n.CATALOGUES[code], all_texts()
    assert len(texts) > 300
    assert texts - catalogue.keys() == set(), "missing from the catalogue"
    assert catalogue.keys() - texts == set(), "no longer used"
    assert [k for k, w in catalogue.items() if not w.strip()] == []


def placeholders(text):
    return sorted(name for _, name, _, _ in string.Formatter().parse(text) if name is not None)


@pytest.mark.parametrize("code", TRANSLATED)
def test_placeholders_match(code):
    wrong = [q for q, w in i18n.CATALOGUES[code].items() if placeholders(q) != placeholders(w)]
    assert wrong == []


def test_catalogue_without_duplicate_entries():
    for file in (PACKAGE / "locales").glob("*.json"):
        pairs = json.loads(file.read_text(), object_pairs_hook=list)
        assert len({k for k, _ in pairs}) == len(pairs)


def test_templates_contain_no_untranslated_text():
    from jinja2 import nodes

    for name, template in templates().items():
        classes = {b for b in template.find_all(nodes.Block) if b.name == "body_class"}  # CSS, not text
        not_text = {output for b in classes for output in b.find_all(nodes.Output)}
        outputs = (a for a in template.find_all(nodes.Output) if a not in not_text)
        parts = (t for output in outputs for t in output.nodes)
        html = "".join(t.data if isinstance(t, nodes.TemplateData) else "0" for t in parts)
        remaining = [t for t in visible(html) if words(t.replace("Peoplebase", "").replace("https", ""))]
        assert remaining == [], name


def test_scripts_contain_no_texts():
    """What JavaScript shows comes from data attributes of the page."""
    sets = re.compile(
        r"""(?:textContent|ariaLabel|"aria-label"|title|placeholder)\s*[=:,]\s*(["'`][^\n;]*)"""
    )
    for file in (PACKAGE / "static").glob("*.js"):
        for value in sets.findall(file.read_text()):
            fixed = re.sub(r"\$\{[^}]*\}", "", value).replace("Peoplebase", "")
            assert not words(fixed), (file.name, value)


def test_every_mutual_relationship_has_a_label_for_both():
    assert MUTUAL.keys() == {kind for kind, (inverse, *_) in KINDS.items() if kind == inverse}


def test_missing_translation_falls_back_to_english(monkeypatch):
    monkeypatch.setitem(i18n.CATALOGUES, "xx", {})
    i18n.select_language("xx")
    assert i18n.t("{name} has been deleted.", name="Ben") == "Ben has been deleted."
    assert i18n.t("friend|female") == "friend"


# --- All pages ---


def walkthrough(me, service, store):
    responses = empty_pages(me)
    uid = populate(service, store)
    return responses | visit(me, uid) | trigger(me, service, uid)


def shown_texts(response):
    html = response.headers["content-type"].startswith("text/html")
    return visible(response.text) if html else [response.text]


def test_every_shown_text_comes_from_the_catalogue(me, service, store, monkeypatch):
    """With an invented language that puts brackets around every text. Whatever is outside can't be translated."""
    invented = {q: f"⟦{q.partition('|')[0]}⟧" for q in all_texts()}
    monkeypatch.setitem(i18n.CATALOGUES, "xx", invented)
    store.set_language("xx")
    allowed = words(" ".join(OWN_WORDS)) | {
        "peoplebase",
        "english",
        "deutsch",
        "org",
        "https",
        "claude",
        "code",
        "codex",
        # Names of the map services
        "openstreetmap",
        "google",
        "apple",
        "maps",
    }
    for name, response in walkthrough(me, service, store).items():
        for text in shown_texts(response):
            rest = text
            while rest != (rest := re.sub("⟦[^⟦⟧]*⟧", " ", rest)):
                pass
            assert words(rest) <= allowed, (name, text)


@pytest.mark.parametrize("language", ["en", "de"])
def test_no_page_mixes_the_languages(me, service, store, language):
    texts = {"en": words(" ".join(all_texts())), "de": words(" ".join(i18n.CATALOGUES["de"].values()))}
    other = texts.pop("de" if language == "en" else "en")
    foreign = other - texts[language] - words(" ".join(OWN_WORDS))
    # The names of the languages and the kinds of relationships that an error message lists.
    foreign -= {"deutsch", "english"} | words(" ".join(KINDS).replace("_", " "))
    for name, response in walkthrough(me, service, store).items():
        assert f'<html lang="{language}">' in response.text or "<html" not in response.text
        for text in shown_texts(response):
            assert not words(text) & foreign, (name, text)


def test_every_message_of_the_walkthrough_really_occurs(me, service, store):
    """Otherwise the two tests above would only ever check the same error page."""
    status = {n: a.status_code for n, a in walkthrough(me, service, store).items()}
    assert status["conflict"] == status["field_conflict"] == status["entry_conflict2"] == 409
    assert (status["erase_existing"], status["erased"]) == (400, 200)
    assert status["control_chars"] == status["date"] == status["relationship_self"] == 400
    assert status["unknown"] == status["entry_gone"] == status["history_gone"] == 404
    assert (status["too_big"], status["foreign_page"], status["deleted"]) == (413, 403, 200)


def test_examples_in_english(me, service, store):
    uid = populate(service, store)
    person = " ".join(visible(me.get(f"/contacts/{uid['zora']}").text))
    for text in ("Mobile", "Work", "Home", "Since 1 September 2014", "Place: Corge", "Son", "Friend"):
        assert text in person
    today = " ".join(visible(me.get("/").text))
    assert "tomorrow" in today and "turns 43" in today and "Lately" in today and "It’s been a while" in today
    history = " ".join(visible(me.get("/history").text))
    for text in (
        "Contact deleted",
        "Pet removed: Grault",
        "Relationship added: Zora Quill is the parent of Yan",
    ):
        assert text in history
    assert "Changed: Job, Phone" in history and "Relationship removed: " in history
    assert "{n} year" not in person and "1 year old" in me.get(f"/contacts/{uid['thud']}").text


# --- Setting and switching ---


def test_new_and_older_databases_start_in_english(tmp_path):
    i18n.select_language("de")
    Store(tmp_path / "new")
    assert i18n.current() == "en"
    i18n.select_language("de")
    db = sqlite3.connect(tmp_path / "peoplebase.sqlite")
    db.execute("CREATE TABLE extras (uid TEXT PRIMARY KEY, how_met TEXT NOT NULL DEFAULT '')")
    db.commit()
    db.close()
    Store(tmp_path)
    assert i18n.current() == "en"


def test_setting_survives_a_restart(tmp_path, store):
    store.set_language("de")
    i18n.select_language("en")
    Store(tmp_path)
    assert i18n.current() == "de"


def test_forgotten_language_falls_back_to_english(tmp_path, store):
    store.set_language("xx")
    Store(tmp_path)
    assert i18n.current() == "en" and i18n.t("Saved.") == "Saved."


def test_browser_language_does_not_matter(me):
    assert '<html lang="en">' in me.get("/", headers={"Accept-Language": "de"}).text


def test_switching_on_the_page(me):
    page = me.get("/settings").text
    assert re.search(r'value="en" lang="en" aria-current="true">English<', page)
    assert re.search(r'value="de" lang="de">Deutsch<', page)
    page = me.post("/language", data={"language": "de"}).text
    assert "Die Sprache ist jetzt Deutsch." in page and "Einstellungen" in page
    assert '<html lang="de">' in page
    assert "Du bist abgemeldet." in me.post("/logout").text
    assert "Diese Anmeldung ist abgelaufen" in me.get("/login/callback").text


def test_switching_only_signed_in_and_only_to_known_languages(guest, store, me):
    response = me.post("/language", data={"language": "../xx"})
    assert response.status_code == 400 and "That language isn’t available." in response.text
    me.post("/logout")
    guest.post("/language", data={"language": "de"})
    assert i18n.current() == "en"


# --- vCards stay as they are ---

LABELS = (
    "TEL;TYPE=cell,voice:1",
    "TEL;TYPE=WORK;TYPE=FAX:2",
    "item1.TEL:3",
    "item1.X-ABLabel:_$!<Home>!$_",
    "item2.TEL:4",
    "item2.X-ABLabel:Arbeit",
    "item3.TEL:5",
    "item3.X-ABLabel:Mobile",
    "TEL:6",
    "EMAIL;TYPE=HOME:a@example.org",
    "ADR;TYPE=HOME:;;Weg 1;Aachen;;52062;",
    "URL;TYPE=WORK:https://example.org",
    "IMPP;TYPE=HOME:xmpp:a@example.org",
    "CATEGORIES:Arbeit,Choir",
    "BDAY:1990-05-06",
)


@pytest.mark.parametrize("language", ["en", "de"])
def test_opening_and_saving_does_not_change_the_card_in_any_language(me, pc, service, language):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", *LABELS), new=True)
    etag, entries = pc.etag("a1.vcf"), len(service.history())
    f = read_form(me.get("/contacts/a1/edit").text)
    home, mobile, fax = ("Home", "Mobile", "Fax") if language == "en" else ("Privat", "Mobil", "Fax")
    assert f["phone_label"] == [mobile, fax, home, "Arbeit", "Mobile", ""]
    assert me.post("/contacts/a1/edit", data=f).status_code == 200
    assert pc.etag("a1.vcf") == etag and len(service.history()) == entries


def test_form_from_before_switching_changes_nothing(me, pc, service):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", *LABELS), new=True)
    before = pc.get(ADDRESS_BOOK + "a1.vcf").text
    f = read_form(me.get("/contacts/a1/edit").text) | {"job": "Boss"}
    service.set_language("de")
    me.post("/contacts/a1/edit", data=f)
    after = {z.lower() for z in pc.get(ADDRESS_BOOK + "a1.vcf").text.replace("\r\n ", "").splitlines()}
    assert after - {z.lower() for z in before.splitlines()} == {"title:boss"}


def test_switching_writes_no_data(me, pc, service, store):
    uid = populate(service, store)
    before = (pc.contacts(), store.extras(), store.entries(), store.history())
    version = service.contact(uid["zora"])["version"]
    me.post("/language", data={"language": "de"})
    me.get("/")
    assert (pc.contacts(), store.extras(), store.entries(), store.history()) == before
    i18n.select_language("de")  # the request did that only for itself
    k = service.contact(uid["zora"])
    assert k["version"] == version and [n["label"] for n in k["phones"]] == ["Mobil", "Arbeit"]
    i18n.select_language("en")
    assert service.contact(uid["zora"])["phones"][0]["label"] == "Mobile"


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize(
    "label, vcard_type", [("Mobil", "CELL"), ("Mobile", "CELL"), ("Home", "HOME"), ("Arbeit", "WORK")]
)
def test_common_labels_of_all_languages_become_the_type(language, label, vcard_type):
    card = apply(None, {"uid": "a", "first_name": "A", "phones": [{"value": "1", "label": label}]})
    assert f"TEL;TYPE={vcard_type}:1" in card and "X-ABLABEL" not in card


def test_custom_label_named_like_a_common_one_can_still_be_changed():
    """`Mobil` as a custom label is a text. Changing it to `Mobile` really gives `Mobile`."""
    card = vcard("a1", "A", "B", "item1.TEL:1", "item1.X-ABLabel:Mobil")
    assert as_dict(parse(card))["phones"] == [{"value": "1", "label": "Mobil"}]
    new = apply(card, {"phones": [{"value": "1", "label": "Mobile"}]})
    assert as_dict(parse(new))["phones"] == [{"value": "1", "label": "Mobile"}]


def test_placeholder_for_missing_names_only_switches_when_shown(pc, service):
    nameless = vcard("a1").replace("FN:Anna Muster", "FN:Ohne Namen").replace("N:Muster;Anna;;;", "N:;;;;")
    pc.put("a1.vcf", nameless, new=True)
    assert "FN:Ohne Namen" in pc.get(ADDRESS_BOOK + "a1.vcf").text
    assert service.contact("a1")["name"] == "No name"
    pc.put("b2.vcf", nameless.replace("UID:a1", "UID:b2").replace("FN:Ohne Namen\r\n", ""), new=True)
    assert "FN:No name" in pc.get(ADDRESS_BOOK + "b2.vcf").text
    service.set_language("de")
    assert service.contact("b2")["name"] == "Ohne Namen"
    service.update("b2", {"first_name": "Ben"}, None, ACTOR)
    assert service.contact("b2")["name"] == "Ben"


# --- Circles ---


def test_common_circles_follow_the_language_unless_already_used(service):
    assert [n for n, _ in service.circles()] == ["Family", "Friends", "Work"]
    uid = service.create({"first_name": "Anna", "circles": ["Familie", "Choir"]}, ACTOR)
    assert service.circles() == [("Familie", 1), ("Friends", 0), ("Work", 0), ("Choir", 1)]
    service.update(uid, {"circles": ["Work"]}, None, ACTOR)
    service.set_language("de")
    assert service.circles() == [("Familie", 0), ("Freunde", 0), ("Work", 1)]


def test_circle_used_in_both_languages_loses_nobody(service):
    service.create({"first_name": "Anna", "circles": ["Familie"]}, ACTOR)
    service.create({"first_name": "Ben", "circles": ["Family"]}, ACTOR)
    assert service.circles()[:2] == [("Family", 1), ("Familie", 1)]


# --- History ---


def test_actor_in_the_history_follows_the_language_except_custom_names(service, store):
    for actor in ("Browser", "AI (OAuth)", "Phone"):
        service.create({"first_name": "A"}, actor)
    assert [e["actor"] for e in service.history()] == ["Phone", "AI (OAuth)", "Browser"]
    assert [k["by"] for k in service.contacts_to_complete()] == ["Phone", "AI (OAuth)", "Browser"]
    service.set_language("de")
    assert [e["actor"] for e in service.history()] == ["Phone", "KI (OAuth)", "Weboberfläche"]
    assert [e["actor"] for e in store.history()] == ["Phone", "AI (OAuth)", "Browser"]


# --- Birthday calendar ---


def test_switching_translates_the_events_and_reports_them_as_changed(me, pc):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "BDAY:1990-05-06"), new=True)
    pc.put("b2.vcf", vcard("b2", "Ben", "Muster"), new=True)
    ((path, event),) = pc.events().items()
    assert field(event, "SUMMARY") == "Birthday: Anna Muster (1990)"
    token, *_ = pc.sync(CALENDAR)
    me.post("/language", data={"language": "de"})
    token, changed, gone = pc.sync(CALENDAR, token)
    assert (changed, gone) == ({path}, set())
    assert field(pc.events()[path], "SUMMARY") == "Geburtstag: Anna Muster (1990)"
    me.post("/language", data={"language": "de"})
    for _ in range(10):
        text = pc.get(ADDRESS_BOOK + "a1.vcf").text
        pc.put("a1.vcf", text, etag=pc.etag("a1.vcf"))
    assert pc.sync(CALENDAR, token)[1:] == (set(), set()) and len(pc.events()) == 1


def test_calendar_in_another_language_is_translated_at_start(tmp_path, store, pc, service):
    from peoplebase.dav import Dav

    service.set_language("de")
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "BDAY:1990-05-06"), new=True)
    with store.db() as db:
        db.execute("DELETE FROM setting")  # as if no language had ever been set
    Dav(tmp_path, Store(tmp_path))
    (event,) = pc.events().values()
    assert field(event, "SUMMARY") == "Birthday: Anna Muster (1990)"


def test_names_of_address_book_and_calendar_in_a_new_installation(pc, service):
    def names():
        response = pc.propfind("/me/", "1", "<D:displayname/>").text
        return set(re.findall("<displayname>(.+?)</displayname>", response))

    assert names() == {"Contacts", "Birthdays"}
    service.set_language("de")
    assert names() == {"Contacts", "Birthdays"}  # existing ones keep their names


# --- AI ---


def test_descriptions_for_the_ai_are_always_english(server, store):

    from test_mcp import call_tools, connected, run_async

    key = store.create_key("Assistant", "api")

    async def run():
        async with connected(server, key) as client:
            tools = [t.model_dump(mode="json") for t in (await client.list_tools()).tools]
            return client.instructions, tools

    def descriptions(nodes):
        if isinstance(nodes, dict):
            own = [nodes["description"]] if isinstance(nodes.get("description"), str) else []
            return own + [b for w in nodes.values() for b in descriptions(w)]
        return [b for w in nodes for b in descriptions(w)] if isinstance(nodes, list) else []

    english = run_async(run())
    texts = [english[0], *descriptions(english[1])]
    assert len(texts) > 40 and "Personal address book" in texts[0]
    german = {*"der die das und oder nicht ist ein eine mit von für zum über alle nur".split()} - {
        "die",
        "von",
    }
    for text in texts:
        assert not set(re.findall(r"\w+", text.lower())) & german, text
    question = ("get_contact", {"uid": "missing"})
    assert "That contact doesn’t exist." in call_tools(server, key, question)[0]
    store.set_language("de")
    assert run_async(run()) == english
    assert "Diesen Kontakt gibt es nicht." in call_tools(server, key, question)[0]


# --- In the browser ---


def test_texts_from_javascript_follow_the_language(server, service, store, new_page):
    from playwright.sync_api import expect

    anna = service.create({"first_name": "Anna", "gender": "f"}, ACTOR)
    ben = service.create({"first_name": "Ben", "gender": "m"}, ACTOR)
    service.set_relationship(ben, "child", anna, ACTOR)
    page = new_page(base_url=server, permissions=["clipboard-write"], locale="de-DE")
    context = page.context
    page.goto("/login")

    def check(connection, label, copy, copied, role):
        page.goto(f"/contacts/{anna}")
        page.locator("[data-field=note]").click()
        assert page.locator(".input").get_attribute("aria-label") == label
        context.set_offline(True)
        page.locator(".input").fill("x")
        page.keyboard.press("Control+Enter")
        expect(page.locator(".error")).to_have_text(connection)
        context.set_offline(False)
        page.goto(f"/network?person={anna}")
        expect(page.locator(".role:not(:empty)")).to_have_text(role)
        page.goto("/settings")
        page.locator(".agents summary", has_text="Codex").click()
        button = page.locator(".agents [open] [data-copy]")
        expect(button).to_have_text(copy)
        button.click()
        expect(button).to_have_text(copied)
        expect(button).to_have_text(copy)

    check(
        "No connection. What you typed is still here.",
        "Something you want to remember",
        "Copy",
        "Copied",
        "Son",
    )
    page.locator("button", has_text="Deutsch").click()
    expect(page.locator("h1")).to_have_text("Einstellungen")
    check(
        "Keine Verbindung. Deine Eingabe steht noch hier.",
        "Etwas, das du dir merken willst",
        "Kopieren",
        "Kopiert",
        "Sohn",
    )


# --- Dates ---


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize(
    "entered, iso",
    [
        ("2014", "2014"),
        ("9.2014", "2014-09"),
        ("9/2014", "2014-09"),
        ("2014-09", "2014-09"),
        ("Sep 2014", "2014-09"),
        ("Sept. 2014", "2014-09"),
        ("September 2014", "2014-09"),
        ("march 2014", "2014-03"),
        ("März 2014", "2014-03"),
        ("Mär 2014", "2014-03"),
        ("Mai 2014", "2014-05"),
        ("May 2014", "2014-05"),
        ("Dez 2014", "2014-12"),
        ("1 September 2014", "2014-09-01"),
        ("1. September 2014", "2014-09-01"),
        ("1st September 2014", "2014-09-01"),
        ("1 Sep 2014", "2014-09-01"),
        ("September 1, 2014", "2014-09-01"),
        ("1.9.2014", "2014-09-01"),
        ("1. 9. 2014", "2014-09-01"),
        ("1/9/2014", "2014-09-01"),
        ("2014-09-01", "2014-09-01"),
    ],
)
def test_date_in_both_notations(language, entered, iso):
    assert parse_date(entered) == iso


@pytest.mark.parametrize("language", ["en", "de"])
@pytest.mark.parametrize("entered", ["9/13/2014", "Ju 2014", "Jux 2014", "Ma 2014", "31 Feb 2014", "1 2014"])
def test_unclear_date_is_not_guessed(language, entered):
    with pytest.raises(InvalidInput):
        parse_date(entered)


@pytest.mark.parametrize("code", i18n.CATALOGUES)
def test_shown_date_is_valid_input_in_every_language(code):
    for iso in ("2014", *(f"2014-{m:02}" for m in range(1, 13)), *(f"2014-{m:02}-01" for m in range(1, 13))):
        i18n.select_language(code)
        text = format_date(iso)
        for other in i18n.CATALOGUES:
            i18n.select_language(other)
            assert parse_date(text) == iso


def test_date_in_english():
    assert [format_date(d) for d in ("2014-09-01", "2014-09", "--05-06")] == [
        "1 September 2014",
        "September 2014",
        "6 May",
    ]


@pytest.mark.parametrize("language", ["de"])
def test_partly_known_birthday_in_german(me, service, language):
    uid = service.create({"first_name": "Anna"}, ACTOR)
    shown = (
        "Geboren 1980 ungefähr",
        "Geboren Mai 1980",
        "Geboren um 1980 ungefähr",
        "Geburtstag 6. Mai 1980",
    )
    for known, text in zip(("1980", "1980-05", "~1980", "1980-05-06"), shown, strict=True):
        service.update(uid, {"birthday": known}, None, ACTOR)
        assert text in " ".join(visible(me.get(f"/contacts/{uid}").text))
    with pytest.raises(
        InvalidInput, match=r"^Kennengelernt am: 1970 liegt vor der Geburt \(6. Mai 1980\)\.$"
    ):
        service.update(uid, {"met_on": "1970"}, None, ACTOR)


def test_network_builds_english_sentences(server, service, new_page):
    from playwright.sync_api import expect

    ben = service.create({"first_name": "Ben"}, "Test")
    anna = service.create({"first_name": "Anna", "gender": "f"}, "Test")
    service.set_relationship(ben, "friend", anna, "Test")
    page = new_page(base_url=server, viewport={"width": 1280, "height": 850})
    page.goto("/login")
    page.goto(f"/network?person={anna}")
    page.locator("svg#network [aria-label='Connect']").click()
    expect(page.locator("#network-question")).to_contain_text("Who belongs to Anna?")
    page.locator("svg#network a[aria-label^='Ben']").click()
    pair = page.locator("#network-pair")
    expect(pair).to_contain_text("Directly connected.")
    expect(pair.locator("option")).to_contain_text(["Anna is the mother of Ben"])
    pair.locator("select").select_option("parent")
    expect(pair.locator(".inverse")).to_have_text("Ben is the child of Anna.")


def test_german_messages_name_no_internal_fields():
    assert [v for v in i18n.CATALOGUES["de"].values() if re.match(r"[a-z_]+: ", v)] == []


# --- Countries ---


def test_countries_are_offered_in_the_language_of_the_interface(me, service):
    service.set_language("de")
    page = me.get("/new").text
    listed = re.search(r'<datalist id="countries">(.*?)</datalist>', page, re.DOTALL)[1]
    names = re.findall(r'<option value="([^"]*)">', listed)
    assert {"Deutschland", "Österreich", "Schweiz"} <= set(names) and "Germany" not in names
    # Sorted the way they are read, not by character code.
    assert names.index("Oman") < names.index("Österreich") < names.index("Pakistan")


def test_a_country_written_in_another_language_counts_too(service):
    for name, country in (("Anna", "Deutschland"), ("Ben", "austria"), ("Cleo", "Germany")):
        service.create({"first_name": name, "addresses": [{"country": country}]}, "Browser")
    service.set_language("en")
    assert service.country_suggestions()[:2] == ["Germany", "Austria"]


def test_the_chosen_name_is_what_the_devices_get(me, service, dav):
    service.set_language("de")
    data = {"first_name": "Anna", "address_city": "Wien", "address_country": "Österreich"}
    assert me.post("/new", data=data).status_code == 200
    ((_, _, card),) = dav.cards().values()
    assert ";Österreich" in card
