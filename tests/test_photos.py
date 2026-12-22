"""Photos: no old ones are kept, every stored one is small, and the upload can be cropped."""

import base64
import io
import random

import pytest
from helpers import vcard
from PIL import Image
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401

from peoplebase import schema
from peoplebase import store as store_module
from peoplebase.photos import MAX_BYTES, MAX_EDGE, shrink
from peoplebase.store import Store

ACTOR = "Test"


def noise(width=1600, height=1200, seed=1, format="JPEG"):
    """A picture that can't be made small: random pixels."""
    image = Image.frombytes("RGB", (width, height), random.Random(seed).randbytes(width * height * 3))
    target = io.BytesIO()
    image.save(target, format, **({"quality": 95} if format == "JPEG" else {}))
    return target.getvalue()


def flat(color, size=(40, 40)):
    target = io.BytesIO()
    Image.new("RGB", size, color).save(target, "JPEG")
    return target.getvalue()


def sizes(data):
    with Image.open(io.BytesIO(data)) as image:
        return image.size


def rows(store, query):
    with store.db() as db:
        return [tuple(z) for z in db.execute(query)]


@pytest.fixture
def anna(service):
    return service.create({"first_name": "Anna", "last_name": "Muster"}, ACTOR)


# --- No old photos ---


def test_a_replaced_photo_is_not_kept(service, store, anna):
    service.set_photo(anna, flat("red"), ACTOR)
    service.set_photo(anna, flat("blue"), ACTOR)
    service.set_photo(anna, flat("green"), ACTOR)
    assert rows(store, "SELECT count(*) FROM photo") == [(1,)]
    assert rows(store, "SELECT count(DISTINCT hash) FROM history_photo") == [(1,)]
    assert Image.open(io.BytesIO(service.photo(anna))).getpixel((5, 5))[1] > 100  # green


def test_a_removed_photo_leaves_nothing_behind(service, store, anna):
    service.set_photo(anna, flat("red"), ACTOR)
    service.set_photo(anna, None, ACTOR)
    assert rows(store, "SELECT count(*) FROM photo") == [(0,)] and service.photo(anna) is None


def test_a_deleted_contact_keeps_its_photo_until_it_is_erased(service, store, anna):
    service.set_photo(anna, flat("red"), ACTOR)
    service.set_photo(anna, flat("blue"), ACTOR)
    service.delete(anna, ACTOR)
    assert rows(store, "SELECT count(*) FROM photo") == [(1,)]
    service.restore(service.history(anna)[0]["id"], ACTOR)
    assert service.photo(anna)
    service.delete(anna, ACTOR)
    service.erase(anna)
    assert rows(store, "SELECT count(*) FROM photo") == [(0,)]


def test_the_history_still_says_the_photo_changed_and_that_the_old_one_is_gone(me, service, anna):
    service.set_photo(anna, flat("red"), ACTOR)
    service.set_photo(anna, flat("blue"), ACTOR)
    (group,) = service.history(anna, changes=True)[0]["changes"]
    (change,) = group["changes"]
    assert (change["field"], change["event"]) == ("Photo", "changed")
    assert "The old photo isn’t kept." in me.get("/history").text
    service.set_photo(anna, None, ACTOR)
    (group,) = service.history(anna, changes=True)[0]["changes"]
    assert group["changes"][0]["event"] == "removed"


def test_older_changes_still_say_the_photo_changed(service, anna):
    for color in ("red", "blue", "green", "yellow"):
        service.set_photo(anna, flat(color), ACTOR)
    *replaced, added, _ = service.history(anna, changes=True)
    for entry in (*replaced, added):
        assert entry["text"] == "Changed: Photo"
        assert [c["field"] for g in entry["changes"] for c in g["changes"]] == ["Photo"]


def test_restoring_an_old_deletion_brings_no_placeholder_back(service, store, anna):
    service.set_photo(anna, flat("red"), ACTOR)
    service.delete(anna, ACTOR)
    deleted = service.history(anna)[0]["id"]
    service.restore(deleted, ACTOR)
    service.set_photo(anna, None, ACTOR)
    service.delete(anna, ACTOR)
    service.restore(deleted, ACTOR)
    assert service.photo(anna) is None
    assert "PHOTO" not in store.history(anna)[0]["after"]


def test_undoing_a_change_never_brings_a_photo_back_or_takes_the_current_one(service, anna):
    service.update(anna, {"job": "Pilot"}, None, ACTOR)
    job = service.history(anna)[0]["id"]
    service.set_photo(anna, flat("red"), ACTOR)
    service.set_photo(anna, flat("blue"), ACTOR)
    current = service.photo(anna)
    service.restore(service.history(anna)[0]["id"], ACTOR)  # the photo change
    assert service.photo(anna) == current
    service.restore(job, ACTOR)  # a change from before the photos
    assert service.contact(anna)["job"] == "" and service.photo(anna) == current


def test_undoing_a_merge_that_dropped_a_photo_leaves_no_placeholder(service, store):
    keep = service.create({"first_name": "Anna", "last_name": "Muster"}, ACTOR)
    other = service.create({"first_name": "Anna", "last_name": "Muster"}, ACTOR)
    service.set_photo(keep, flat("red"), ACTOR)
    service.set_photo(other, flat("blue"), ACTOR)
    number = service.merge(keep, other, {"photo": other}, ACTOR)
    assert [c["uid"] for c in service.contacts()] == [keep]
    assert Image.open(io.BytesIO(service.photo(keep))).getpixel((5, 5))[2] > 200
    service.restore(number, ACTOR)
    assert service.photo(keep) is None  # the dropped one stays gone
    assert Image.open(io.BytesIO(service.photo(other))).getpixel((5, 5))[2] > 200
    assert "PHOTO" not in store.history(keep)[0]["after"]


def test_a_photo_from_before_is_dropped_once_in_an_old_database(tmp_path, monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(schema, "STEPS", schema.STEPS[:-1])
        m.setattr(store_module, "keep_only_current", lambda db: None)  # as the app was before
        store = Store(tmp_path)
        cards = [
            vcard(
                "a",
                "Anna",
                "Muster",
                f"PHOTO;ENCODING=b;TYPE=JPEG:{base64.b64encode(flat(c, (60, 60))).decode()}",
            )
            for c in ("red", "blue", "green")
        ]
        store.record(ACTOR, "contact", "a", None, cards[0])
        store.record(ACTOR, "contact", "a", cards[0], cards[1])
        store.record(ACTOR, "contact", "a", cards[1], cards[2])
        assert rows(store, "SELECT count(*) FROM photo") == [(3,)]
    store = Store(tmp_path)
    assert rows(store, "SELECT count(*) FROM photo") == [(1,)]
    newest = store.history("a")[0]
    assert newest["after"] == cards[2] and "PHOTO" in newest["before"] and cards[1] != newest["before"]


# --- Small files ---


def test_a_photo_is_at_most_512_pixels_and_about_100_kilobytes(service, anna):
    service.set_photo(anna, noise(), ACTOR)
    stored = service.photo(anna)
    assert max(sizes(stored)) <= MAX_EDGE == 512 and len(stored) <= MAX_BYTES == 100_000
    assert max(sizes(shrink(noise(900, 300, format="PNG")))) == 512


def test_a_small_photo_keeps_its_size(service, anna):
    small = flat("teal", (64, 64))
    assert shrink(small) != b"" and sizes(shrink(small)) == (64, 64)


def test_a_big_photo_from_a_device_is_shrunk_and_never_refused(pc, service):
    image = base64.b64encode(noise()).decode()
    response = pc.put(
        "a1.vcf", vcard("a1", "Anna", "Muster", f"PHOTO;ENCODING=b;TYPE=JPEG:{image}"), new=True
    )
    assert response.status_code == 201 and "ETag" not in response.headers  # the device loads it again
    stored = service.photo("a1")
    assert max(sizes(stored)) <= 512 and len(stored) <= MAX_BYTES


def test_a_small_photo_from_a_device_stays_exactly_as_sent(pc, service):
    small = flat("teal", (64, 64))
    pc.put(
        "a1.vcf",
        vcard("a1", "Anna", "Muster", f"PHOTO;ENCODING=b;TYPE=JPEG:{base64.b64encode(small).decode()}"),
        new=True,
    )
    assert service.photo("a1") == small


def test_an_unreadable_photo_from_a_device_is_kept(pc, service):
    garbage = base64.b64encode(b"x" * 300_000).decode()
    response = pc.put(
        "a1.vcf", vcard("a1", "Anna", "Muster", f"PHOTO;ENCODING=b;TYPE=JPEG:{garbage}"), new=True
    )
    assert response.status_code == 201 and service.photo("a1") == b"x" * 300_000


# --- Finding the upload ---


def test_the_photo_is_changed_from_the_picture_not_from_the_menu(me, service, anna):
    page = me.get(f"/contacts/{anna}").text
    window = page.split('class="photo"')[1].split("</dialog>")[0]
    assert f'action="/contacts/{anna}/photo"' in window and "Add photo" in window
    assert page.count(f'action="/contacts/{anna}/photo"') == 1
    assert 'name="remove"' not in page  # nothing to remove
    service.set_photo(anna, flat("red"), ACTOR)
    page = me.get(f"/contacts/{anna}").text
    assert "Change photo" in page and page.count('name="remove"') == 1


def test_the_form_has_the_photo_at_the_top(me, service, anna):
    page = me.get(f"/contacts/{anna}/edit").text
    assert page.index('class="photo"') < page.index('name="first_name"') and "Add photo" in page
    service.set_photo(anna, flat("red"), ACTOR)
    page = me.get(f"/contacts/{anna}/edit").text
    assert "Change photo" in page and 'name="remove"' in page


def test_a_plain_upload_without_javascript_still_works(me, service, anna):
    me.post(f"/contacts/{anna}/photo", files={"photo": ("a.jpg", noise(), "image/jpeg")})
    assert max(sizes(service.photo(anna))) == 512


# --- Cropping ---


def halves():
    """Left red, right blue."""
    image = Image.new("RGB", (800, 400), "red")
    image.paste(Image.new("RGB", (400, 400), "blue"), (400, 0))
    target = io.BytesIO()
    image.save(target, "PNG")
    return target.getvalue()


def choose(browser, anna, picture):  # noqa: F811
    browser.goto(f"/contacts/{anna}")
    browser.locator("#person .photo-open").click()
    browser.locator(".photo input[type=file]").set_input_files(
        files=[{"name": "p.png", "mimeType": "image/png", "buffer": picture}]
    )
    expect(browser.locator(".photo canvas")).to_be_visible()


def test_a_chosen_picture_is_cropped_and_saved(browser, service, anna):  # noqa: F811
    choose(browser, anna, halves())
    browser.locator(".photo [data-save]").click()
    browser.wait_for_url(f"**/contacts/{anna}")
    expect(browser.locator("#person .avatar img")).to_have_count(1)
    stored = Image.open(io.BytesIO(service.photo(anna))).convert("RGB")
    assert stored.size == (512, 512)
    assert stored.getpixel((10, 256))[0] > 200 and stored.getpixel((500, 256))[2] > 200  # red, then blue


def test_the_cropped_picture_is_sent_at_once(browser, service, anna):  # noqa: F811
    # canvas.toBlob waits for the browser to be idle: seconds on a busy machine.
    choose(browser, anna, halves())
    sent = browser.evaluate(
        """() => {
            let files = 0;
            HTMLFormElement.prototype.submit = function () { files = this.querySelector("[type=file]").files.length };
            document.querySelector(".photo [data-save]").click();
            return files;
        }"""
    )
    assert sent == 1


def test_the_keyboard_moves_and_zooms_the_crop(browser, service, anna):  # noqa: F811
    choose(browser, anna, halves())
    stage = browser.locator(".photo canvas")
    stage.focus()
    for _ in range(40):
        browser.keyboard.press("ArrowRight")
    for _ in range(6):
        browser.keyboard.press("+")
    browser.locator(".photo [data-save]").click()
    expect(browser.locator("#person .avatar img")).to_have_count(1)
    stored = Image.open(io.BytesIO(service.photo(anna))).convert("RGB")
    assert stored.getpixel((10, 10))[2] > 200 and stored.getpixel((500, 500))[2] > 200  # only blue


def test_remove_is_only_there_with_a_photo_and_fits_the_window(browser, service, anna):  # noqa: F811
    browser.goto(f"/contacts/{anna}")
    browser.locator("#person .photo-open").click()
    expect(browser.locator(".photo [name=remove]")).to_have_count(0)
    browser.keyboard.press("Escape")
    service.set_photo(anna, flat("red"), ACTOR)
    for width in (1280, 360):
        browser.set_viewport_size({"width": width, "height": 800})
        browser.goto(f"/contacts/{anna}")
        browser.locator("#person .photo-open").click()
        window, button = (browser.locator(f"dialog.photo {s}").bounding_box() for s in ("", "[name=remove]"))
        assert button["x"] >= window["x"] and button["x"] + button["width"] <= window["x"] + window["width"]
        browser.keyboard.press("Escape")


def test_a_picture_the_browser_cannot_read_is_sent_as_it_is(browser, service, anna):  # noqa: F811
    browser.allowed_errors = ("400 (Bad Request)",)  # the server says what is wrong
    browser.goto(f"/contacts/{anna}")
    browser.locator("#person .photo-open").click()
    browser.locator(".photo input[type=file]").set_input_files(
        files=[{"name": "p.jpg", "mimeType": "image/jpeg", "buffer": b"not a picture"}]
    )
    browser.wait_for_url(f"**/contacts/{anna}")
    expect(browser.locator(".error, .message")).to_contain_text("readable photo")


def test_the_form_keeps_what_was_typed_when_the_photo_changes(browser, service, anna):  # noqa: F811
    browser.goto(f"/contacts/{anna}/edit")
    browser.locator("[name=first_name]").fill("Anne")
    browser.locator(".photo-open").click()
    browser.locator(".photo input[type=file]").set_input_files(
        files=[{"name": "p.png", "mimeType": "image/png", "buffer": halves()}]
    )
    browser.locator(".photo [data-save]").click()
    expect(browser.locator(".form-photo .avatar img")).to_have_count(1)
    browser.get_by_role("button", name="Save", exact=True).click()
    browser.wait_for_url(f"**/contacts/{anna}")
    assert service.contact(anna)["first_name"] == "Anne" and service.photo(anna)


def test_removing_the_photo_in_the_form_keeps_what_was_typed(browser, service, anna):  # noqa: F811
    service.set_photo(anna, flat("red"), ACTOR)
    browser.goto(f"/contacts/{anna}/edit")
    browser.locator("[name=first_name]").fill("Anne")
    browser.locator(".photo-open").click()
    browser.locator(".photo [name=remove]").click()
    expect(browser.locator(".form-photo .avatar img")).to_have_count(0)
    expect(browser.locator("[name=first_name]")).to_have_value("Anne")
    assert service.photo(anna) is None
    browser.get_by_role("button", name="Save", exact=True).click()
    browser.wait_for_url(f"**/contacts/{anna}")
    assert service.contact(anna)["first_name"] == "Anne"


def stored_colors(browser, service, anna):  # noqa: F811
    browser.locator(".photo [data-save]").click()
    expect(browser.locator("#person .avatar img")).to_have_count(1)
    stored = Image.open(io.BytesIO(service.photo(anna))).convert("RGB")
    return stored.getpixel((10, 256)), stored.getpixel((500, 256))


def test_dragging_moves_the_picture(browser, service, anna):  # noqa: F811
    choose(browser, anna, halves())
    box = browser.locator(".photo canvas").bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    browser.mouse.move(x, y)
    browser.mouse.down()
    browser.mouse.move(x - box["width"], y, steps=5)  # the picture goes left, its right half shows
    browser.mouse.up()
    left, right = stored_colors(browser, service, anna)
    assert left[2] > 200 and right[2] > 200


@pytest.mark.parametrize("way", ["drop", "paste"])
def test_a_picture_can_be_dropped_or_pasted(browser, service, anna, way):  # noqa: F811
    browser.goto(f"/contacts/{anna}")
    browser.locator("#person .photo-open").click()
    browser.evaluate(
        """([way, data]) => {
            const files = new DataTransfer();
            files.items.add(new File([new Uint8Array(data)], "p.png", { type: "image/png" }));
            const event = way === "drop"
              ? new DragEvent("drop", { dataTransfer: files, bubbles: true, cancelable: true })
              : new ClipboardEvent("paste", { clipboardData: files, bubbles: true });
            document.querySelector("dialog.photo .photo-drop").dispatchEvent(event);
        }""",
        [way, list(halves())],
    )
    expect(browser.locator(".photo canvas")).to_be_visible()
    left, right = stored_colors(browser, service, anna)
    assert left[0] > 200 and right[2] > 200


def test_the_zoom_has_buttons_and_says_its_range(browser, service, anna):  # noqa: F811
    choose(browser, anna, halves())
    zoom = browser.locator(".photo-zoom")
    expect(zoom).to_contain_text("1×")
    expect(zoom).to_contain_text("5×")
    slider = zoom.locator("input")
    expect(zoom.get_by_role("button", name="Zoom out")).to_be_visible()
    for _ in range(3):
        zoom.get_by_role("button", name="Zoom in").click()
    assert float(slider.input_value()) > 1.5
    for _ in range(9):
        zoom.get_by_role("button", name="Zoom out").click()
    assert float(slider.input_value()) == 1
