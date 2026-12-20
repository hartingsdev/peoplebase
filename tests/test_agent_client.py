"""AI agents can have a client of their own at the identity provider, apart from the one for the browser."""

from dataclasses import replace

import httpx
import pytest
from playwright.sync_api import expect
from test_cli import ENV
from test_interface import browser  # noqa: F401
from test_mcp import call_tools, status

from peoplebase.app import Settings

AGENT = {"MCP_OIDC_ISSUER": "https://id.example.org/o/k-agent/", "MCP_OIDC_CLIENT_ID": "k-agent"}


@pytest.fixture
def settings(settings, identity_provider):
    return replace(
        settings,
        mcp_oidc_issuer=identity_provider.agent_issuer,
        mcp_oidc_client_id=identity_provider.agent_client_id,
    )


def test_an_agent_signs_in_with_its_own_client(server, identity_provider, service):
    details = httpx.get(server + "/.well-known/oauth-protected-resource/mcp").json()
    assert details["authorization_servers"] == [identity_provider.agent_issuer]
    token = identity_provider.sign_for_agent()
    call_tools(server, token, ("create_contact", {"fields": {"first_name": "Anna"}}))
    assert service.history()[0]["actor"] == "AI (OAuth)"
    assert status(server, identity_provider.sign_for_agent(aud=server + "/mcp")).status_code == 200


def test_the_client_of_the_browser_no_longer_opens_anything_for_programs(server, identity_provider):
    token = identity_provider.sign()
    assert status(server, token).status_code == 401
    export = httpx.get(server + "/export", headers={"Authorization": f"Bearer {token}"})
    assert export.status_code != 200


def test_issuer_and_recipient_are_checked_as_a_pair(server, identity_provider):
    p = identity_provider
    for mixed in (
        {"iss": p.issuer},
        {"aud": p.client_id},
        {"sub": "someone-else"},
        {"at_hash": "x"},
        {"nonce": "x"},
    ):
        assert status(server, p.sign_for_agent(**mixed)).status_code == 401, mixed


def test_the_browser_and_api_keys_work_as_before(me, server, store):
    assert me.get("/people").status_code == 200
    assert status(server, store.create_key("Assistant", "api")).status_code == 200


def test_the_settings_name_the_client_for_agents(me, identity_provider):
    page = me.get("/settings").text
    assert f"<code>{identity_provider.agent_client_id}</code>" in page
    assert "Leave the secret empty" in page


def test_one_agent_is_explained_at_a_time(browser):  # noqa: F811
    browser.goto("/settings")
    agents = browser.locator("section[aria-labelledby=agents]")
    expect(agents.locator("details[open]")).to_have_count(0)
    agents.locator("summary", has_text="Claude").first.click()
    expect(agents.locator("details[open] > summary")).to_have_text(["Claude"])
    agents.locator("summary", has_text="Codex").click()
    expect(agents.locator("details[open] > summary")).to_have_text(["Codex"])


def test_both_settings_are_read():
    s = Settings.from_env(ENV | AGENT)
    assert (s.mcp_oidc_issuer, s.mcp_oidc_client_id) == tuple(AGENT.values())
    assert Settings.from_env(ENV).mcp_oidc_issuer == ""


@pytest.mark.parametrize(
    "error, reason",
    [
        ({"MCP_OIDC_ISSUER": ""}, "belong together"),
        ({"MCP_OIDC_CLIENT_ID": ""}, "belong together"),
        ({"MCP_OIDC_ISSUER": ENV["OIDC_ISSUER"]}, "own"),
        # Whoever chooses IDs at another provider could choose the one of the owner.
        ({"MCP_OIDC_ISSUER": "https://elsewhere.example.org/o/k-agent/"}, "same provider"),
    ],
)
def test_half_or_dangerous_settings_abort(error, reason):
    with pytest.raises(SystemExit, match=reason):
        Settings.from_env(ENV | AGENT | error)
