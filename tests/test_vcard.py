import pytest
from helpers import field, vcard

from peoplebase.vcard import InvalidInput, apply, as_dict, parse

FROM_PHONE = vcard(
    "a1",
    "Anna",
    "Muster",
    "item1.TEL:+49 111",
    "item1.X-ABLabel:Garden",
    "TEL;TYPE=CELL:+49 222",
    "EMAIL;TYPE=WORK:anna@example.org",
    "ADR;TYPE=HOME:;;Street 1;Aachen;;52062;Germany",
    "NICKNAME:Anni",
    "ORG:Sample GmbH",
    "TITLE:Carpenter",
    "BDAY:1990-05-06",
    "X-CUSTOM;X-A=b:stays\\, exactly so",
)


def test_reads_all_fields():
    assert as_dict(parse(FROM_PHONE)) == {
        "uid": "a1",
        "name": "Anna Muster",
        "first_name": "Anna",
        "middle_name": "",
        "last_name": "Muster",
        "nickname": "Anni",
        "company": "Sample GmbH",
        "job": "Carpenter",
        "birthday": "1990-05-06",
        "note": "",
        "circles": [],
        "contact_methods": [],
        "phones": [{"value": "+49 111", "label": "Garden"}, {"value": "+49 222", "label": "Mobile"}],
        "emails": [{"value": "anna@example.org", "label": "Work"}],
        "addresses": [
            {
                "street": "Street 1",
                "postal_code": "52062",
                "city": "Aachen",
                "po_box": "",
                "extra": "",
                "region": "",
                "country": "Germany",
                "label": "Home",
            }
        ],
        "photo": False,
    }


def test_new_card_contains_what_was_given():
    details = {
        "first_name": "Otto",
        "middle_name": "Karl",
        "last_name": "Sample; Son",
        "birthday": "--05-06",
        "phones": [{"value": "1", "label": "Mobile"}, {"value": "2", "label": "Cottage"}],
        "addresses": [{"street": "Street 1, Courtyard", "postal_code": "1", "city": "X", "label": "Work"}],
    }
    text = apply(None, {"uid": "new", **details})
    d = as_dict(parse(text))
    assert d["uid"] == "new" and d["name"] == "Otto Karl Sample; Son"
    assert d["birthday"] == "--05-06" and d["phones"] == details["phones"]
    assert d["addresses"][0]["street"] == "Street 1, Courtyard" and d["addresses"][0]["label"] == "Work"


def test_changing_leaves_everything_else_untouched():
    new = apply(FROM_PHONE, {"job": "Master"})
    before = {z.lower() for z in FROM_PHONE.splitlines()}
    afterwards = {z.lower() for z in new.splitlines()}
    assert before - afterwards == {"title:carpenter"}
    assert afterwards - before == {"title:master"}


def test_adding_and_reordering_numbers_keeps_labels():
    old = as_dict(parse(FROM_PHONE))["phones"]
    new = [{"value": "+49 333", "label": "Café Cologne"}, old[1], old[0]]
    assert as_dict(parse(apply(FROM_PHONE, {"phones": new})))["phones"] == new


def test_removing_a_number_removes_its_label_too():
    new = apply(FROM_PHONE, {"phones": []})
    assert "Garden" not in new and as_dict(parse(new))["phones"] == []
    assert "anna@example.org" in new


def test_changing_a_label():
    new = apply(
        FROM_PHONE,
        {"phones": [{"value": "+49 111", "label": "Work"}, {"value": "+49 222", "label": "Boat"}]},
    )
    assert as_dict(parse(new))["phones"] == [
        {"value": "+49 111", "label": "Work"},
        {"value": "+49 222", "label": "Boat"},
    ]


def test_empty_value_removes_the_field():
    new = apply(FROM_PHONE, {"birthday": "", "nickname": "", "company": ""})
    assert field(new, "BDAY") is None and field(new, "NICKNAME") is None and field(new, "ORG") is None


def test_changing_the_name_changes_the_display_name_too():
    assert as_dict(parse(apply(FROM_PHONE, {"last_name": "New"})))["name"] == "Anna New"


@pytest.mark.parametrize(
    "fields",
    [
        {"first_name": "", "last_name": "", "company": ""},
        {"birthday": "6.5.1990"},
        {"birthday": "1990-02-30"},
        {"phones": [{"value": "1\nEMAIL:evil@example.org"}]},
        {"phones": [{"value": ""}]},
        {"first_name": "A\r\nX:1"},
        {"unknown": "x"},
    ],
)
def test_nonsense_is_rejected(fields):
    with pytest.raises(InvalidInput):
        apply(FROM_PHONE, fields)


def test_apple_labels_become_readable():
    card = vcard("a1", "A", "B", "item1.TEL:1", "item1.X-ABLabel:_$!<Mobile>!$_")
    assert as_dict(parse(card))["phones"] == [{"value": "1", "label": "Mobile"}]
