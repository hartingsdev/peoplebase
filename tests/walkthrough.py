"""A data set in which everything occurs once, and a walk through all pages and messages.

The values are made up and recognisable by their words (OWN_WORDS). Everything else that a page shows
has to come from the texts of the interface.
"""

import io
from datetime import UTC, date, datetime, timedelta

from helpers import read_form
from PIL import Image

ACTOR = "Browser"
OWN_WORDS = (
    *("Zora", "Quill", "Yan", "Quux", "Wim", "Vex", "Plonk", "Fnord", "Blip", "Grault", "Garply"),
    *("Waldo", "Xyzzy", "Corge", "Thud", "Signal", "Phonix", "Sonde", "Krill", "Immich", "photos", "example"),
)


def populate(v, store) -> dict[str, str]:
    """Creates the data set and returns the UIDs."""
    soon = date.today() + timedelta(days=1)
    upcoming = f"{soon.year - 43}-{soon:%m-%d}" if (soon.month, soon.day) != (2, 29) else "1980-02-28"
    address = {"street": "Xyzzy 1", "postal_code": "1", "city": "Corge", "country": "Thud"}
    uid = {
        "yan": v.create({"first_name": "Yan", "gender": "m", "birthday": "--05-06"}, ACTOR),
        "wim": v.create({"first_name": "Wim", "deceased": True, "death_date": "2020-03"}, "Phonix"),
        "vex": v.create({"first_name": "Vex"}, "AI (OAuth)"),
        "blip": v.create({"first_name": "Blip", "birthday": "~1980"}, "Phonix"),
        "thud": v.create({"first_name": "Thud", "birthday": f"{date.today().year - 1}-01-01"}, "Phonix"),
    }
    uid["zora"] = v.create(
        {
            "first_name": "Zora",
            "last_name": "Quill",
            "nickname": "Quux",
            "job": "Plonk",
            "company": "Fnord",
            "department": "Blip",
            "birthday": upcoming,
            "gender": "f",
            "note": "Grault",
            "how_met": "Garply",
            "met_on": "1.9.2014",
            "met_place": "Corge",
            "met_through": uid["yan"],
            "food": "Blip",
            "circles": ["Waldo"],
            "phones": [{"value": "1", "label": "Mobile"}, {"value": "2", "label": "Work"}, {"value": "3"}],
            "emails": [{"value": "zora@example.org", "label": "Home"}, {"value": "q@example.org"}],
            "addresses": [{**address, "label": "Home"}, address],
            "contact_methods": [
                {"value": "https://example.org", "label": ""},
                {"value": "@zora", "label": "Signal"},
            ],
        },
        ACTOR,
    )
    z = uid["zora"]
    v.set_relationship(uid["yan"], "child", z, ACTOR, "2015")
    v.set_relationship(uid["wim"], "friend", z, ACTOR, "2001", "Mar 2010")
    v.set_relationship(uid["thud"], "colleague", z, ACTOR, until="2012")
    v.set_relationship(
        uid["thud"], "partner", uid["yan"], ACTOR, f"{int(upcoming[:4]) + 33}{upcoming[4:]}"
    )  # ten years tomorrow
    v.set_relationship(uid["wim"], "colleague", uid["yan"], ACTOR)
    v.remove_relationship(store.relationships()[-1]["id"], ACTOR)
    v.set_entry(z, "note", {"text": "Waldo", "date": "2014"}, ACTOR)
    v.set_entry(
        z,
        "moment",
        {"title": "Garply", "text": "Grault", "place": "Corge", "people": [uid["yan"], uid["wim"]]},
        ACTOR,
    )
    before = date.today().replace(day=min(date.today().day, 28))
    for years in (0, 1, 3):
        v.set_entry(
            uid["wim"],
            "moment",
            {"title": "Waldo", "date": before.replace(year=before.year - years).isoformat()},
            ACTOR,
        )
    v.set_entry(uid["blip"], "moment", {"title": "Blip", "date": "2020-01", "text": "Thud"}, ACTOR)
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    for kind in ("call", "message", "other", "meetup", "call"):
        v.set_entry(z, "moment", {"value": kind, "date": yesterday}, ACTOR)
    v.set_entry(z, "event", {"title": "Xyzzy", "date": "9.2014", "text": "Corge"}, ACTOR)
    v.set_entry(z, "gift", {"title": "Blip", "value": "20", "done": True}, ACTOR)
    v.set_entry(z, "pet", {"title": "Krill", "value": "Thud"}, ACTOR)
    v.set_entry(z, "link", {"title": "Immich", "value": "https://photos.example.org/1"}, ACTOR)
    v.set_entry(z, "pet", {"title": "Grault"}, ACTOR)
    v.remove_entry(z, v.contact(z)["entries"]["pet"][-1]["id"], ACTOR)
    v.update(z, {"job": "Sonde", "phones": v.contact(z)["phones"][:2]}, None, "Phonix")
    v.update(z, {"skipped": True, "food": "Krill"}, None, "Phonix")
    gone = v.create({"first_name": "Vex", "last_name": "Krill"}, ACTOR)
    v.delete(gone, ACTOR)
    for kind in ("dav", "api", "api-read"):
        store.create_key("Sonde", kind, 30)
    with store.db() as db:
        for kind, days in (("dav", -3), ("api", 5), ("api-read", 60)):
            end = (datetime.now(UTC) + timedelta(days=days)).isoformat(timespec="seconds")
            db.execute("UPDATE access_key SET expires = ? WHERE name = 'Sonde' AND kind = ?", (end, kind))
    return uid


def visit(http, uid: dict[str, str]) -> dict[str, object]:
    """All pages that can be viewed."""
    z = f"/contacts/{uid['zora']}"
    paths = {
        "home": "/",
        "home_day": f"/?day={date.today().isoformat()}",
        "people": "/people",
        "person": z,
        "network": "/network",
        "calendar": "/calendar",
        "new": "/new",
        "new_me": "/new?me=yes",
        "selected": f"/network?person={uid['zora']}",
        "edit": z + "/edit",
        "history": "/history",
        "settings": "/settings",
        "about": "/about",
        "nobody": "/people?search=qqq",
        "open": "/people?view=to-complete",
        "birthdays": "/people?view=birthdays",
        "circle": "/people?circle=Waldo",
        "empty_circle": "/people?circle=Thud",
        "year_old": f"/contacts/{uid['thud']}",
        "deceased": f"/contacts/{uid['wim']}",
        "year_estimated": f"/contacts/{uid['blip']}",
        "edit_estimated": f"/contacts/{uid['blip']}/edit",
        "unknown": "/contacts/missing",
        "without_photo": z + "/photo",
    }
    return {name: http.get(path) for name, path in paths.items()}


def trigger(http, v, uid: dict[str, str]) -> dict[str, object]:
    """All messages that submitting a form can trigger."""
    z = f"/contacts/{uid['zora']}"

    def version(who="zora"):
        return v.contact(uid[who])["version"]

    def field(**details):
        return http.post(z + "/field", data={"version": version(), **details})

    def edit(**details):
        f = read_form(http.get(z + "/edit").text)
        return http.post(z + "/edit", data=f | details)

    def conflict():
        f = read_form(http.get(z + "/edit").text)
        new = {"deceased": True, "birthday": "--05-06", "gender": "", "met_on": "2015"}
        v.update(uid["zora"], {**new, "circles": [], "death_date": "2020"}, None, "Phonix")
        response = http.post(z + "/edit", data=f)
        v.restore(v.history()[0]["id"], ACTOR)
        return response

    def entry(**details):
        return http.post(z + "/entries", data=details, headers={"X-Fragment": "person"})

    def relationship(of, person, kind, **period):
        return http.post(
            f"/contacts/{uid[of]}/relationships", data={"person": uid[person], "kind": kind, **period}
        )

    image = io.BytesIO()
    Image.new("RGB", (9, 9), "red").save(image, "JPEG")
    link = v.contact(uid["zora"])["entries"]["link"][0]
    return {
        "without_name": http.post("/new", data={}),
        "created": http.post("/new", data={"first_name": "Plonk"}),
        "saved": edit(),
        "conflict": conflict(),
        "birthday": edit(day="x"),
        "birth_year": edit(year="90"),
        "birthday_impossible": edit(day="31", month="2"),
        "birthday_future": edit(day="", month="", year="2190", estimated="yes"),
        "birthday_after_meeting": edit(day="", month="5", year="2020"),
        "control_chars": edit(nickname="a\x01"),
        "control_chars_multiline": edit(note="a\x01"),
        "through_self": edit(met_through=uid["zora"]),
        "contact_method": edit(contact_method_value="@a", contact_method_label=""),
        "date": edit(deceased="yes", death_date="Blip"),
        "field_unknown": field(field="uid", value="1"),
        "field_conflict": http.post(z + "/field", data={"version": "1", "field": "note", "value": "1"}),
        "entry_unknown": entry(kind="Blip"),
        "entry_empty": entry(kind="event", title=""),
        "entry_link": entry(kind="link", title="Blip", value="Blip"),
        "home_moment": http.post("/moments", data={"title": "Blip", "people": uid["yan"]}),
        "home_moment_nobody": http.post("/moments", data={"title": "Blip"}),
        "moment_with_nobody": entry(kind="moment", value="call", people="gone"),
        "entry_gone": entry(kind="link", title="Blip", value="https://example.org", number="999"),
        "entry_conflict": entry(kind="link", title="a", value="b", number=str(link["id"]), version="1"),
        "entry_conflict2": entry(
            kind="link", title="Blip", value="https://example.org", number=str(link["id"]), version="1"
        ),
        "remove_entry": http.post(z + "/entries/999/delete"),
        "amended": http.post(
            f"/contacts/{uid['vex']}/complete", data={"version": version("vex"), "how_met": "Garply"}
        ),
        "skipped": http.post(
            f"/contacts/{uid['blip']}/complete", data={"version": version("blip"), "skip": "yes"}
        ),
        "photo_broken": http.post(z + "/photo", files={"photo": ("a.jpg", b"x", "image/jpeg")}),
        "photo": http.post(z + "/photo", files={"photo": ("a.jpg", image.getvalue(), "image/jpeg")}),
        "photo_removed": http.post(z + "/photo", data={"remove": "yes"}),
        "photo_without_contact": http.post("/contacts/gone/photo", data={"remove": "yes"}),
        "relationship_self": http.post(z + "/relationships", data={"person": uid["zora"], "kind": "child"}),
        "relationship_kind": http.post(z + "/relationships", data={"person": uid["yan"], "kind": "Blip"}),
        "relationship_gone": http.post(z + "/relationships", data={"person": "gone", "kind": "child"}),
        "relationship_end": relationship("zora", "yan", "friend", since="2015", until="2014"),
        "relationship_opposite": relationship("zora", "yan", "parent"),
        "relationship_too_young": relationship("zora", "thud", "parent"),
        "relationship_both": relationship("yan", "thud", "ex"),
        "relationship_line": [relationship("yan", "vex", "child"), relationship("zora", "vex", "parent")][1],
        "remove_relationship": http.post(z + "/relationships/999/delete"),
        "history_gone": http.post("/history/999999/restore"),
        "undone": http.post(f"/history/{v.history()[0]['id']}/restore"),
        "device_without_name": http.post("/settings", data={"name": "", "kind": "dav"}),
        "device_dav": http.post("/settings", data={"name": "Sonde", "kind": "dav"}),
        "device_api": http.post("/settings", data={"name": "Sonde", "kind": "api"}),
        "device_period": http.post("/settings", data={"name": "Sonde", "kind": "dav", "valid_days": "5"}),
        "device_until": http.post("/settings", data={"name": "Sonde", "kind": "dav", "valid_days": "until"}),
        **twins(http, v, uid),
        "me": http.post("/settings/you", data={"uid": uid["zora"]}),
        "with_me": http.get("/people"),
        "person_with_me": http.get(f"/contacts/{uid['yan']}"),
        "page_of_me": http.get(z),
        "nobody_is_me": http.post("/settings/you", data={"uid": ""}),
        "renewed": http.post("/settings/access/2/renew", data={"valid_days": "90"}),
        "renewed_gone": http.post("/settings/access/999/renew"),
        "revoked": http.post("/settings/access/1/revoke"),
        "erase_existing": http.post(z + "/erase"),
        "deleted": http.post(f"/contacts/{uid['thud']}/delete"),
        "erased": http.post(f"/contacts/{uid['thud']}/erase"),
        "too_big": http.post(z + "/photo", content=b"x" * 20_000_001),
        "foreign_page": http.post("/new", headers={"Origin": "https://example.org"}),
        "sign_in_expired": http.get("/login/callback?state=1"),
        "signed_out": http.post("/logout"),
    }


def twins(http, v, uid: dict[str, str]) -> dict[str, object]:
    """Two contacts that are the same person, and everything that can be done with them."""
    number = {"phones": [{"value": "0171 2345678", "label": "Mobile"}], "last_name": "Garply"}
    one = v.create(
        {"first_name": "Corge", "job": "Plonk", "birthday": "1980", "note": "Blip", **number}, ACTOR
    )
    more = {"job": "Sonde", "birthday": "--05-06", "note": "Krill", "circles": ["Waldo"], "gender": "f"}
    two = v.create({"first_name": "Corge", **more, **number}, "Phonix")
    v.set_relationship(two, "friend", uid["yan"], ACTOR, "2015")
    v.set_relationship(one, "friend", uid["yan"], ACTOR, "2018")
    v.update(two, {"met_through": uid["yan"]}, None, ACTOR)
    v.set_entry(two, "pet", {"title": "Krill"}, ACTOR)
    address = f"/contacts/{one}/merge/{two}"
    versions = {"version_keep": v.contact(one)["version"], "version_other": v.contact(two)["version"]}
    chosen = {"job": "keep", "birthday": "both", "note": "both"}
    pages = {
        "similar": http.post("/new", data={"first_name": "Corge", "last_name": "Garply"}),
        "with_hint": http.get(f"/contacts/{one}"),
        "with_duplicates": http.get("/people"),
        "duplicates": http.get("/duplicates"),
        "comparison": http.get(address),
        "undecided": http.post(address, data=versions),
        "merged_meanwhile": http.post(address, data=chosen | {"version_keep": "1", "version_other": "1"}),
        "merged": http.post(address, data=versions | chosen),
        "merge_unknown": http.get(f"/contacts/{one}/merge/gone"),
        "merge_self": http.get(f"/contacts/{one}/merge/{one}"),
    }
    number = v.history()[0]["id"]
    note = next(e["id"] for e in v.history(two) if "Krill" in e["text"])
    pages["merged_before"] = http.post(f"/history/{note}/restore")
    pages["history_merged"] = http.get("/history")
    pages["unmerged"] = http.post(f"/history/{number}/restore")
    pages["unmerged_twice"] = http.post(f"/history/{number}/restore")
    v.set_relationship(one, "parent", uid["wim"], ACTOR)
    v.set_relationship(two, "spouse", uid["wim"], ACTOR)
    pages["contradiction"] = http.get(address)
    pages["distinct"] = http.post(f"/contacts/{one}/distinct/{two}")
    pages["no_duplicates"] = http.get("/duplicates")

    def circle(old, **details):
        return http.post("/settings/circles", data={"circle": old, **details})

    v.update(one, {"circles": ["Fnord"]}, None, ACTOR)
    return pages | {
        "circle_exists": circle("Fnord", name="Waldo"),
        "circle_merged": circle("Fnord", name="Waldo", merge="yes"),
        "circle_renamed": circle("Waldo", name="Thud"),
        "circle_removed": circle("Thud", remove="yes"),
        "circle_gone": circle("Blip", name="Thud"),
        "circle_empty": circle("Family", name=""),
        "history_of_circles": http.get("/history"),
    }


def empty_pages(http) -> dict[str, object]:
    """What there is to see before the first contact."""
    paths = ("/", "/people", "/network", "/history", "/settings", "/people?view=to-complete")
    paths += ("/people?view=birthdays", "/new", "/calendar")
    return {f"empty {p}": http.get(p) for p in paths}
