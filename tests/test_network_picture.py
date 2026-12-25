"""The finished picture of the network is kept by the server, so that only one device has to work it out."""

import json

from test_accounts import ben  # noqa: F401
from test_interface import anna, browser  # noqa: F401
from test_network import circle_of_friends, computed, drawn, places  # noqa: F401

LAYOUT = json.dumps({"positions": [{"x": 0, "y": 0}], "groups": []})


def put(client, key="k1", shape="wide", layout=LAYOUT, **more):
    return client.post("/network/picture", data={"shape": shape, "key": key, "layout": layout}, **more)


def get(client, key="k1", shape="wide"):
    return client.get("/network/picture", params={"shape": shape, "key": key})


def test_a_picture_is_kept_until_it_no_longer_fits(me):
    assert get(me).status_code == 204
    assert put(me).status_code == 204
    assert get(me).json() == json.loads(LAYOUT)
    assert get(me, key="k2").status_code == 204
    assert get(me, shape="narrow").status_code == 204


def test_only_a_picture_is_kept(me):
    assert put(me, shape="round").status_code == 400
    assert put(me, key="").status_code == 400
    assert put(me, layout="{").status_code == 400
    assert put(me, layout="[1]").status_code == 400
    assert put(me, layout=json.dumps({"positions": [], "more": "x" * 3_000_000})).status_code in (400, 413)
    assert put(me, headers={"origin": "https://elsewhere.example.org"}).status_code == 403
    assert get(me).status_code == 204


def test_nobody_gets_the_picture_of_somebody_else(me, ben):  # noqa: F811
    assert put(me).status_code == 204
    assert get(ben).status_code == 204


# --- In the browser ---


def another(browser, width=1280):  # noqa: F811
    """A second device of the same person, which remembers nothing yet."""
    context = browser.context.browser.new_context(
        viewport={"width": width, "height": 850}, base_url=browser.url.split("/network")[0]
    )
    page = context.new_page()
    page.goto("/login")
    page.workers_started = []
    page.on("worker", page.workers_started.append)
    return page


def until(page, expression):
    """`wait_for_function` is refused by the Content-Security-Policy."""
    for _ in range(100):
        if page.evaluate(expression):
            return
        page.wait_for_timeout(200)
    raise AssertionError(f"never true: {expression}")


def shared(page, shape="wide"):
    """Until this browser has handed what it computed to the server."""
    until(page, f"!!JSON.parse(localStorage.getItem('drawn-{shape}'))?.shared")


def test_a_second_device_computes_nothing(browser, circle_of_friends):  # noqa: F811
    browser.goto("/network")
    assert computed(browser) == "computed"
    shared(browser)
    other = another(browser)
    other.goto("/network")
    assert computed(other) == "remembered"
    assert other.workers_started == []
    assert (places(other), drawn(other)) == (places(browser), drawn(browser))
    other.context.close()


def test_the_picture_for_a_phone_is_computed_ahead_on_a_computer(browser, circle_of_friends):  # noqa: F811
    browser.goto("/people")
    until(browser, "localStorage.getItem('ahead') === document.body.dataset.network")
    shared(browser, "narrow")
    browser.goto("/network")
    phone = another(browser, width=390)
    phone.goto("/network")
    assert computed(phone) == "remembered"
    assert phone.workers_started == []
    phone.context.close()


def test_a_picture_that_does_not_fit_is_not_shown(browser, store, circle_of_friends):  # noqa: F811
    browser.goto("/network")
    assert computed(browser) == "computed"
    shared(browser)
    kept = json.loads(store.picture("wide"))
    store.set_picture("wide", json.dumps({**kept, "layout": {**kept["layout"], "positions": []}}))
    browser.evaluate("localStorage.clear()")
    browser.reload()
    assert computed(browser) == "computed"
    assert len(drawn(browser)) == 5


def test_the_picture_is_sent_so_that_its_size_counts_as_it_is(browser, circle_of_friends):  # noqa: F811
    """Encoded like a plain form it grows by half, and a large one would be refused."""
    with browser.expect_request(lambda r: r.method == "POST" and "/network/picture" in r.url) as sent:
        browser.goto("/network")
    assert sent.value.headers["content-type"].startswith("multipart/form-data")


def test_an_upload_that_fails_ahead_is_tried_again(browser, circle_of_friends):  # noqa: F811
    browser.allowed_errors = ("500",)
    browser.route(
        "**/network/picture",
        lambda route: route.fulfill(status=500) if route.request.method == "POST" else route.fallback(),
    )
    browser.goto("/people")
    until(browser, "!!localStorage.getItem('drawn-narrow')")
    browser.wait_for_timeout(1000)
    assert browser.evaluate("localStorage.getItem('ahead')") is None
