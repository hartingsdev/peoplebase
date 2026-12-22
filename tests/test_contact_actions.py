"""Archiving and deleting are at the end of the edit view. Who is you is chosen in the settings."""

import pytest
from helpers import vcard


@pytest.fixture
def anna(pc):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster"), new=True)


def actions(me) -> str:
    """The part of the edit view below the form for the details."""
    page = me.get("/contacts/a1/edit").text
    form = page.index('id="contact-form"')
    end = page.index("</form>", form)
    assert "/archive" not in page[form:end] and "/delete" not in page[form:end]  # no nested forms
    return page[end:]


def test_the_contact_page_has_no_menu(me, anna):
    page = me.get("/contacts/a1").text
    for gone in ('class="menu"', "/settings/you", "/contacts/a1/delete", 'value="yes">Archive'):
        assert gone not in page


def test_the_edit_view_offers_all_actions(me, anna):
    part = actions(me)
    assert 'action="/contacts/a1/archive"' in part and 'name="archived" value="yes"' in part
    assert "/settings/you" not in part
    assert 'action="/contacts/a1/delete"' in part
    assert "Anna Muster will also disappear from your devices." in part and ">Delete Anna<" in part


def test_an_archived_contact_can_be_brought_back_or_deleted(me, anna, service):
    service.archive("a1", "Test")
    part = actions(me)
    assert 'name="archived" value="no">Bring back<' in part and 'value="yes">Archive<' not in part
    assert 'action="/contacts/a1/delete"' in part
    assert "Bring back" in me.get("/contacts/a1").text  # the line on the page stays


def test_you_cannot_archive_yourself(me, anna, service):
    service.set_me("a1")
    part = actions(me)
    assert "/archive" not in part and "/settings/you" not in part
    assert 'action="/contacts/a1/delete"' in part


@pytest.mark.parametrize("path", ["/new", "/new?me=yes"])
def test_a_new_contact_has_no_actions(me, path):
    page = me.get(path).text
    assert "/delete" not in page and "/archive" not in page and "/settings/you" not in page


def test_the_settings_choose_and_change_who_you_are(me, anna, service):
    page = me.get("/settings").text
    assert 'action="/settings/you"' in page and '<option value="a1">Anna Muster</option>' in page
    me.post("/settings/you", data={"uid": "a1"})
    assert '<option value="a1" selected>Anna Muster</option>' in me.get("/settings").text
    me.post("/settings/you", data={"uid": ""})
    assert not service.contact("a1")["me"]
