"""Nothing a device knows about a contact may get lost when it is edited here.

The cards are written the way eM Client 11 and DAVx5 (4.5, with ez-vcard) really write them."""

import io
import re

import pytest
from helpers import read_form, vcard
from PIL import Image

from peoplebase.vcard import apply, as_dict, merge, parse, photo, set_photo

EM_CLIENT = vcard(
    "a1",
    "Cem",
    "Beispiel",
    "PRODID:-//MailClient.VObject/11.0.1841.0",
    "ADR;TYPE=HOME:;;Street 1;Town;;12345;Germany",
    "ADR;TYPE=HOME:;;Street 2;Town;;12345;Germany",
    "ADR;TYPE=WORK:;;Street 3;Town;;12345;Germany",
    "BDAY:20000229",
    "CATEGORIES:Hot Contacts",
    "EMAIL;TYPE=PREF:cem@example.org",
    "EMAIL;TYPE=WORK:work@example.org",
    "NICKNAME:Cemi",
    "NOTE:One\\, two\\nthree 🎉 שלום",
    "OFFICE:Office",
    "ORG:Example;Research",
    "REV:2026-12-19T22:43:28Z",
    "SORT-STRING:Beispiel\\, Cem",
    "TEL;TYPE=CELL:012",
    "TEL;TYPE=WORK:0123",
    "TEL;TYPE=SECR:01234",
    "TITLE:Engineer",
    "URL:https://one.example.org",
    "URL:https://two.example.org",
    "X-MS-MANAGER:Dora",
    "X-MS-SPOUSE:Eda",
)
DAVX5 = vcard(
    "a1",
    "Cem",
    "Beispiel",
    "PRODID:+//IDN bitfire.at//DAVx5/4.5 ez-vcard/0.12.2",
    "X-PHONETIC-FIRST-NAME:Dschem",
    "NICKNAME;TYPE=x-short-name:Cemi",
    "CATEGORIES:Choir,Family",
    "ORG:Example;Research / Team 2",
    "TITLE:Engineer",
    "ROLE:Tests things\\, mostly",
    "item1.X-ABLabel:Boat",
    "item1.TEL;TYPE=pref:1",
    "item2.X-ABLabel:Boat",
    "item2.TEL:2",
    "TEL;TYPE=x-assistant:3",
    "TEL;TYPE=fax,work:4",
    "TEL;TYPE=cell,work:5",
    "EMAIL;TYPE=x-mobile:cem@example.org",
    "IMPP:signal:+49%20170%201",
    "IMPP;TYPE=home:whatsapp:+491702",
    "URL;TYPE=x-homepage:https://example.org/a\\,b",
    "ADR;TYPE=home:Box 9;c/o Otto;Street 1,Courtyard;Town;;12345;Germany",
    "BDAY;X-APPLE-OMIT-YEAR=1604:1604-05-06",
    "item3.X-ABLabel:_$!<Anniversary>!$_",
    "item3.X-ABDATE:2010-05-06",
    "item4.X-ABLabel:_$!<Father>!$_",
    "item4.X-ABRELATEDNAMES:Otto",
    "REV:2026-12-19T22:43:28Z",
).replace("N:Beispiel;Cem;;;", "N:Beispiel;Cem;Maria,Luise;Dr.,med.;")


def lines(text: str) -> list[str]:
    return parse(text).serialize().replace("\r\n ", "").splitlines()


def changed(before: str, after: str) -> tuple[list[str], list[str]]:
    """The lines that are gone and the ones that are new."""
    old, new = lines(before), lines(after)
    return [z for z in old if z not in new], [z for z in new if z not in old]


@pytest.mark.parametrize("card", [EM_CLIENT, DAVX5], ids=["eM Client", "DAVx5"])
def test_saving_the_same_values_changes_nothing(card):
    values = as_dict(parse(card))
    for field in values.keys() - {"uid", "name", "photo"}:
        assert lines(apply(card, {field: values[field]})) == lines(card), field


# --- Several values that look the same ---


def test_removing_one_of_two_numbers_with_the_same_label():
    phones = as_dict(parse(DAVX5))["phones"]
    new = apply(DAVX5, {"phones": [phones[0], *phones[2:]]})
    assert changed(DAVX5, new) == (["item2.TEL:2", "item2.X-ABLABEL:Boat"], [])
    new = apply(DAVX5, {"phones": phones[1:]})
    assert changed(DAVX5, new) == (["item1.TEL;TYPE=pref:1", "item1.X-ABLABEL:Boat"], [])


def test_removing_one_of_two_equal_numbers_keeps_the_right_one():
    card = vcard("a1", "A", "B", "TEL;TYPE=HOME,PREF:1", "TEL;TYPE=WORK,SECR:1")
    new = apply(card, {"phones": [{"value": "1", "label": "Work"}]})
    assert changed(card, new) == (["TEL;TYPE=HOME,PREF:1"], [])


def test_merging_keeps_both_labels_with_the_same_text():
    other = vcard("b2", "Cem", "Beispiel", "item1.X-ABLabel:Boat", "item1.TEL:9")
    phones = as_dict(parse(merge(DAVX5, other, set())[0]))["phones"]
    assert {"value": "9", "label": "Boat"} in phones


def test_merging_keeps_the_same_name_with_another_label():
    other = vcard("b2", "Cem", "Beispiel", "item1.X-ABLabel:_$!<Friend>!$_", "item1.X-ABRELATEDNAMES:Otto")
    new = lines(merge(DAVX5, other, set())[0])
    assert sum("X-ABRELATEDNAMES:Otto" in z for z in new) == 2
    assert sum("Friend" in z for z in new) == 1


# --- Addresses ---


def test_the_second_line_of_a_street_from_the_phone_stays_a_line():
    """DAVx5 writes the lines as a list, with a comma in between."""
    (address,) = as_dict(parse(DAVX5))["addresses"]
    assert address["street"] == "Street 1\nCourtyard"
    new = apply(DAVX5, {"addresses": [{**address, "city": "New"}]})
    assert [z for z in changed(DAVX5, new)[1] if "ADR" in z] == [
        "ADR;TYPE=home:Box 9;c/o Otto;Street 1,Courtyard;New;;12345;Germany"
    ]
    new = apply(DAVX5, {"addresses": [{**address, "street": "Street 2\nRear, left"}]})
    assert "ADR;TYPE=home:Box 9;c/o Otto;Street 2\\nRear\\, left;Town;;12345;Germany" in lines(new)


def test_changed_address_drops_the_old_one_written_out():
    """Phones show the text in LABEL instead of the parts."""
    card = vcard("a1", "A", "B", 'ADR;TYPE=home;LABEL="Street 1\\nTown":;;Street 1;Town;;;')
    (address,) = as_dict(parse(card))["addresses"]
    new = apply(card, {"addresses": [{**address, "street": "Street 2"}]})
    assert "ADR;TYPE=home:;;Street 2;Town;;;" in lines(new)


# --- What the app doesn't know, down to the last character ---


@pytest.mark.parametrize(
    "line",
    [
        "GENDER:M;he\\, him",
        "CLIENTPIDMAP:1;urn:uuid:53e374d9-337e-4727-8803-a1e9c14e0556",
        "OFFICE:Building 2;Room 5,left",
        "ROLE:Tests things\\, mostly",
        "NICKNAME:Anni\\, the great,Ani",
        "PHOTO:data:image/jpeg;base64,/9j/4AAQSkZJRg==",
        "LOGO;ENCODING=b;TYPE=PNG:iVBORw0KGgo=",
        "X-ABDATE;X-APPLE-OMIT-YEAR=1604:1604-05-06",
        "RELATED;TYPE=friend;VALUE=text:Otto\\; Eda",
    ],
)
def test_lines_stay_as_the_device_wrote_them(pc, service, line):
    pc.put("a1.vcf", vcard("a1", "Anna", "Muster", line), new=True)
    assert line in lines(pc.get("/me/contacts/a1.vcf").text)
    service.update("a1", {"job": "Cook"}, None, "Test")
    assert line in pc.get("/me/contacts/a1.vcf").text.replace("\r\n ", "").splitlines()


def test_a_nickname_with_a_comma_is_one_nickname():
    """Phones keep only the last one of several."""
    new = apply(EM_CLIENT, {"nickname": "Cemi, the great"})
    assert "NICKNAME:Cemi\\, the great" in lines(new)
    assert as_dict(parse(new))["nickname"] == "Cemi, the great"


def test_a_photo_in_a_card_of_version_4_is_shown(service, pc):
    pc.put("a1.vcf", vcard("a1", "A", "B", "PHOTO:data:image/jpeg;base64,/9j/4AA=").replace("3.0", "4.0"))
    assert service.photo("a1") == b"\xff\xd8\xff\xe0\x00"


# --- Contact methods ---


def test_contact_methods_from_the_phone_are_readable():
    assert as_dict(parse(DAVX5))["contact_methods"] == [
        {"value": "https://example.org/a,b", "label": ""},
        {"value": "+49 170 1", "label": "Signal"},
        {"value": "+491702", "label": "WhatsApp"},
    ]


def test_changed_contact_methods_keep_what_the_device_knows():
    methods = as_dict(parse(DAVX5))["contact_methods"]
    for method, value in zip(methods, ("https://example.org/c", "+49 171", "+491712"), strict=True):
        method["value"] = value
    assert changed(DAVX5, apply(DAVX5, {"contact_methods": methods}))[1] == [
        "IMPP:signal:+49%20171",
        "IMPP;TYPE=home:whatsapp:+491712",
        "URL;TYPE=x-homepage:https://example.org/c",
    ]


def test_relabelled_website_keeps_its_line():
    card = vcard("a1", "A", "B", "URL;TYPE=WORK,PREF:https://example.org/a")
    new = apply(card, {"contact_methods": [{"value": "https://example.org/a", "label": "Home"}]})
    assert changed(card, new)[1] == ["URL;TYPE=PREF,HOME:https://example.org/a"]


@pytest.mark.parametrize(
    "label, value, line",
    [
        ("Signal", "+49 170 1", "IMPP;X-SERVICE-TYPE=Signal:signal:+49%20170%201"),
        ("Discord", "zoë#12 50%", "IMPP;X-SERVICE-TYPE=Discord:discord:zo%C3%AB%2312%2050%25"),
        ("3CX", "12", "IMPP;X-SERVICE-TYPE=3CX:cx:12"),
        ("Matrix", "@anna:example.org", "IMPP;X-SERVICE-TYPE=Matrix:matrix:@anna:example.org"),
    ],
)
def test_contact_method_is_a_valid_address(label, value, line):
    """DAVx5 hides an address with a space and cuts it off at a #."""
    card = apply(vcard("a1"), {"contact_methods": [{"value": value, "label": label}]})
    assert line in lines(card)
    assert as_dict(parse(card))["contact_methods"] == [{"value": value, "label": label}]


# --- Names ---


def test_new_last_name_leaves_the_other_parts_alone():
    card = DAVX5.replace("FN:Cem Beispiel", "FN:Dr. med. Cem Maria Luise Beispiel")
    assert changed(card, apply(card, {"last_name": "New"}))[1] == [
        "FN:Dr. med. Cem Maria Luise New",
        "N:New;Cem;Maria,Luise;Dr.,med.;",
    ]


@pytest.mark.parametrize(
    "display, fields, expected",
    [
        ("Mum", {"last_name": "New"}, "Mum"),
        ("Mum", {"first_name": "Eda", "last_name": "New"}, "Mum"),
        ("Muster, Anna", {"last_name": "New"}, "New, Anna"),
        ("Muster, Anna", {"first_name": "Muster", "last_name": "Anna"}, "Anna, Muster"),
        ("Anna Muster (Choir)", {"last_name": "New"}, "Anna New (Choir)"),
        ("Muster, Anna", {"last_name": ""}, "Anna"),
        ("Muster, Anna", {"middle_name": "Eda"}, "Anna Eda Muster"),
        ("A. Muster", {"first_name": "Eda"}, "Eda Muster"),
        ("Anna Muster", {"last_name": "New"}, "Anna New"),
    ],
)
def test_name_the_device_displays_differently(display, fields, expected):
    """eM Client can show "Muster, Anna", and on every device you can call someone "Mum"."""
    card = vcard("a1").replace("FN:Anna Muster", "FN:" + display.replace(",", "\\,"))
    assert as_dict(parse(apply(card, fields)))["name"] == expected


def test_a_name_replaces_what_was_only_a_stopgap():
    """Phones use the email as the name if there is nothing else."""
    card = vcard("a1", "", "", "EMAIL:anna@example.org").replace("FN: ", "FN:anna@example.org")
    assert as_dict(parse(apply(card, {"first_name": "Anna"})))["name"] == "Anna"


@pytest.mark.parametrize(
    "fields, name",
    [
        ({"company": "New"}, "New"),
        ({"department": "Sales"}, "Example"),
        ({"first_name": "Anna"}, "Anna"),
        ({"job": "Cook"}, "Example / Research"),
    ],
)
def test_company_as_the_phone_names_it(fields, name):
    """DAVx5 joins company and department for a contact without a name."""
    card = vcard("a1", "", "", "ORG:Example;Research").replace("FN: ", "FN:Example / Research")
    assert as_dict(parse(apply(card, fields)))["name"] == name


def test_person_displayed_as_their_company():
    card = vcard("a1", "Anna", "Muster", "ORG:Example").replace("FN:Anna Muster", "FN:Example")
    new = as_dict(parse(apply(card, {"company": "New"})))
    assert (new["name"], new["first_name"]) == ("New", "Anna")


# --- Several lines of something the app shows once ---


def test_removing_a_value_removes_only_the_one_that_was_shown():
    card = vcard(
        "a1", "A", "B", "item1.TITLE:Cook", "item1.X-ABLabel:Job", "TITLE:Pilot", "ORG:One", "ORG:Two"
    )
    new = apply(card, {"job": "", "company": ""})
    assert changed(card, new) == (["ORG:One", "item1.TITLE:Cook", "item1.X-ABLABEL:Job"], [])
    assert as_dict(parse(new))["job"] == "Pilot"


def test_merging_keeps_all_levels_of_the_company():
    ours, other = (
        vcard("a1", "Cem", "Beispiel"),
        vcard("b2", "Cem", "Beispiel", "ORG:Example;Research;Team 2"),
    )
    assert "ORG:Example;Research;Team 2" in lines(merge(ours, other, {"company", "department"})[0])


# --- Other versions ---


def version_4(*more: str) -> str:
    return vcard("a1", "Anna", "Muster", *more).replace("VERSION:3.0", "VERSION:4.0")


def test_version_4_stays_valid():
    card = version_4("BDAY:--0506", 'TEL;VALUE=uri;PREF=1;TYPE="voice,cell":tel:+49-170-1')
    values = as_dict(parse(card))
    assert values["birthday"] == "--05-06"
    assert values["phones"] == [{"value": "+49-170-1", "label": "Mobile"}]
    assert lines(apply(card, {"phones": values["phones"]})) == lines(card)
    assert 'TEL;PREF=1;TYPE="voice,cell":+49 171' in lines(
        apply(card, {"phones": [{"value": "+49 171", "label": "Mobile"}]})
    )
    assert "BDAY:--0507" in lines(apply(card, {"birthday": "--05-07"}))
    assert "BDAY:19900506" in lines(apply(card, {"birthday": "1990-05-06"}))
    with_photo = set_photo(card, b"\xff\xd8\xff\xe0\x00")
    assert "PHOTO:data:image/jpeg;base64,/9j/4AA=" in lines(with_photo)
    assert photo(parse(with_photo)) == b"\xff\xd8\xff\xe0\x00"


def test_types_of_version_2_1_count_too():
    card = vcard("a1", "A", "B", "TEL;CELL;PREF:1").replace("VERSION:3.0", "VERSION:2.1")
    assert as_dict(parse(card))["phones"] == [{"value": "1", "label": "Mobile"}]
    new = apply(card, {"phones": [{"value": "1", "label": "Work"}]})
    assert as_dict(parse(new))["phones"] == [{"value": "1", "label": "Work"}]
    assert "PREF" in changed(card, new)[1][0]


def test_devices_are_offered_version_3_only(pc):
    """DAVx5 writes version 4.0 as soon as it is offered, and Radicale does that with vobject 1.0. Whoever
    updates vobject has to try that with both programs first: eM Client writes version 3.0."""
    answer = pc.propfind("/me/contacts/", fields="<CR:supported-address-data/>").text
    assert 'version="3.0"' in answer and 'version="4.0"' not in answer


# --- The whole way: the form in the browser and back to the device ---


CARDS = pytest.mark.parametrize("card", [EM_CLIENT, DAVX5], ids=["eM Client", "DAVx5"])
PATH = "/me/contacts/a1.vcf"


def send_back(device):
    """Like a device that fetched the contact and saves it without a change."""
    assert device.put("a1.vcf", device.get(PATH).text, etag=device.etag("a1.vcf")).status_code == 204


@CARDS
@pytest.mark.parametrize(
    "field, value, allowed",
    [
        ("job", "Cook", "TITLE"),
        ("nickname", "New", "NICKNAME"),
        ("company", "New", "ORG"),
        ("department", "New", "ORG"),
        ("note", "a\r\nb", "NOTE"),
        ("year", "1996", "BDAY"),
        ("new_circle", "Band, big", "CATEGORIES"),
        ("last_name", "New", "FN N SORT-STRING"),
        ("phone_value", "+49 999", "TEL"),
        ("email_value", "new@example.org", "EMAIL"),
        ("address_city", "New", "ADR"),
        ("contact_method_value", "https://new.example.org", "URL"),
    ],
)
def test_one_change_in_the_browser_changes_one_line(me, pc, service, card, field, value, allowed):
    pc.put("a1.vcf", card, new=True)
    stored = pc.get(PATH).text
    form = read_form(me.get("/contacts/a1/edit").text)
    form[field] = [value, *form.get(field, [])[1:]]
    assert me.post("/contacts/a1/edit", data=form).status_code == 200
    gone, new = changed(stored, pc.get(PATH).text)
    assert new and len(new) == len(allowed.split()) - ("SORT-STRING" in allowed)
    names = {re.match(r"(?:item\d+\.)?([\w-]+)", z)[1] for z in gone + new}
    assert names <= {*allowed.split()}

    before = len(service.history())
    send_back(pc)
    assert len(service.history()) == before and len(service.contacts()) == 1


@CARDS
def test_restoring_brings_back_every_line(pc, service, card):
    pc.put("a1.vcf", card, new=True)
    stored = pc.get(PATH).text
    service.update("a1", {"last_name": "New", "phones": [], "company": "X", "circles": []}, None, "Test")
    service.restore(service.history()[0]["id"], "Test")
    assert pc.get(PATH).text == stored
    send_back(pc)
    assert len(service.history()) == 3


@CARDS
def test_the_photo_is_the_only_thing_a_new_photo_changes(pc, service, card):
    pc.put("a1.vcf", card, new=True)
    stored = pc.get(PATH).text
    picture = io.BytesIO()
    Image.new("RGB", (600, 600), "red").save(picture, "PNG")
    service.set_photo("a1", picture.getvalue(), "Test")
    gone, new = changed(stored, pc.get(PATH).text)
    assert gone == [] and [z.split(":")[0] for z in new] == ["PHOTO;ENCODING=b;TYPE=JPEG"]
    send_back(pc)
    assert len(service.history()) == 2


def test_merging_loses_nothing_of_either_device(pc, service):
    pc.put("a1.vcf", EM_CLIENT, new=True)
    pc.put("b2.vcf", DAVX5.replace("UID:a1", "UID:b2"), new=True)
    service.merge("a1", "b2", {"birthday": "2000-02-29", "department": "Research"}, "Test")
    text = "\n".join(lines(pc.get(PATH).text))
    for value in ("Office", "Dora", "Eda", "Dschem", "Tests things", "2010-05-06", "Otto", "whatsapp:"):
        assert value in text
    phones = {(p["value"], p["label"]) for p in service.contact("a1")["phones"]}
    assert {("01234", ""), ("1", "Boat"), ("2", "Boat"), ("4", "Fax")} <= phones
