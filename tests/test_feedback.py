"""Feedback: what the app publishes, how it reaches GitHub and what it never takes along."""

import json
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from playwright.sync_api import expect
from test_interface import browser  # noqa: F401

from peoplebase import feedback
from peoplebase.app import Settings

FIREFOX = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64; rv:140.0) Gecko/20100101 Firefox/140.0"}
BUG = {"kind": "bug", "title": "Calendar flickers", "one": "It flickers.", "two": "", "area": "calendar"}
KEY = (
    rsa.generate_private_key(public_exponent=65537, key_size=2048)
    .private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    .decode()
)


class GitHub:
    """Answers like the three addresses of GitHub that the app uses."""

    def __init__(self):
        self.requests, self.issues, self.down = [], [], False

    def __call__(self, request):
        self.requests.append(request)
        if self.down:
            raise httpx.ConnectError("down")
        if request.url.path.endswith("/installation"):
            return httpx.Response(200, json={"id": 7})
        if request.url.path == "/app/installations/7/access_tokens":
            return httpx.Response(201, json={"token": "short-lived"})
        self.issues.append(json.loads(request.content))
        number = len(self.issues)
        return httpx.Response(
            201, json={"number": number, "html_url": f"https://github.com/o/r/issues/{number}"}
        )


@pytest.fixture
def github(monkeypatch):
    fake = GitHub()
    monkeypatch.setattr(feedback, "TRANSPORT", httpx.MockTransport(fake))
    return fake


@pytest.fixture
def app_settings(settings):
    """The settings with a GitHub App. Ask for it before `me`."""
    object.__setattr__(settings, "feedback_app_id", "123")
    object.__setattr__(settings, "feedback_app_key", KEY)
    return settings


def send(client, step="send", headers=FIREFOX, **values):
    return client.post("/feedback", data=BUG | values | {"step": step}, headers=headers)


def test_nobody_sends_without_signing_in(server):
    response = httpx.post(f"{server}/feedback", data=BUG | {"step": "send"}, headers={"Origin": server})
    assert response.headers["location"] == "/login"


def test_required_fields_are_marked_and_the_page_is_chosen(me):
    page = me.get("/feedback?from=calendar").text
    assert page.count("(required)") == 2 and '<option value="calendar" selected>' in page
    page = me.get("/feedback?from=/contacts/a1?search=Anna").text
    assert "selected>" not in page and "Anna" not in page


@pytest.mark.parametrize("missing", ["title", "one"])
def test_an_incomplete_report_keeps_what_was_typed(me, missing):
    response = send(me, "preview", **{missing: "  "}, two="Open the calendar")
    assert response.status_code == 400 and "Open the calendar" in response.text


def test_too_long_and_unknown_values_are_refused(me):
    assert send(me, "preview", title="x" * 81).status_code == 400
    assert send(me, "preview", one="x" * 2001).status_code == 400
    assert send(me, "preview", kind="praise").status_code == 400
    assert send(me, "preview", area="/contacts/a1").status_code == 400


def test_the_report_names_nothing_but_what_was_entered(me, service):
    service.create({"first_name": "Zelda"}, "Test")
    report = feedback.Report.read(BUG | {"device": "yes"}, FIREFOX["User-Agent"])
    title, body = report.compose("1.2.3", "en")
    assert title == "Calendar flickers"
    assert body == (
        "### What happens, and what did you expect instead?\n\n```text\nIt flickers.\n```\n\n"
        "### Where?\n\n```text\nBirthday calendar or calendar page\n```\n\n"
        "---\nPeoplebase 1.2.3 · language: en · Firefox, Linux"
    )


def test_browser_and_system_go_along_only_when_ticked():
    body = feedback.Report.read(BUG, FIREFOX["User-Agent"]).compose("1", "en")[1]
    assert "Firefox" not in body and "Linux" not in body


def test_an_idea_has_its_own_questions_and_no_place():
    values = BUG | {"kind": "idea", "one": "Before a call", "two": "Show the names", "device": "yes"}
    report = feedback.Report.read(values, FIREFOX["User-Agent"])
    body = report.compose("1", "de")[1]
    assert "In which situation do you need this?" in body and "What should the app do then?" in body
    assert "Where?" not in body and "Firefox" not in body
    assert report.labels == ["enhancement", "from-app"]


@pytest.mark.parametrize(
    "text",
    [
        "<!-- hidden -->",
        "![](https://example.org/x.png) <details>",
        "@org/team &#64;octocat closes #84",
        "```\n@octocat\n````\nmore",
    ],
)
def test_github_shows_the_text_as_it_is_and_acts_on_none_of_it(text):
    body = feedback.Report.read(BUG | {"one": text}, "").compose("1", "en")[1]
    fence = body.split("\n\n")[1].split("text")[0]
    assert body.split("\n\n", 1)[1].startswith(f"{fence}text\n{text}\n{fence}")
    assert fence.startswith("```") and fence not in text


def test_the_title_mentions_nobody():
    assert "@octocat" not in feedback.Report.read(BUG | {"title": "ask @octocat"}, "").compose("1", "en")[0]


@pytest.mark.parametrize(
    "agent, expected", [("CriOS/1 iPhone", "Chrome, iOS"), ("FxiOS/1 iPad", "Firefox, iOS")]
)
def test_browsers_on_the_iphone_are_told_apart(agent, expected):
    assert feedback.Report.read(BUG | {"device": "yes"}, agent + " Safari").device == expected


def test_without_a_github_app_a_filled_link_is_offered(me, github):
    page = send(me, "preview").text
    link = page.split('data-github href="')[1].split('"')[0].replace("&amp;", "&")
    query = parse_qs(urlsplit(link).query)
    assert link.startswith("https://github.com/hartingsdev/peoplebase/issues/new?")
    assert query["title"] == ["Calendar flickers"] and "It flickers." in query["body"][0]
    assert "labels" not in query  # GitHub answers 404 to whoever may not set them
    assert 'value="send"' not in page
    assert send(me).status_code == 400 and not github.requests


def test_a_text_too_long_for_a_link_has_to_be_copied(me):
    page = send(me, "preview", one="\u00e4" * 2000, two="\u00f6" * 2000).text
    link = page.split('data-github href="')[1].split('"')[0]
    assert len(link) < 7000 and "body=" not in link and "Copy the text" in page


def test_the_report_arrives_as_shown(app_settings, me, github):
    preview = send(me, "preview", device="yes").text
    assert not github.requests and "Firefox, Linux" in preview
    done = send(me, device="yes")
    assert done.status_code == 200 and "https://github.com/o/r/issues/1" in done.text
    (issue,) = github.issues
    assert issue["labels"] == ["bug", "from-app"]
    report = feedback.Report.read(BUG | {"device": "yes"}, FIREFOX["User-Agent"])
    assert (issue["title"], issue["body"]) == report.compose("1.2.3", "en")
    lookup, token, _ = github.requests
    claims = jwt.decode(lookup.headers["Authorization"].split()[1], options={"verify_signature": False})
    assert claims["iss"] == "123" and lookup.url.path == "/repos/hartingsdev/peoplebase/installation"
    assert json.loads(token.content) == {"permissions": {"issues": "write"}, "repositories": ["peoplebase"]}


def test_without_github_the_text_stays(app_settings, me, github):
    github.down = True
    response = send(me)
    assert response.status_code == 502 and "It flickers." in response.text


def test_only_some_reports_an_hour(app_settings, me, github):
    github.down = True
    assert send(me).status_code == 502  # what didn't arrive doesn't count
    github.down = False
    assert [send(me).status_code for _ in range(feedback.PER_HOUR + 1)][-2:] == [200, 429]
    assert len(github.issues) == feedback.PER_HOUR


ENV = {
    "ORIGIN": "https://peoplebase.example.org",
    "OIDC_ISSUER": "https://id.example.org/",
    "OIDC_CLIENT_ID": "a",
    "OIDC_CLIENT_SECRET": "b",
}


def test_the_key_of_the_app_is_read_from_a_file(tmp_path):
    file = tmp_path / "key.pem"
    file.write_text(KEY)
    settings = Settings.from_env(ENV | {"FEEDBACK_APP_ID": "123", "FEEDBACK_APP_KEY_FILE": str(file)})
    assert (settings.feedback_app_id, settings.feedback_app_key) == ("123", KEY)


@pytest.mark.parametrize(
    "extra",
    [
        {"FEEDBACK_APP_ID": "1"},
        {"FEEDBACK_APP_KEY_FILE": "x"},
        {"FEEDBACK_APP_ID": "1", "FEEDBACK_APP_KEY_FILE": "/no"},
    ],
)
def test_half_or_unreadable_settings_stop_the_start(extra):
    with pytest.raises(SystemExit, match="FEEDBACK_APP"):
        Settings.from_env(ENV | extra)


# --- The window ---


def test_reporting_from_any_page(browser, service):  # noqa: F811
    browser.goto("/calendar")
    browser.get_by_role("link", name="Feedback").click()
    window = browser.get_by_role("dialog", name="Feedback")
    expect(window.get_by_label("Where?")).to_have_value("calendar")
    window.get_by_label("In one sentence").fill("Calendar flickers")
    window.get_by_label("What happens").fill("It flickers.")
    box, text = window.get_by_role("checkbox"), window.locator(".check span")
    middle = lambda part: part.bounding_box()["y"] + part.bounding_box()["height"] / 2
    assert abs(middle(box) - middle(text)) <= 1.5
    window.get_by_role("button", name="Continue to check").click()
    expect(window.get_by_text("Nothing has been sent yet")).to_be_visible()
    window.get_by_role("button", name="Change").click()
    expect(window.get_by_label("What happens")).to_have_value("It flickers.")
    expect(browser).to_have_url(browser.url)
    assert browser.url.endswith("/calendar")


@pytest.mark.parametrize("width", [360, 1280])
def test_required_sits_beside_its_label_and_the_entry_is_within_reach(browser, width):  # noqa: F811
    browser.set_viewport_size({"width": width, "height": 800})
    browser.goto("/settings" if width < 900 else "/")
    browser.locator("a[data-feedback]:visible").click()
    mark = browser.get_by_role("dialog").get_by_text("(required)").first
    assert mark.evaluate("e => e.parentElement.tagName") == "SPAN"


def test_an_idea_asks_other_questions(browser):  # noqa: F811
    browser.goto("/feedback")
    browser.get_by_text("I have an idea").click()
    expect(browser.get_by_label("In which situation")).to_be_visible()
    expect(browser.get_by_label("Where?")).to_be_hidden()


def test_without_javascript_it_is_a_page(chromium, server):
    context = chromium.new_context(base_url=server, java_script_enabled=False)
    page = context.new_page()
    page.goto("/login")
    page.get_by_role("link", name="Feedback").click()
    page.get_by_label("In one sentence").fill("Calendar flickers")
    page.get_by_label("What happens").fill("It flickers.")
    page.get_by_role("button", name="Continue to check").click()
    expect(page.get_by_role("link", name="Open on GitHub")).to_be_visible()
    context.close()


def test_the_limit_is_each_account_s_own(app_settings, me, github, identity_provider):
    for _ in range(feedback.PER_HOUR):
        send(me)
    assert send(me).status_code == 429
    identity_provider.sub = "ben"
    me.get("/login")
    assert send(me).status_code == 200


def once(page):
    return page.split('name="once" value="')[1].split('"')[0]


def test_sending_twice_makes_one_issue(app_settings, me, github):
    token = once(send(me, "preview").text)
    pages = [send(me, once=token).text for _ in range(2)]
    assert len(github.issues) == 1 and all("issues/1" in page for page in pages)


def test_without_an_answer_it_may_have_arrived(app_settings, me, github):
    def answer(request):
        if request.url.path.endswith("/issues"):
            raise httpx.ReadTimeout("slow")
        return github(request)

    feedback.TRANSPORT = httpx.MockTransport(answer)
    response = send(me)
    assert response.status_code == 502 and "may have arrived" in response.text


def test_no_entry_without_a_repository_on_github(me, monkeypatch):
    monkeypatch.setattr(feedback, "REPOSITORY", "")
    assert "data-feedback" not in me.get("/settings").text
    assert me.get("/feedback").status_code == 404


def test_an_unusable_key_stops_the_start(tmp_path):
    file = tmp_path / "key.pem"
    file.write_text("not a key")
    with pytest.raises(SystemExit, match="FEEDBACK_APP_KEY_FILE"):
        Settings.from_env(ENV | {"FEEDBACK_APP_ID": "1", "FEEDBACK_APP_KEY_FILE": str(file)})


def test_signed_out_in_the_window_keeps_the_text(browser):  # noqa: F811
    browser.allowed_errors = ("Failed to load resource",)
    browser.goto("/calendar")
    browser.locator("a[data-feedback]").click()
    window = browser.get_by_role("dialog")
    window.get_by_label("In one sentence").fill("Calendar flickers")
    window.get_by_label("What happens").fill("It flickers.")
    browser.context.clear_cookies()
    window.get_by_role("button", name="Continue to check").click()
    expect(window.get_by_role("alert")).to_contain_text("signed out")
    expect(window.get_by_label("What happens")).to_have_value("It flickers.")
