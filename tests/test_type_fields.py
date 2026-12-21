"""The "Type" field next to a phone number, an email address or a postal address."""

import re

import pytest
from helpers import read_form
from playwright.sync_api import expect
from test_interface import anna, browser  # noqa: F401


def suggestions(page: str, list_id: str) -> list[str]:
    found = re.search(rf'<datalist id="{list_id}">(.*?)</datalist>', page, re.DOTALL)
    return re.findall(r'<option value="([^"]*)">', found[1])


def test_each_kind_has_its_own_suggestions(me):
    page = me.get("/new").text
    assert suggestions(page, "phone-types") == ["Mobile", "Home", "Work", "Fax", "Other"]
    assert suggestions(page, "email-types") == ["Home", "Work", "Other"]
    assert suggestions(page, "address-types") == ["Home", "Work", "Other"]
    for name, kind in (("phone_label", "phone"), ("inbox_type", "email"), ("address_label", "address")):
        assert re.search(rf'name="{name}" list="{kind}-types"', page)


def test_types_in_use_are_suggested_for_their_kind_only(me, service):
    rows = [{"value": "1", "label": "Boat"}, {"value": "2", "label": "mobile"}]
    service.create(
        {
            "first_name": "Ben",
            "phones": rows,
            "emails": [{"value": "b@example.org", "label": "Club"}],
            "addresses": [{"street": "Street 1", "label": "Cabin"}, {"street": "Street 2", "label": ""}],
        },
        "Test",
    )
    page = me.get("/new").text
    assert suggestions(page, "phone-types") == ["Mobile", "Home", "Work", "Fax", "Other", "Boat"]
    assert suggestions(page, "email-types") == ["Home", "Work", "Other", "Club"]
    assert suggestions(page, "address-types") == ["Home", "Work", "Other", "Cabin"]


def test_password_managers_leave_the_type_fields_alone(me):
    page = me.get("/new").text
    fields = re.findall(r'<input name="(?:\w+_label|inbox_type)"[^>]*>', page)
    assert len(fields) >= 8  # a row and a template for each of the four kinds
    for field in fields:
        for marker in ('autocomplete="off"', "data-1p-ignore", 'data-lpignore="true"', "data-bwignore"):
            assert marker in field
    # A name with "email" in it looks like a login.
    assert 'name="email_label"' not in page


def test_the_type_of_an_email_is_saved(me, service):
    f = read_form(me.get("/new").text)
    me.post("/new", data=f | {"first_name": "Ben", "email_value": "b@example.org", "inbox_type": "Work"})
    (k,) = service.contacts()
    assert k["emails"] == [{"value": "b@example.org", "label": "Work"}]


# --- In a real browser: a selection like the other ones ---


def test_the_type_is_a_selection(browser, service, anna):  # noqa: F811
    browser.goto(f"/contacts/{anna}/edit")
    row = browser.locator("#rows-phone .row").first
    select, text = row.get_by_role("combobox", name="Type", exact=True), row.locator("[name=phone_label]")
    assert select.evaluate("e => e.tagName") == "SELECT"
    expect(select).to_have_value("Mobile")
    expect(text).to_be_hidden()
    select.select_option("Fax")
    expect(text).to_have_value("Fax")
    # The arrow of the other selections, not the one of a suggestion list.
    assert select.evaluate("e => getComputedStyle(e).backgroundImage").endswith('select.svg")')
    email = browser.locator("#rows-email").get_by_role("combobox", name="Type", exact=True)
    assert email.locator("option").all_text_contents() == ["", "Home", "Work", "Other", "Own type…"]
    browser.locator(".form-header [type=submit]").click()
    browser.wait_for_url(f"**/contacts/{anna}")
    assert service.contact(anna)["phones"] == [{"value": "+49 111", "label": "Fax"}]


def test_a_type_of_ones_own(browser, service, anna):  # noqa: F811
    browser.goto(f"/contacts/{anna}/edit")
    row = browser.locator("#rows-phone .row").first
    select, text = row.locator("select"), row.locator("[name=phone_label]")
    select.select_option(label="Own type…")
    expect(text).to_be_focused()
    expect(text).to_have_value("")
    expect(select).to_be_hidden()
    # Leaving it empty brings back what was chosen.
    text.press("Tab")
    expect(select).to_have_value("Mobile")
    expect(text).to_have_value("Mobile")
    select.select_option(label="Own type…")
    text.fill("Boat")
    text.press("Tab")
    expect(select).to_be_visible()
    expect(select).to_have_value("Boat")
    # Escape gives up typing.
    select.select_option(label="Own type…")
    text.fill("Raft")
    text.press("Escape")
    expect(select).to_be_focused()
    expect(select).to_have_value("Boat")
    # Enter saves right away, as everywhere in the form.
    select.select_option(label="Own type…")
    text.fill("Ship")
    text.press("Enter")
    browser.wait_for_url(f"**/contacts/{anna}")
    assert service.contact(anna)["phones"][0]["label"] == "Ship"


@pytest.mark.parametrize("kind", ["phone", "email", "address", "contact_method"])
def test_added_rows_have_the_selection_too(browser, kind):  # noqa: F811
    browser.goto("/new")
    if kind == "contact_method":
        browser.locator("#contact-methods summary").click()
    browser.locator(f"[data-more={kind}]").click()
    rows = browser.locator(f"#rows-{kind} [data-row]")
    expect(rows).to_have_count(2)
    expect(rows.last.locator("select")).to_be_visible()
    expect(rows.last.locator("input").first).to_be_hidden()
