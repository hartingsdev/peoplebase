"""Starts the app on this computer, with made-up contacts and without a real sign-in.

    uv run python scripts/preview.py

Only for trying things out: the test identity provider lets everyone in, so it listens on 127.0.0.1 only.
The data lives in data/preview. Delete that folder to start from scratch.
--samples adds sample people that are missing. --lang en or de switches the language, without it the
stored one stays.
"""

import argparse
import sys
import threading
from datetime import datetime, timedelta
from html import escape
from pathlib import Path
from typing import ClassVar

import uvicorn
from starlette.responses import HTMLResponse

ROOT = Path(__file__).parent.parent
sys.path.insert(0, str(ROOT / "tests"))

from identity_provider import IdentityProvider

from peoplebase.accounts import Accounts
from peoplebase.app import Settings, create_app
from peoplebase.dates import TIMEZONE
from peoplebase.i18n import CATALOGUES
from peoplebase.service import ContactService

ACTOR = "Sample"


# First name, last name, gender, birthday, job, how met, circles
PEOPLE = (
    ("Anna", "Muster", "f", "", "Carpenter", "Choir in Aachen, since 2014", ["Family"]),
    ("Ben", "Muster", "m", "--05-06", "", "Anna’s son", ["Family"]),
    ("Cem", "Sample", "m", "2000-02-29", "Engineer", "Climbing, since 2018", ["Friends"]),
    ("Dora", "Test", "f", "~1980", "", "Neighbour", []),
    ("David", "Okonkwo", "m", "1983-03-03", "Doctor", "Through Anna", ["Family"]),
    ("Clara", "Muster", "f", "2019-08-17", "", "Anna’s daughter", ["Family"]),
    ("Gisela", "Muster-Brandt", "f", "1957-01-11", "", "Anna’s mother", ["Family"]),
    ("Jonas", "Brandt", "m", "1988-05", "Photographer", "Anna’s brother", ["Family"]),
    ("Greta", "Voss", "f", "1984-06-09", "Teacher", "Choir in Aachen", ["Friends", "Choir"]),
    ("Fatima", "Haddad", "f", "1986-12-30", "Architect", "University", ["Friends"]),
    ("Oskar", "Reuter", "m", "1990-09-14", "", "Board game night", ["Friends"]),
    ("Marek", "Novák", "m", "1979", "Team lead", "Work, since 2021", ["Work"]),
    ("Özlem", "Aydın", "f", "1992-11-06", "Developer", "Work, platform team", ["Work"]),
    ("Lena", "Fischer", "", "", "", "", []),
    ("Tom", "Engel", "", "", "", "", []),
)
# Person, is the, of, since, until. {soon} is a round anniversary in a few days.
RELATIONSHIPS = (
    ("Ben", "child", "Anna"),
    ("Clara", "child", "Anna"),
    ("Ben", "child", "David"),
    ("Clara", "child", "David"),
    ("Ben", "sibling", "Clara"),
    ("David", "spouse", "Anna", "{soon}"),
    ("Gisela", "parent", "Anna"),
    ("Gisela", "parent", "Jonas"),
    ("Jonas", "sibling", "Anna"),
    ("Cem", "best_friend", "Anna"),
    ("Greta", "friend", "Anna"),
    ("Greta", "colleague", "Anna", "2018", "2021"),
    ("Oskar", "friend", "Cem"),
    ("Fatima", "friend", "Cem"),
    ("Marek", "manager", "Cem", "2021"),
    ("Özlem", "colleague", "Cem"),
)
# Days ago, type, title, place, people
MOMENTS = (
    (2, "meetup", "Climbing", "Climbing hall", ("Cem", "Fatima", "Oskar")),
    (9, "call", "", "", ("Greta",)),
    (23, "meetup", "Barbecue by the lake", "Lake Rursee", ("Anna", "David", "Cem")),
    (60, "message", "Holiday photos", "", ("Jonas",)),
)


def samples(v: ContactService) -> None:
    """Creates whoever is missing. People who already exist stay as they are."""
    uid = {k["first_name"]: k["uid"] for k in v.contacts()}
    for number, (first_name, last_name, gender, birthday, job, how_met, circles) in enumerate(PEOPLE):
        if first_name in uid:
            continue
        soon = datetime.now(TIMEZONE).date() + timedelta(days=9)
        uid[first_name] = v.create(
            {
                "first_name": first_name,
                "last_name": last_name,
                "gender": gender,
                "birthday": f"1986-{soon:%m-%d}" if first_name == "Anna" else birthday,
                "job": job,
                "how_met": how_met,
                "circles": circles,
                "phones": [{"value": f"+49 241 55501{number:02}", "label": "Mobile"}],
            },
            ACTOR,
        )
    soon = datetime.now(TIMEZONE).date() + timedelta(days=20)
    for person, kind, of, *period in RELATIONSHIPS:
        period = [value.format(soon=f"{soon.year - 10}-{soon:%m-%d}") for value in period]
        v.set_relationship(uid[person], kind, uid[of], ACTOR, *period)
    if not any(k["entries"]["moment"] for k in v.contacts()):
        for days, kind, title, place, (first, *others) in MOMENTS:
            day = (datetime.now(TIMEZONE).date() - timedelta(days=days)).isoformat()
            details = {"value": kind, "title": title, "date": day, "place": place}
            details["people"] = [uid[name] for name in others]
            v.set_entry(uid[first], "moment", details, ACTOR)


class Choice(IdentityProvider):
    """Asks who you are, to try out several accounts. The first one has the sample people."""

    people: ClassVar = {"the-owner": "Robin Sample", "somebody-else": "Kim Sample"}

    async def authorize(self, request):
        chosen = request.query_params.get("as")
        if chosen in self.people:
            self.sub, self.name = chosen, self.people[chosen]
            return await super().authorize(request)
        links = "".join(
            f'<p><a href="{escape(str(request.url.include_query_params(**{"as": sub})))}">{name}</a></p>'
            for sub, name in self.people.items()
        )
        return HTMLResponse(f"<title>Preview</title><h1>Who are you?</h1>{links}")


def main() -> None:
    p = argparse.ArgumentParser(description="Preview with made-up contacts")
    p.add_argument("--samples", action="store_true", help="add missing sample people")
    p.add_argument("--lang", choices=CATALOGUES, help="default: the stored language")
    a = p.parse_args()

    provider = Choice("http://127.0.0.1:8001")
    sign_in_server = uvicorn.Server(uvicorn.Config(provider.app, port=8001, log_level="warning"))
    threading.Thread(target=sign_in_server.run, daemon=True).start()

    folder = ROOT / "data" / "preview"
    accounts = Accounts(folder)
    owner = accounts.open(provider.sub)
    if a.lang:
        owner.service.set_language(a.lang)
    if not owner.store.history():
        owner.store.see_news("")  # like after an update, so that the dot is there to see
    if not owner.store.history() or a.samples:
        samples(owner.service)
    e = Settings(
        origin="http://localhost:8000",
        data_dir=folder,
        oidc_issuer=provider.issuer,
        oidc_client_id=provider.client_id,
        oidc_client_secret=provider.client_secret,
        mcp_oidc_issuer=provider.agent_issuer,
        mcp_oidc_client_id=provider.agent_client_id,
    )
    print("Preview: http://localhost:8000  (stop with Ctrl+C)", flush=True)
    uvicorn.run(create_app(e, accounts), port=8000, log_level="warning")


if __name__ == "__main__":
    main()
