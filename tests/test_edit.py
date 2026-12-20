"""Editing all details of a contact in the browser."""

import base64
import io
import re

import pytest
from helpers import ADDRESS_BOOK, field, read_form, vcard
from PIL import Image
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401

FULL = vcard(
    "a1",
    "Anna",
    "Muster",
    "item1.TEL:+49 111",
    "item1.X-ABLabel:Garden",
    "TEL;TYPE=CELL:+49 222",
    "EMAIL;TYPE=WORK:anna@example.org",
    "ADR;TYPE=HOME:Box 9;c/o Otto;Street 1\\nCourtyard;Aachen;NRW;52062;Germany",
    "NICKNAME:Anni",
    "ORG:Sample GmbH",
    "TITLE:Carpenter",
    "BDAY:1990-05-06",
    "NOTE:\\nfirst line\\nsecond",
    "X-CUSTOM;X-A=b:stays;exactly,so",
)


@pytest.fixture
def anna(pc):
    pc.put("a1.vcf", FULL, new=True)
    return "/contacts/a1"


def image(width=2000, height=1000, kind="JPEG", exif=None):
    target = io.BytesIO()
    Image.new("RGB", (width, height), "red").save(target, kind, **({"exif": exif} if exif else {}))
    return target.getvalue()


def test_opening_and_saving_changes_nothing(me, anna, pc, service):
    etag, entries = pc.etag("a1.vcf"), len(service.history())
    response = me.post(anna + "/edit", data=read_form(me.get(anna + "/edit").text))
    assert response.status_code == 200 and response.url.path == anna
    assert pc.etag("a1.vcf") == etag and len(service.history()) == entries


def test_all_fields_can_be_changed(me, anna, service, pc):
    f = read_form(me.get(anna + "/edit").text)
    f |= {
        "first_name": "Änne",
        "middle_name": "Maria",
        "last_name": "New",
        "nickname": "Än",
        "company": "New AG",
        "department": "Sales",
        "job": "Boss",
        "day": "29",
        "month": "2",
        "year": "",
        "phone_value": ["+49 222", "+49 333", ""],
        "phone_label": ["Mobile", "Boat", "Work"],
        "email_value": ["new@example.org"],
        "email_label": ["Home"],
        "address_street": ["New Street 2", ""],
        "address_postal_code": ["1010", ""],
        "address_city": ["Vienna", ""],
        "address_country": ["Austria", ""],
        "address_region": ["", ""],
        "address_po_box": ["", ""],
        "address_extra": ["", ""],
        "address_label": ["Work", "Home"],
        "note": "new",
        "how_met": "Choir",
        "gender": "f",
        "deceased": "yes",
    }
    assert me.post(anna + "/edit", data=f).status_code == 200
    k = service.contact("a1")
    assert (k["name"], k["nickname"], k["company"], k["job"]) == ("Änne Maria New", "Än", "New AG", "Boss")
    assert k["department"] == "Sales" and "Boss, Sales, New AG" in me.get(anna).text
    assert k["birthday"] == "--02-29"
    assert k["phones"] == [{"value": "+49 222", "label": "Mobile"}, {"value": "+49 333", "label": "Boat"}]
    assert k["emails"] == [{"value": "new@example.org", "label": "Home"}]
    (a,) = k["addresses"]
    assert (a["street"], a["postal_code"], a["city"], a["country"], a["label"]) == (
        "New Street 2",
        "1010",
        "Vienna",
        "Austria",
        "Work",
    )
    assert (k["note"], k["how_met"], k["gender"], k["deceased"]) == ("new", "Choir", "f", True)
    assert "X-CUSTOM;X-A=b:stays;exactly,so" in pc.get(ADDRESS_BOOK + "a1.vcf").text


def test_clearing_fields(me, anna, service, pc):
    f = read_form(me.get(anna + "/edit").text)
    me.post(anna + "/edit", data={"version": f["version"], "first_name": "Anna"})
    k = service.contact("a1")
    assert k["name"] == "Anna"
    assert not any(k[f] for f in ("phones", "emails", "addresses", "birthday", "company", "note"))
    assert pc.events() == {}


@pytest.mark.parametrize(
    "error",
    [
        {"first_name": "", "last_name": "", "company": ""},
        {"day": "31", "month": "2"},
        {"day": "6", "month": ""},
        {"day": "6", "month": "5", "year": "90"},
        {"day": "x", "month": "5"},
    ],
)
def test_error_keeps_the_input_and_saves_nothing(me, anna, pc, error):
    etag = pc.etag("a1.vcf")
    f = read_form(me.get(anna + "/edit").text) | {"job": "My input"} | error
    response = me.post(anna + "/edit", data=f)
    assert response.status_code == 400 and 'role="alert"' in response.text
    again = read_form(response.text)
    assert again["job"] == ["My input"]
    assert again["day"] == [f["day"]] if isinstance(f["day"], str) else f["day"]
    assert pc.etag("a1.vcf") == etag


def test_concurrent_change_shows_both_versions_and_loses_nothing(me, anna, service):
    f = read_form(me.get(anna + "/edit").text)
    service.update("a1", {"job": "From Phone", "phones": [{"value": "999"}]}, None, "Phone")
    response = me.post(anna + "/edit", data=f | {"job": "From the Browser"})
    assert response.status_code == 409
    assert read_form(response.text)["job"] == ["From the Browser"]
    assert "From Phone" in response.text and "999" in response.text
    assert service.contact("a1")["job"] == "From Phone"
    # Only deliberately saving again replaces the other version.
    me.post(anna + "/edit", data=read_form(response.text))
    assert service.contact("a1")["job"] == "From the Browser"


def test_creating_a_new_contact(me, service, pc):
    f = read_form(me.get("/new").text)
    assert me.post("/new", data=f).status_code == 400
    assert service.contacts() == []
    response = me.post(
        "/new",
        data=f | {"first_name": "Ben", "phone_value": "1", "phone_label": "Mobile", "how_met": "Choir"},
    )
    (k,) = service.contacts()
    assert response.url.path == "/contacts/" + k["uid"] and "Ben" in response.text
    assert field(*pc.contacts().values(), "TEL") == "1" and k["how_met"] == "Choir"


def test_deleting_and_the_pointer_to_the_history(me, anna, service):
    response = me.post(anna + "/delete")
    assert response.url.path == "/people" and "Anna Muster" in response.text and "/history" in response.text
    assert service.contacts() == []
    assert "Anna Muster" not in me.get("/people").text  # the notice appears only once


# --- Photo ---


def test_photo_is_shrunk_and_arrives_on_the_devices(me, anna, pc, service):
    exif = Image.Exif()
    exif[0x010E] = "secret place"
    response = me.post(anna + "/photo", files={"photo": ("a.jpg", image(exif=exif), "image/jpeg")})
    assert response.status_code == 200
    content = service.photo("a1")
    with Image.open(io.BytesIO(content)) as b:
        assert b.format == "JPEG" and max(b.size) <= 720 and b.size[0] == 2 * b.size[1]
    assert b"secret place" not in content
    line = field(pc.get(ADDRESS_BOOK + "a1.vcf").text.replace("\r\n ", ""), "PHOTO")
    assert base64.b64decode(line) == content


@pytest.mark.parametrize("taken, stored", [((400, 200), (200, 400)), ((2880, 1440), (360, 720))])
def test_photo_is_the_right_way_up(me, anna, service, taken, stored):
    exif = Image.Exif()
    exif[0x0112] = 6  # taken rotated by 90 degrees
    me.post(anna + "/photo", files={"photo": ("a.jpg", image(*taken, exif=exif), "image/jpeg")})
    with Image.open(io.BytesIO(service.photo("a1"))) as b:
        assert b.size == stored


def test_a_small_file_with_a_huge_picture_is_rejected(me, anna, service):
    """PNG and WebP are in memory at full size, and the container has only so much of it."""
    response = me.post(anna + "/photo", files={"photo": ("a.png", image(8000, 7000, "PNG"), "image/png")})
    assert response.status_code == 400 and "too many pixels" in response.text
    assert service.photo("a1") is None


def test_removing_a_photo(me, anna, service, pc):
    me.post(anna + "/photo", files={"photo": ("a.png", image(kind="PNG"), "image/png")})
    assert service.photo("a1")
    me.post(anna + "/photo", data={"remove": "yes"})
    assert service.photo("a1") is None
    assert "Garden" in pc.get(ADDRESS_BOOK + "a1.vcf").text


@pytest.mark.parametrize("content", [b"", b"no image", b"\xff\xd8\xff broken", b"<svg onload=alert(1)>"])
def test_what_is_not_an_image_is_rejected(me, anna, service, content):
    response = me.post(anna + "/photo", files={"photo": ("a.jpg", content, "image/jpeg")})
    assert response.status_code == 400 and service.photo("a1") is None


# --- In a real browser ---


def test_more_rows_in_the_browser(server, anna, service):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        errors = []
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.goto(server + "/login")
        page.goto(server + anna + "/edit")
        before = page.locator("[name=phone_value]").count()
        page.locator("[data-more=phone]").click()
        assert page.locator("[name=phone_value]").count() == before + 1
        page.locator("[name=phone_value]").last.fill("+49 444")
        page.locator("[name=phone_label]").last.fill("Boat")
        page.locator("[data-remove]").first.click()  # the first phone number
        page.locator(".form-header [type=submit]").click()
        page.wait_for_url(server + anna)
        browser.close()
    assert errors == []
    assert [t["value"] for t in service.contact("a1")["phones"]] == ["+49 222", "+49 444"]


# --- What is where in the form ---


def test_often_used_fields_come_first_and_rare_ones_are_folded(server, service):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        page = p.chromium.launch().new_page(base_url=server)
        page.goto("/login")
        page.goto("/new")
        seen = page.locator("form legend, form .fold > summary").all_text_contents()
        # Like other address books: name, ways to reach someone, dates and places, then the rest.
        assert seen == [
            *("Name", "Contact", "Phone", "Email", "Birthday", "Address"),
            *("Circles", "How you met", "Notes", "Work"),
        ]
        assert page.locator("[name=gender]").is_visible() and not page.locator("[name=job]").is_visible()
        # The type comes before the value, and a first number is usually a mobile one.
        row = page.locator("#rows-phone .row")
        assert row.locator("input").evaluate_all("es => es.map(e => e.name)") == [
            "phone_label",
            "phone_value",
        ]
        assert row.locator("[name=phone_label]").input_value() == "Mobile"
        # An empty email row looks ready to be filled in, like the phone row.
        assert page.locator("#rows-email [name=email_label]").input_value() == "Home"
        # Other ways to get in touch are part of the contact card, folded while there are none.
        methods = page.locator("#contact [name=contact_method_value]")
        assert methods.count() == 1 and not methods.is_visible()
        # Food is with the note, the date of death with the birthday, and shows up once it is needed.
        assert page.locator("#notes [name=food]").is_visible()
        page.goto("/new#deceased")
        assert not page.locator("#birthday [name=death_date]").is_visible()
        page.locator("#birthday [name=deceased]").check()
        assert page.locator("[name=death_date]").is_visible()
        # The estimate of the year still hides once a month is known, the deceased box does not.
        page.locator("[name=month]").select_option("5")
        assert (
            not page.locator("[name=estimated]").is_visible() and page.locator("[name=deceased]").is_visible()
        )
        uid = service.create({"first_name": "Job", "job": "Carpenter"}, "Test")
        page.goto(f"/contacts/{uid}/edit")
        assert page.locator("[name=job]").is_visible()


def test_links_from_the_contact_page_lead_to_a_part_of_the_form(me, anna, service):
    service.update(
        "a1", {"death_date": "2020", "contact_methods": [{"value": "@a", "label": "Signal"}]}, None, "Test"
    )
    page = me.get(anna).text
    parts = set(re.findall(r'href="/contacts/a1/edit#([\w-]+)"', page))
    assert {"how-met", "birthday", "address", "contact-methods", "deceased", "food"} <= parts
    form = me.get(anna + "/edit").text
    assert all(f'id="{part}"' in form for part in parts)


def test_website_of_the_company(me, anna, service):
    others = [{"value": "https://a.example", "label": ""}, {"value": "@a", "label": "Signal"}]
    service.update("a1", {"contact_methods": others}, None, "Test")
    path = anna + "/edit"
    me.post(path, data=read_form(me.get(path).text) | {"work_url": "firm.example"})
    added = {"value": "https://firm.example", "label": "Work"}
    # Websites come before messengers on the card.
    assert service.contact("a1")["contact_methods"] == [others[0], added, others[1]]
    service.update("a1", {"contact_methods": [others[0], added, others[1]]}, None, "Test")
    before = len(service.history())
    f = read_form(me.get(path).text)
    me.post(path, data=f)
    assert len(service.history()) == before
    me.post(path, data=f | {"work_url": ""})
    assert service.contact("a1")["contact_methods"] == others


def test_no_longer_deceased_also_clears_the_date(me, anna, service):
    service.update("a1", {"death_date": "2020"}, None, "Test")
    path = anna + "/edit"
    f = read_form(me.get(path).text)
    f.pop("deceased")
    me.post(path, data=f)
    k = service.contact("a1")
    assert (k["deceased"], k["death_date"]) == (False, "")


@pytest.mark.parametrize("width", [390, 1200])
def test_address_fields_stand_in_reading_order(server, width):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        page = p.chromium.launch().new_page(base_url=server, viewport={"width": width, "height": 900})
        page.goto("/login")
        page.goto("/new")
        boxes = [
            page.locator(f"#rows-address [name=address_{part}]").bounding_box()
            for part in ("label", "street", "postal_code", "city", "country")
        ]
        rows = [(round(b["y"] / 10), b["x"]) for b in boxes]
        assert rows == sorted(rows)
        assert all(b["width"] >= 60 for b in boxes)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


# --- The header with the title, Cancel and Save ---


def test_the_title_follows_the_name_while_typing(browser, anna):  # noqa: F811
    title = browser.locator(".form-header h1")
    browser.goto("/new")
    expect(title).to_have_text("New contact")
    browser.get_by_label("First name").fill("Ben")
    browser.get_by_label("Last name").fill("Example")
    expect(title).to_have_text("New contact: Ben Example")
    browser.get_by_label("First name").fill("")
    browser.get_by_label("Last name").fill("")
    browser.locator(".fold summary", has_text="Work").click()
    browser.get_by_label("Company", exact=True).fill("Sample Works")
    expect(title).to_have_text("New contact: Sample Works")
    browser.get_by_label("Company", exact=True).fill("")
    expect(title).to_have_text("New contact")

    browser.goto(anna + "/edit")
    expect(title).to_have_text("Edit Anna Muster")
    browser.get_by_label("Last name").fill("Example")
    expect(title).to_have_text("Edit Anna Example")
    browser.get_by_label("First name").fill("")
    browser.get_by_label("Last name").fill("")
    expect(title).to_have_text("Edit Sample GmbH")


@pytest.mark.parametrize("width", [390, 1280])
def test_save_and_cancel_stay_at_the_top_while_scrolling(browser, anna, width):  # noqa: F811
    browser.set_viewport_size({"width": width, "height": 800})
    browser.goto(anna + "/edit")
    assert browser.locator(".save").count() == 0
    header = browser.locator(".form-header")
    browser.get_by_label("Also visible on your devices").scroll_into_view_if_needed()
    assert abs(header.bounding_box()["y"]) < 1
    for name in ("Save", "Cancel"):
        button = header.get_by_role("link" if name == "Cancel" else "button", name=name, exact=True)
        expect(button).to_be_in_viewport()
        assert button.bounding_box()["height"] >= (44 if width < 900 else 38)
    # A field reached with the keyboard comes out from under the header.
    browser.get_by_label("First name").evaluate(
        "f => (innerWidth > 900 ? f.closest('main') : document.scrollingElement)"
        ".scrollBy(0, f.getBoundingClientRect().top - 10)"
    )
    browser.get_by_label("First name").focus()
    assert browser.get_by_label("First name").bounding_box()["y"] >= header.bounding_box()["height"]


def test_a_part_linked_to_is_not_hidden_under_the_header(browser, anna):  # noqa: F811
    browser.set_viewport_size({"width": 1280, "height": 600})
    browser.goto(anna + "/edit#birthday")
    header = browser.locator(".form-header").bounding_box()
    assert browser.locator("#birthday").bounding_box()["y"] >= header["y"] + header["height"]


def test_enter_in_a_field_saves_and_an_error_is_below_the_header(browser, service):  # noqa: F811
    browser.allowed_errors = ("400 (Bad Request)",)
    browser.goto("/new")
    browser.get_by_label("Year", exact=True).fill("2190")
    browser.get_by_label("Year", exact=True).press("Enter")
    alert = browser.get_by_role("alert")
    expect(alert).to_be_in_viewport()
    header = browser.locator(".form-header").bounding_box()
    assert alert.bounding_box()["y"] >= header["y"] + header["height"]
    browser.get_by_label("Year", exact=True).fill("")
    browser.get_by_label("First name").fill("Ben")
    browser.get_by_label("First name").press("Enter")
    browser.locator("#person").wait_for()
    assert [k["name"] for k in service.contacts()] == ["Ben"]


def test_without_javascript_the_header_saves_too(server, service):
    from playwright.sync_api import sync_playwright

    with sync_playwright() as p:
        page = p.chromium.launch().new_page(base_url=server, java_script_enabled=False)
        page.goto("/login")
        page.goto("/new")
        page.get_by_label("First name").fill("Ben")
        expect(page.locator(".form-header h1")).to_have_text("New contact")
        page.locator(".form-header [type=submit]").click()
        page.wait_for_url("**/contacts/*")
    assert [k["name"] for k in service.contacts()] == ["Ben"]


def test_the_form_for_a_new_contact_has_no_lecture(me):
    assert "everything else can wait" not in me.get("/new").text


# --- Saving without a change leaves the card alone ---

ODD = {
    "order of circles": ["CATEGORIES:Work,Zoo,Family"],
    "comma in a circle": ["CATEGORIES:Friends\\, old,Work"],
    "circles on two lines": ["CATEGORIES:Work", "CATEGORIES:Friends"],
    "capitals in circles": ["CATEGORIES:work,FAMILY"],
    "empty values": ["TEL;TYPE=CELL:", "EMAIL:", "ADR;TYPE=HOME:;;;;;;"],
    "line breaks": ["TEL:+49\\n11", "TITLE:a\\nb", "ADR:;;S;Town\\nX;;;"],
    "email addresses": ["EMAIL:anna@café.example", "EMAIL:Anna <anna@x.example>", "EMAIL:not an email"],
    "websites": [
        "URL;TYPE=WORK:https://a.example/x y",
        "URL;TYPE=WORK:https://b.example",
        "URL:https://c.example",
    ],
    "unreadable birthday": ["BDAY:1985"],
}


@pytest.mark.parametrize("language", ["en", "de"])
def test_saving_odd_cards_unchanged_in_the_browser(browser, pc, service):  # noqa: F811
    for number, lines in enumerate(ODD.values()):
        pc.put(f"o{number}.vcf", vcard(f"o{number}", "Odd", "Card", *lines), new=True)
    before, entries = pc.contacts(), len(service.history())
    for number in range(len(ODD)):
        browser.goto(f"/contacts/o{number}/edit")
        browser.locator(".form-header [type=submit]").click()
        expect(browser.locator("#person")).to_be_visible()
    assert pc.contacts() == before and len(service.history()) == entries


def test_circles_keep_their_order_and_new_ones_come_last(me, pc, service):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "CATEGORIES:Work,Zoo,Family"), new=True)
    f = read_form(me.get("/contacts/a1/edit").text)
    f["circles"] = [c for c in f["circles"] if c != "Zoo"] + ["Friends"]
    me.post("/contacts/a1/edit", data=f | {"new_circle": "Chess"})
    assert service.contact("a1")["circles"] == ["Work", "Family", "Friends", "Chess"]


def test_a_conflict_lists_only_what_differs(me, pc, service):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "CATEGORIES:Work,Family", "TEL:"), new=True)
    f = read_form(me.get("/contacts/a1/edit").text)
    service.update("a1", {"job": "From Phone"}, None, "Phone")
    page = me.post("/contacts/a1/edit", data=f | {"last_name": "New"}).text
    assert re.findall(r"<dt>(.*?)</dt>", page) == ["Last name", "Job"]


def test_editing_an_email_right_on_the_page_leaves_it_alone(browser, pc, service):  # noqa: F811
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", "EMAIL:anna@café.example"), new=True)
    before = len(service.history())
    browser.goto("/contacts/a1")
    button = browser.locator("[data-field=emails]").first
    button.click()
    browser.keyboard.press("Enter")
    expect(button).to_be_focused()
    assert len(service.history()) == before
    button.click()
    browser.keyboard.press("End")
    browser.keyboard.type("x")
    browser.keyboard.press("Enter")
    expect(browser.locator("[data-field=emails]").first).to_have_text("anna@café.examplex")


@pytest.mark.parametrize(
    "entered, stored",
    [
        ("www.firm.example/à propos", "https://www.firm.example/à%20propos"),
        ("firm.example:8080", "https://firm.example:8080"),
        ("HTTPS://Firm.example", "https://Firm.example"),
        ("http://intranet/a", "http://intranet/a"),
        ("firm.example?a=1", "https://firm.example?a=1"),
    ],
)
def test_web_addresses_of_the_company(me, anna, service, entered, stored):
    path = anna + "/edit"
    assert me.post(path, data=read_form(me.get(path).text) | {"work_url": entered}).status_code == 200
    assert service.contact("a1")["contact_methods"] == [{"value": stored, "label": "Work"}]
    assert read_form(me.get(path).text)["work_url"] == [stored]


@pytest.mark.parametrize(
    "entered",
    [
        "Firm website",
        "Firm",
        "info@firm.example",
        "ftp://firm.example",
        "https://",
        "firm.example:x",
        "http://a b",
    ],
)
def test_what_is_not_a_web_address_is_an_error_at_the_website(me, anna, service, entered):
    response = me.post(anna + "/edit", data=read_form(me.get(anna + "/edit").text) | {"work_url": entered})
    assert response.status_code == 400 and "Website of the company:" in response.text
    assert read_form(response.text)["work_url"] == [entered]
    assert service.contact("a1")["contact_methods"] == []


def test_removing_another_way_to_get_in_touch(browser, service):  # noqa: F811
    methods = [{"value": "@a", "label": "Signal"}, {"value": "@b", "label": "Matrix"}]
    uid = service.create({"first_name": "Anna", "contact_methods": methods}, "Test")
    browser.goto(f"/contacts/{uid}/edit")
    browser.locator("#contact-methods [data-remove]").first.click()
    expect(browser.locator("[data-more=contact_method]")).to_be_focused()
    browser.locator(".form-header [type=submit]").click()
    expect(browser.locator("#person")).to_be_visible()
    assert service.contact(uid)["contact_methods"] == methods[1:]


def test_the_card_of_the_birthday_is_called_dates_of_life_for_someone_deceased(me, browser, service):  # noqa: F811
    uid = service.create({"first_name": "Opa", "deceased": True}, "Test")
    assert (
        '<legend data-alive="Birthday" data-deceased="Dates of life">Dates of life</legend>'
        in me.get(f"/contacts/{uid}/edit").text
    )
    browser.goto("/new")
    legend = browser.locator("#birthday legend")
    expect(legend).to_have_text("Birthday")
    browser.locator("input[name=deceased]").check()
    expect(legend).to_have_text("Dates of life")
    browser.locator("input[name=deceased]").uncheck()
    expect(legend).to_have_text("Birthday")


def test_only_the_first_row_has_visible_captions(browser, service):  # noqa: F811
    phones = [{"value": "1", "label": "Mobile"}, {"value": "2", "label": "Home"}]
    uid = service.create({"first_name": "Anna", "phones": phones}, "Test")
    browser.goto(f"/contacts/{uid}/edit")
    rows = browser.locator("#rows-phone [data-row]")
    expect(rows.nth(0).get_by_text("Number")).to_be_visible()
    assert rows.nth(1).get_by_text("Number").bounding_box()["height"] <= 1  # hidden from the eye only
    expect(rows.nth(1).get_by_role("textbox", name="Number")).to_have_value("2")  # still read out


def test_every_dropdown_shows_its_arrow(browser):  # noqa: F811
    browser.goto("/new")
    arrow = browser.locator("select[name=month]").evaluate("e => getComputedStyle(e).backgroundImage")
    assert "select.svg" in arrow
