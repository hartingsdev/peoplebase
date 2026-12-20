"""What a line in the history changed, field by field, in the words of the app."""

import base64
import io

import pytest
from helpers import vcard
from PIL import Image
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401

from peoplebase.changes import as_text

ACTOR = "Test"


def changes(service, uid=None):
    """What the newest line in the history changed."""
    return as_text(service.history(uid, changes=True)[0]["changes"])


def picture():
    image = io.BytesIO()
    Image.new("RGB", (9, 9), "teal").save(image, "PNG")
    return image.getvalue()


@pytest.fixture
def greta(service):
    return service.create(
        {
            "first_name": "Greta",
            "last_name": "Voss",
            "birthday": "1984-06-09",
            "phones": [{"value": "+49 241 5550108", "label": "Mobile"}],
            "circles": ["Choir", "Friends"],
        },
        ACTOR,
    )


def test_a_changed_value_shows_before_and_after(service, greta):
    service.update(greta, {"phones": [{"value": "+49 241 5550199", "label": "Mobile"}]}, None, ACTOR)
    assert changes(service) == ["Phone: +49 241 5550108 → +49 241 5550199"]
    service.update(greta, {"birthday": "1985-06-09"}, None, ACTOR)
    assert changes(service) == ["Birthday: 9 June 1984 → 9 June 1985"]


def test_a_changed_label_is_shown_with_the_value(service, greta):
    service.update(greta, {"phones": [{"value": "+49 241 5550108", "label": "Work"}]}, None, ACTOR)
    assert changes(service) == ["Phone: +49 241 5550108 (Mobile) → +49 241 5550108 (Work)"]


def test_added_and_removed_values(service, greta):
    service.update(greta, {"nickname": "Gigi", "circles": ["Friends", "Neighbours"]}, None, ACTOR)
    assert changes(service) == ["Nickname: Gigi added", "Circles: Choir removed, Neighbours added"]
    service.update(greta, {"nickname": ""}, None, ACTOR)
    assert changes(service) == ["Nickname: Gigi removed"]


def test_details_kept_outside_the_card_use_the_words_of_the_app(service, greta):
    dora = service.create({"first_name": "Dora", "last_name": "Test"}, ACTOR)
    service.update(greta, {"met_through": dora, "gender": "f", "deceased": True}, None, ACTOR)
    assert changes(service) == ["Met through: Dora Test added", "Gender: female added", "Deceased: no → yes"]


def test_a_long_text_is_shown_whole_before_and_after(service, greta):
    first = "Sings alto in the choir.\nLikes long walks."
    service.update(greta, {"note": first}, None, ACTOR)
    service.update(greta, {"note": first + "\nAllergic to nuts."}, None, ACTOR)
    (group,) = service.history(greta, changes=True)[0]["changes"]
    (change,) = group["changes"]
    assert change["field"] == "Note" and change["shape"] == "text"
    assert (change["before"], change["after"]) == (first, first + "\nAllergic to nuts.")


def test_photo_added_and_removed(service, greta):
    service.set_photo(greta, picture(), ACTOR)
    assert changes(service) == ["Photo: added"]
    service.set_photo(greta, None, ACTOR)
    assert changes(service) == ["Photo: removed"]


def test_a_new_contact_shows_what_it_contains(service, greta):
    assert changes(service, greta) == [
        "First name: Greta",
        "Last name: Voss",
        "Birthday: 9 June 1984",
        "Phone: +49 241 5550108 (Mobile)",
        "Circles: Choir, Friends",
    ]


DEVICE_CARD = [
    "BEGIN:VCARD",
    "VERSION:3.0",
    "PRODID:-//Phone//1.0//EN",
    "UID:g1",
    "FN:Greta Voss",
    "N:Voss;Greta;;;",
    "TEL;TYPE=CELL:+49 241 5550108",
    "EMAIL;TYPE=INTERNET,HOME:greta@example.org",
    "CATEGORIES:Choir,Friends",
    "SORT-STRING:Voss",
    "REV:2026-12-01T10:00:00Z",
    "END:VCARD",
    "",
]


def test_what_devices_change_on_their_own_is_not_a_change(service, phone):
    phone.put("g1.vcf", "\r\n".join(DEVICE_CARD), new=True)
    lines = list(DEVICE_CARD)
    lines[2] = "PRODID:-//eM Client//9.2//EN"
    lines[6], lines[7] = "EMAIL;TYPE=home,internet:greta@example.org", "TEL;TYPE=cell:+49 241 5550108"
    lines[8] = "CATEGORIES:Friends,Choir"
    lines[9:11] = ["REV:2026-12-20T08:30:00Z"]
    phone.put("g1.vcf", "\r\n".join(lines), phone.etag("g1.vcf"))
    entry = service.history("g1", changes=True)[0]
    assert entry["changes"] == []


def test_details_the_app_does_not_show_are_one_line(service, pc):
    pc.put("g1.vcf", vcard("g1", "Greta", "Voss", "X-OFFICE:Room 12"), new=True)
    pc.put("g1.vcf", vcard("g1", "Greta", "Voss", "X-OFFICE:Room 14"), pc.etag("g1.vcf"))
    assert changes(service, "g1") == ["Other details: changed"]


def test_a_name_of_its_own_is_shown_when_the_parts_stay(service, pc):
    pc.put("g1.vcf", vcard("g1", "Greta", "Voss"), new=True)
    pc.put("g1.vcf", vcard("g1", "Greta", "Voss").replace("FN:Greta Voss", "FN:Mum"), pc.etag("g1.vcf"))
    assert changes(service, "g1") == ["Name: Greta Voss → Mum"]


def test_entries_show_their_fields(service, greta):
    service.set_entry(greta, "gift", {"title": "Songbook", "value": "25 €"}, ACTOR)
    assert changes(service) == ["Idea: Songbook", "Price: 25 €"]
    (entry,) = service.contact(greta)["entries"]["gift"]
    service.set_entry(greta, "gift", {"title": "Songbook", "value": "30 €", "done": True}, ACTOR, entry["id"])
    assert changes(service) == ["Price: 25 € → 30 €", "Already given: no → yes"]


def test_a_moment_shows_who_was_there(service, greta):
    ben = service.create({"first_name": "Ben", "last_name": "Muster"}, ACTOR)
    details = {"value": "meetup", "title": "Rehearsal", "date": "2026-12-03", "people": [ben]}
    service.set_entry(greta, "moment", details, ACTOR)
    assert changes(service) == [
        "What was it?: Met up",
        "Title: Rehearsal",
        "When: 3 December 2026",
        "Who was there?: Ben Muster, Greta Voss",
    ]


def test_a_changed_relationship_shows_its_period(service, greta):
    ben = service.create({"first_name": "Ben", "last_name": "Muster"}, ACTOR)
    service.set_relationship(ben, "friend", greta, ACTOR)
    assert changes(service, ben) == []
    service.set_relationship(ben, "friend", greta, ACTOR, since="2014")
    assert changes(service, ben) == ["Since: 2014 added"]


def test_a_merge_shows_what_happened_to_whom(service, greta):
    other = service.create(
        {"first_name": "Greta", "last_name": "Voss", "emails": [{"value": "greta@example.org"}]}, ACTOR
    )
    ben = service.create({"first_name": "Ben", "last_name": "Muster"}, ACTOR)
    service.set_relationship(ben, "friend", other, ACTOR)
    service.merge(greta, other, {}, ACTOR)
    groups = service.history(greta, changes=True)[0]["changes"]
    assert [(g["name"], g["text"].split(":")[0]) for g in groups] == [
        ("Greta Voss", ""),
        ("Greta Voss", "Contact deleted"),
        ("", "Relationship removed"),
        ("", "Relationship added"),
    ]
    assert as_text(groups[:1]) == ["Greta Voss: Email: greta@example.org added"]


def test_renaming_a_circle_lists_everyone_once(service, greta):
    service.create({"first_name": "Anna", "last_name": "Muster", "circles": ["Choir"]}, ACTOR)
    service.rename_circle("Choir", "Chamber choir", ACTOR)
    assert changes(service) == ["Anna Muster, Greta Voss: Circles: Choir removed, Chamber choir added"]


def test_without_asking_for_them_there_are_no_changes(service, greta):
    assert "changes" not in service.history(greta)[0]


def test_the_history_page_folds_the_changes(me, service, greta):
    service.update(greta, {"phones": [{"value": "+49 241 5550199", "label": "Mobile"}]}, None, ACTOR)
    page = me.get("/history").text
    assert page.count('<details class="changes"') == 2
    assert "+49 241 5550108" in page and "+49 241 5550199" in page


def test_the_history_page_shows_both_versions_of_a_long_text(me, service, greta):
    service.update(greta, {"note": "Sings alto.\nLikes walks."}, None, ACTOR)
    service.update(greta, {"note": "Sings soprano.\nLikes walks."}, None, ACTOR)
    page = me.get("/history").text
    assert "Sings alto." in page and "Sings soprano." in page


def test_photos_are_not_shown_as_text(me, service, greta):
    service.set_photo(greta, picture(), ACTOR)
    photo = base64.b64encode(service.photo(greta)).decode()
    assert photo[:40] not in me.get("/history").text


def test_what_changed_can_be_folded_again(browser, service):  # noqa: F811
    uid = service.create({"first_name": "Anna"}, "Test")
    service.update(uid, {"job": "Pilot"}, None, "Test")
    browser.goto("/history")
    details = browser.locator(".rows details").first
    details.locator("summary").click()
    expect(details).to_have_attribute("open", "")
    details.locator("summary").click()
    expect(details).not_to_have_attribute("open", "")


def test_older_changes_are_a_page_further(me, service):
    uid = service.create({"first_name": "Anna"}, "Test")
    for n in range(105):
        service.update(uid, {"job": f"Job {n}"}, None, "Test")
    page = me.get("/history").text
    assert "Job 104" in page and ">Job 0<" not in page and "Older changes" in page
    older = page.split('class="more-history" href="')[1].split('"')[0]
    page = me.get(older.replace("&amp;", "&")).text
    assert ">Job 0<" in page and "Job 104" not in page and "Older changes" not in page


def test_every_day_can_be_folded_like_the_deleted_contacts(browser, service):  # noqa: F811
    service.create({"first_name": "Anna"}, "Test")
    browser.goto("/history")
    day = browser.locator("details.day").first
    expect(day).to_have_attribute("open", "")
    expect(day.locator(".change")).to_have_count(1)
    day.locator("> summary").click()
    expect(day.locator(".change")).to_be_hidden()
