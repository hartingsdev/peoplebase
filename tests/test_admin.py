"""The admin page: no account of its own, only a token, like Vaultwarden."""

import json
import logging
import threading
import time
from dataclasses import replace

import httpx
import pytest

from peoplebase.admin import hash_token, token_matches
from peoplebase.cli import main
from peoplebase.jobs import Job, Jobs

TOKEN = "correct-horse-battery-staple"


@pytest.fixture
def admin_token():
    return hash_token(TOKEN)


@pytest.fixture
def trusted_proxies():
    return 0


@pytest.fixture
def settings(settings, admin_token, trusted_proxies):
    return replace(settings, admin_token=admin_token, trusted_proxies=trusted_proxies)


@pytest.fixture
def admin(server):
    with httpx.Client(base_url=server, headers={"Origin": server}) as c:
        assert c.post("/admin/login", data={"token": TOKEN}).status_code == 303
        yield c


def runs(tmp_path) -> list[dict]:
    file = tmp_path / "jobs.json"
    return json.loads(file.read_text()) if file.exists() else []


def wait_for(condition):
    for _ in range(200):
        if result := condition():
            return result
        time.sleep(0.02)
    raise AssertionError("waited in vain")


# --- Signing in ---


@pytest.mark.parametrize("admin_token", [""])
def test_off_without_a_token(guest):
    assert guest.get("/admin").status_code == 404
    assert guest.post("/admin/login", data={"token": ""}).status_code == 404


@pytest.mark.parametrize("admin_token", [TOKEN, hash_token(TOKEN)], ids=["plain", "hash"])
def test_signing_in_with_the_right_token(guest):
    form = guest.get("/admin")
    assert form.status_code == 200 and 'name="token"' in form.text and "Accounts" not in form.text
    page = guest.post("/admin/login", data={"token": TOKEN})
    assert page.status_code == 200 and "Accounts" in page.text and "Jobs" in page.text


def test_a_wrong_token_is_refused_and_tries_are_limited(guest):
    wrong = guest.post("/admin/login", data={"token": "guess"})
    assert wrong.status_code == 401 and "Accounts" not in wrong.text
    for _ in range(4):
        guest.post("/admin/login", data={"token": "guess"})
    blocked = guest.post("/admin/login", data={"token": TOKEN})
    assert blocked.status_code == 429 and "Accounts" not in blocked.text


def test_wrong_tries_at_the_same_time_are_limited_too(server):
    def guess(_):
        with httpx.Client(base_url=server, headers={"Origin": server}) as c:
            return c.post("/admin/login", data={"token": "guess"}).status_code

    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(20) as pool:
        answers = list(pool.map(guess, range(20)))
    assert answers.count(401) == 5 and answers.count(429) == 15


def test_forms_from_elsewhere_are_refused(server):
    with httpx.Client(base_url=server, headers={"Origin": "https://evil.example.org"}) as c:
        assert c.post("/admin/login", data={"token": TOKEN}).status_code == 403


def test_signing_out(admin):
    assert admin.post("/admin/logout").status_code == 303
    assert "Accounts" not in admin.get("/admin").text


def test_the_session_is_short_and_kept_apart(admin):
    cookie = next(c for c in admin.cookies.jar if c.name.endswith("peoplebase-admin"))
    assert 3500 < cookie.expires - time.time() <= 3600
    response = admin.get("/", follow_redirects=False)
    assert response.status_code == 303 and response.headers["location"] == "/login"


def test_an_account_session_does_not_open_the_admin_page(me):
    page = me.get("/admin")
    assert 'name="token"' in page.text and "Accounts" not in page.text


def test_hash_and_plain_token():
    configured = hash_token(TOKEN)
    assert configured.startswith("scrypt$") and TOKEN not in configured
    assert token_matches(TOKEN, configured) and not token_matches("guess", configured)
    assert token_matches(TOKEN, TOKEN) and not token_matches("guess", TOKEN)


def test_a_plain_token_is_warned_about(settings, accounts, caplog):
    from peoplebase.app import create_app

    with caplog.at_level(logging.WARNING):
        create_app(replace(settings, admin_token=TOKEN), accounts)
    assert "peoplebase admin-token" in caplog.text


def test_command_makes_a_hash(monkeypatch, capsys):
    monkeypatch.setattr("peoplebase.cli.getpass", lambda prompt: "")
    main(["admin-token"])
    printed = capsys.readouterr().out
    token = printed.split("Token: ")[1].split()[0]
    hashed = next(line for line in printed.splitlines() if line.startswith("scrypt$"))
    assert token_matches(token, hashed)


# --- What it shows ---


def test_accounts_with_numbers_but_no_contact_data(me, admin, service, store):
    service.create(
        {
            "first_name": "Zelda",
            "last_name": "Zebrafish",
            "phones": [{"label": "mobile", "value": "+49 30 1234"}],
        },
        "Test",
    )
    service.create({"first_name": "Otto"}, "Test")
    store.create_key("Phone", "dav")
    page = admin.get("/admin").text
    assert "Anna Muster" in page and '<td data-label="Contacts">2</td>' in page
    assert '<td data-label="Devices and keys">1</td>' in page
    assert not any(secret in page for secret in ("Zelda", "Zebrafish", "1234", "Otto", "Phone"))


# --- Jobs ---


def test_running_a_job_by_hand_records_a_run(admin, tmp_path):
    wait_for(lambda: runs(tmp_path))  # the one at the start
    response = admin.post("/admin/jobs/erase-deleted/run")
    assert response.status_code == 303
    run = wait_for(lambda: next((r for r in runs(tmp_path) if r["trigger"] == "hand"), None))
    assert run["result"] == {"erased": {}, "failed": []} and run["finished"] >= run["started"]
    assert "Erased 0 deleted contacts" in admin.get("/admin").text


def test_the_nightly_runner_records_runs(server, tmp_path):
    run = wait_for(lambda: runs(tmp_path))[0]
    assert run["job"] == "erase-deleted" and run["trigger"] == "start" and "error" not in run


def test_no_second_start_while_one_runs(tmp_path):
    release = threading.Event()
    jobs = Jobs(tmp_path, [Job("slow", "Slow", "Waits.", "By hand", lambda: release.wait(5) and {})])
    assert jobs.start("slow") and jobs.running("slow")
    assert not jobs.start("slow") and jobs.run("slow", "night") is None
    release.set()
    wait_for(lambda: not jobs.running("slow"))
    assert [r["trigger"] for r in jobs.finished()] == ["hand"]


def test_a_failing_job_records_the_error_and_only_the_last_runs_stay(tmp_path):
    jobs = Jobs(tmp_path, [Job("broken", "Broken", "Fails.", "By hand", lambda: 1 / 0)])
    for _ in range(55):
        jobs.run("broken", "hand")
    assert len(jobs.finished()) == 50 and jobs.finished()[0]["error"] == "ZeroDivisionError"
    assert len(Jobs(tmp_path, []).finished()) == 50  # survives a restart


def wrong_tries(guest, forwarded, n=5):
    for _ in range(n):
        guest.post("/admin/login", data={"token": "guess"}, headers={"X-Forwarded-For": forwarded})


def test_without_a_trusted_proxy_its_header_is_ignored(guest):
    """Otherwise anybody could choose a new address for every try."""
    for n in range(5):
        guest.post("/admin/login", data={"token": "guess"}, headers={"X-Forwarded-For": f"10.0.0.{n}"})
    assert guest.post("/admin/login", data={"token": TOKEN}).status_code == 429


@pytest.mark.parametrize("trusted_proxies", [1])
def test_behind_the_proxy_every_visitor_has_tries_of_their_own(guest):
    wrong_tries(guest, "203.0.113.9")
    blocked = guest.post("/admin/login", data={"token": TOKEN}, headers={"X-Forwarded-For": "203.0.113.9"})
    assert blocked.status_code == 429
    # An attacker can't lock out the owner, and a value they add in front doesn't count.
    page = guest.post(
        "/admin/login", data={"token": TOKEN}, headers={"X-Forwarded-For": "203.0.113.9, 198.51.100.7"}
    )
    assert page.status_code == 200 and "Accounts" in page.text


def test_the_number_of_proxies_is_read(monkeypatch):
    from test_cli import ENV

    from peoplebase.app import Settings

    assert Settings.from_env(ENV).trusted_proxies == 0
    assert Settings.from_env(ENV | {"TRUSTED_PROXIES": "1"}).trusted_proxies == 1
    with pytest.raises(SystemExit, match="TRUSTED_PROXIES"):
        Settings.from_env(ENV | {"TRUSTED_PROXIES": "many"})
