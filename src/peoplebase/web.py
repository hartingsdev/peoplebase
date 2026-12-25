"""Web interface: viewing and editing."""

import base64
import hashlib
import json
import logging
import re
import secrets
import time
import zlib
from collections import Counter
from collections.abc import Collection
from datetime import UTC, date, datetime, timedelta
from functools import cache
from itertools import groupby
from pathlib import Path
from urllib.parse import quote_plus, urlencode, urlsplit

import httpx
from jinja2 import Environment, PackageLoader, StrictUndefined
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import FormData, MutableHeaders
from starlette.requests import Request
from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from starlette.routing import Mount, Route, Router
from starlette.staticfiles import StaticFiles

from . import feedback, forms, presence, whats_new
from . import relationships as rel
from .about import LICENSE_URL, SOURCE_URL, packages
from .accounts import Account, Accounts
from .appearance import current_theme, select_theme
from .auth import Oidc, SignInFailed, TokenVerifier
from .changes import GENDERS, display_value
from .dates import MONTHS, WEEKDAYS, format_date, parse_date
from .dav import Conflict
from .entries import KINDS as ENTRY_KINDS
from .entries import overdue, summary
from .i18n import DEFAULT, capitalized, current, in_all_languages, names, plural, q, select_language, t
from .merging import JOINABLE
from .service import CircleExists, NotFound
from .store import BROWSER, REMINDER_CHOICES, TIMEZONE
from .text import searchable
from .vcard import FIELD_LABELS, InvalidInput, has_day, image_type

SESSION_DURATION = timedelta(days=30)
ACTOR = BROWSER
MAX_PHOTO_SIZE = 20_000_000
MAX_PICTURE_SIZE = 900_000  # a form field may hold 1 MB
PICTURE_SHAPES = ("wide", "narrow")  # of the network: for a computer and for a phone
SECRET_SHOWN_WITHIN = 300  # seconds
# By closeness, the closest first.
FAMILY = (
    *("parent", "step_parent", "sibling", "spouse", "engaged", "partner", "child", "step_child"),
    *("grandparent", "grandchild", "aunt_uncle", "niece_nephew", "cousin", "godparent", "godchild"),
)


# Who stands side by side as a couple, as in network-layout.js
@cache
def layout_version() -> str:
    """Changes with the code that arranges the network, so that no picture of an older one is shown again."""
    static = Path(__file__).parent / "static"
    code = b"".join(
        (static / name).read_bytes()
        for name in ("network-layout.js", "network-lines.js", "network-picture.js")
    )
    return hashlib.sha256(code).hexdigest()[:16]


COUPLES = ("spouse", "engaged", "partner")
GROUPS = (
    (q("Family"), FAMILY),
    (q("Friendship"), ("best_friend", "friend")),
    (q("Love"), ("date", "lover", "in_love_with", "loved_by", "ex")),
    (q("Work"), ("manager", "mentor", "colleague", "report", "mentee")),
    (q("Everyday"), ("landlord", "tenant", "neighbour", "acquaintance", "other")),
)
# Whole sentences for the network. Whatever is missing here reads "Ben is the son of Anna".
SENTENCE = q("{a} is the {relationship} of {b}")
SENTENCES = {
    "sibling": q("{a} and {b} are siblings"),
    "spouse": q("{a} is married to {b}"),
    "engaged": q("{a} and {b} are engaged"),
    "partner": q("{a} and {b} are partners"),
    "friend": q("{a} and {b} are friends"),
    "best_friend": q("{a} and {b} are close friends"),
    "date": q("{a} and {b} are dating"),
    "lover": q("{a} and {b} are lovers"),
    "in_love_with": q("{a} is in love with {b}"),
    "loved_by": q("{b} is in love with {a}"),
    "ex": q("{a} and {b} are separated"),
    "colleague": q("{a} and {b} work together"),
    "neighbour": q("{a} and {b} are neighbours"),
    "acquaintance": q("{a} and {b} know each other"),
    "other": q("{a} and {b}: {relationship}"),
    "manager": q("{a} manages {b}"),
    "report": q("{a} reports to {b}"),
}
# All texts that network.js fills in itself. The others are in network.html.
NETWORK_TEXTS = {
    "hidden": q("{n} hidden"),
    "connect": q("Connect"),
    "choose": q("Who belongs to {name}?"),
    "not_connected": q("Not connected yet."),
    "direct": q("Directly connected."),
    "through": q("Connected through {names}."),
    "circle": q("Circle"),
    "you": q("You"),
    "family": q("{name} family"),
    "family_hint": q("{n} people who are related or married to each other"),
    # By the distance from the owner, older ones positive
    "generation_3": q("Great-grandparents"),
    "generation_2": q("Grandparents"),
    "generation_1": q("Parents"),
    "generation_0": q("Your generation"),
    "generation_-1": q("Children"),
    "generation_-2": q("Grandchildren"),
    "generation_-3": q("Great-grandchildren"),
    "and": q("{a} and {b}"),
    "nothing_found": q("Nobody found"),
    "connections": q("{name}, connections: {n}"),
    "no_connection": q("No connection to the server. Please try again."),
    "earlier": q("Earlier: {text}"),
    "more": q("Show more"),
    "less": q("Show less"),
}
# How long access can be valid, in days
PERIODS = {30: q("30 days"), 90: q("90 days"), 365: q("1 year")}
log = logging.getLogger(__name__)
SECURITY_HEADERS = {
    "Content-Security-Policy": "default-src 'self'; object-src 'none'; base-uri 'none';"
    " form-action 'self'; frame-ancestors 'none'",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "same-origin",
}


def for_programs(path: str) -> bool:
    """Sync, tools for an AI and what they ask first. Everything else is a page."""
    return path == "/mcp" or path.startswith(("/dav/", "/.well-known/"))


class SecurityMiddleware:
    """Security headers for all responses, and only our own forms may change anything.

    The language is the last one of this browser, until it is clear whose pages follow."""

    def __init__(self, app, origin: str):
        self.app, self.origin = app, origin

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or for_programs(scope["path"]):
            return await self.app(scope, receive, send)

        async def with_headers(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    headers[name] = value
                # Files of the page are checked again every time, so that a new version shows at once.
                static = scope["path"].startswith("/static/")
                headers["Cache-Control"] = "no-cache" if static else "no-store"
            await send(message)

        select_language(scope["session"].get("language", DEFAULT))
        select_theme(scope["session"].get("theme", ""))
        if scope["method"] not in ("GET", "HEAD") and Request(scope).headers.get("origin") != self.origin:
            response = PlainTextResponse(t("This request didn’t come from this site."), 403)
            return await response(scope, receive, with_headers)
        await self.app(scope, receive, with_headers)


def slug(uid: str) -> str:
    """A UID may contain anything, even slashes. It is encoded for URLs if necessary."""
    if re.fullmatch(r"[A-Za-z0-9_@-][A-Za-z0-9._@-]*", uid):
        return uid
    return "~" + base64.urlsafe_b64encode(uid.encode()).decode().rstrip("=")


def uid_from(slug: str) -> str:
    if not slug.startswith("~"):
        return slug
    return base64.urlsafe_b64decode(slug[1:] + "=" * (-len(slug[1:]) % 4)).decode()


def timestamp(value: str | None) -> str:
    if not value:
        return t("never")
    local = datetime.fromisoformat(value).astimezone(TIMEZONE)
    return f"{format_date(local.date().isoformat())}, {local:%H:%M}"


def in_days(days: int) -> str:
    return {0: t("today"), 1: t("tomorrow")}.get(days) or t("in {n} days", n=days)


def age(birthday: str, today: date | None = None) -> str:
    """How old somebody is. Only about, if this year's birthday can be before or after today."""
    if not birthday or birthday.startswith("--"):
        return ""
    today = today or datetime.now(TIMEZONE).date()
    year, *rest = map(int, birthday.removeprefix("~").split("-"))
    so_far = [today.month, today.day][: len(rest)]
    years = today.year - year - (so_far < rest)
    if len(rest) < 2 and so_far == rest:
        return plural(years, "about {n} year old", "about {n} years old") if years > 0 else ""
    return plural(years, "{n} year old", "{n} years old") if years >= 0 else ""


def initial_letter(name: str) -> str:
    """The letter a name is listed under. Umlauts are listed under their base letter."""
    first = searchable(name)[:1].upper()
    return first if first.isalpha() else "#"


def initials(k: dict) -> str:
    parts = [k["first_name"], k["last_name"]] if k["first_name"] or k["last_name"] else [k["name"]]
    return "".join(next((z for z in part if z.isalnum()), "") for part in parts).upper()


def short_names(people: list[dict]) -> dict[str, str]:
    """Short names for the network. If two people share one, the first letter of the last name helps."""
    counts = Counter(p["first_name"] for p in people)
    return {
        p["uid"]: (p["first_name"] or p["name"])
        + (
            f" {p['last_name'][0]}."
            if p["first_name"] and p["last_name"] and counts[p["first_name"]] > 1
            else ""
        )
        + (" †" if p["deceased"] else "")
        for p in people
    }


def by_letter(contacts: list[dict]) -> list[tuple[str, list[dict]]]:
    return [(b, list(group)) for b, group in groupby(contacts, lambda k: initial_letter(k["name"]))]


def by_day(history: list[dict]) -> list[tuple[str, list[dict]]]:
    """The history, divided into today, yesterday and older days."""
    today = datetime.now(UTC).astimezone(TIMEZONE).date()

    def day(entry):
        return datetime.fromisoformat(entry["time"]).astimezone(TIMEZONE).date()

    recent = {today: t("Today"), today - timedelta(days=1): t("Yesterday")}
    return [(recent.get(when) or format_date(when.isoformat()), list(g)) for when, g in groupby(history, day)]


def hostname(address: str) -> str:
    """`https://photos.example.org/p/1` becomes `photos.example.org`."""
    return urlsplit(address).hostname or address


def recent_day(iso: str) -> str:
    """A date in the middle of a line. The last two days have a name."""
    today = datetime.now(UTC).astimezone(TIMEZONE).date()
    names = {today.isoformat(): t("today"), (today - timedelta(days=1)).isoformat(): t("yesterday")}
    return names.get(iso) or format_date(iso)


def local_day(value: str) -> str:
    return datetime.fromisoformat(value).astimezone(TIMEZONE).date().isoformat()


def short_day(iso: str) -> str:
    """Within the last week the weekday is enough."""
    today, day = datetime.now(TIMEZONE).date(), date.fromisoformat(iso) if len(iso) == 10 else None
    if day and 1 < (today - day).days < 7:
        return t(WEEKDAYS[day.weekday()])
    text = capitalized(recent_day(iso))
    return text.removesuffix(f" {today.year}") if day else text


def day_and_month(iso: str) -> str:
    return format_date("--" + iso[5:])


def weekday_of(iso: str) -> str:
    return t(WEEKDAYS[date.fromisoformat(iso).weekday()])


def last_contact_line(last: dict, today: date | None = None) -> str:
    """ "Last contact 12 days ago, board game night", only as precise as the date is."""
    today = today or datetime.now(TIMEZONE).date()
    what = last["title"] or t(ENTRY_KINDS["moment"].choices.get(last["type"], last["type"]))
    when = last["date"]
    if len(when) == 4:
        return t("Last contact in {year}, {what}", year=when, what=what)
    if len(when) == 7:
        return t("Last contact in {month}, {what}", month=format_date(when), what=what)
    days = (today - date.fromisoformat(when)).days
    if days == 0:
        return t("Last contact today, {what}", what=what)
    if days == 1:
        return t("Last contact yesterday, {what}", what=what)
    return t("Last contact {n} days ago, {what}", n=days, what=what)


def dialable(number: str) -> str:
    """A phone number for links: `+49 (0) 171 23-45` becomes `+491712345`."""
    digits = re.sub(r"[^\d+*#]", "", number.replace("(0)", ""))
    return re.sub(r"^00", "+", digits)


def telegram_name(value: str) -> str:
    """The name without @, or a phone number."""
    return dialable(value) if re.fullmatch(r"[\d\s()+/.-]+", value) else value.removeprefix("@")


# Address, how the value has to look, and what makes it look like that. Numbers need a country code.
MESSENGERS = {
    "signal": ("https://signal.me/#p/{}", r"\+\d+", dialable),
    "whatsapp": ("https://wa.me/{digits}", r"\+\d+", dialable),
    "telegram": ("https://t.me/{}", r"\+\d+|[^\W\d]\w*", telegram_name),
    "threema": ("https://threema.id/{}", r"[A-Z0-9*]{8}", str.upper),
}


# A domain name, maybe with a port and a path, as people type the address of a website
DOMAIN = re.compile(r"(?:[\w-]+\.)+[^\W\d_]{2,}(?::\d+)?(?:[/?#]\S*)?")


def website_url(value: str) -> str | None:
    """Where a contact method leads in the browser, if it is a website."""
    if value.startswith(("https://", "http://")):
        return value
    return f"https://{value}" if DOMAIN.fullmatch(value) else None


def message_link(k: dict) -> str | None:
    """Where to write to someone: the first messenger in the contact, otherwise a text message."""
    for method in k["contact_methods"]:
        messenger, value = MESSENGERS.get(method["label"].strip().lower()), method["value"].strip()
        if messenger and value.startswith("https://"):
            return value
        if messenger:
            address, pattern, clean = messenger
            if re.fullmatch(pattern, clean(value)):
                return address.format(clean(value), digits=clean(value).lstrip("+"))
    mobile, fax = (in_all_languages(source) for source in ("Mobile", "Fax"))
    numbers = [n for n in k["phones"] if n["label"] not in fax and dialable(n["value"])]
    numbers.sort(key=lambda n: n["label"] not in mobile)
    return f"sms:{dialable(numbers[0]['value'])}" if numbers else None


# Where the map button leads. "ask" offers all of them.
MAP_SERVICES = {
    "openstreetmap": ("OpenStreetMap", "https://www.openstreetmap.org/search?query="),
    "google": ("Google Maps", "https://www.google.com/maps/search/?api=1&query="),
    "apple": ("Apple Maps", "https://maps.apple.com/?q="),
}


def map_link(address: dict, service: str) -> str:
    """A search for the address in a map service."""
    parts = [address.get(part) or "" for part in ("street", "postal_code", "city", "country")]
    query = " ".join(" ".join(parts).split())
    return MAP_SERVICES[service][1] + quote_plus(query)


def color(k: dict) -> str:
    """Everyone keeps their colour, on every page and after every restart."""
    return f"f{zlib.crc32(k['uid'].encode()) % 12}"


def since(value: str | None) -> str:
    if not value:
        return t("Here for a while")
    today = datetime.now(UTC).astimezone(TIMEZONE).date()
    day = datetime.fromisoformat(value).astimezone(TIMEZONE).date()
    days = (today - day).days
    return {0: t("Today"), 1: t("Yesterday")}.get(days) or (
        t("{n} days ago", n=days) if days < 14 else format_date(day.isoformat())
    )


def subtitle(k: dict) -> str:
    """What helps to recognise someone in a list."""
    cities = [a["city"] for a in k["addresses"] if a["city"]]
    return (
        k["how_met"].split("\n")[0]
        or ", ".join(w for w in (k["job"], k["company"]) if w)
        or (cities or [""])[0]
    )


def time_of_day(value: str) -> str:
    return f"{datetime.fromisoformat(value).astimezone(TIMEZONE):%H:%M}"


def grouped_relationships(
    relationships: list[dict], contacts: dict[str, dict], couples: Collection[frozenset[str]] = ()
) -> list[tuple[str, list[dict]]]:
    """Sorts relationships into groups: the closest first, couples side by side, then by name.

    `couples` are pairs of uids who are together now. What is over comes last."""
    people = [{**contacts[b["uid"]], **b} for b in relationships if b["uid"] in contacts]
    groups = []
    for name, kinds in GROUPS:
        group = sorted(
            (p for p in people if p["kind"] in kinds),
            key=lambda p: (p.get("ended", False), kinds.index(p["kind"]), searchable(p["name"])),
        )
        if group:
            groups.append((t(name), _couples_together(group, couples)))
    return groups


def _couples_together(people: list[dict], couples: Collection[frozenset[str]]) -> list[dict]:
    """Whoever is together with someone before them follows that person directly."""
    left, ordered = list(people), []
    while left:
        waiting = [left.pop(0)]
        while waiting:
            p = waiting.pop(0)
            ordered.append(p)
            joined = [
                o
                for o in left
                if frozenset((p["uid"], o["uid"])) in couples
                and o.get("ended", False) == p.get("ended", False)
            ]
            left = [o for o in left if o not in joined]
            waiting += joined
    return ordered


def kind_groups() -> list[tuple[str, list[tuple[str, str]]]]:
    """All kinds of relationships to choose from, grouped as they are shown."""
    return [(t(name), [(kind, rel.label(kind)) for kind in kinds]) for name, kinds in GROUPS]


TEMPLATES = Environment(
    loader=PackageLoader("peoplebase", "templates"), autoescape=True, undefined=StrictUndefined
)
TEMPLATES.filters |= {
    "slug": slug,
    "timestamp": timestamp,
    "in_days": in_days,
    "age": age,
    "has_day": has_day,
    "initials": initials,
    "time_of_day": time_of_day,
    "color": color,
    "format_date": format_date,
    "hostname": hostname,
    "short_day": short_day,
    "day_and_month": day_and_month,
    "weekday_of": weekday_of,
    "plus_days": lambda day, days: day + timedelta(days=days),
    "local_day": local_day,
    "summary": summary,
    "last_contact_line": last_contact_line,
    "overdue": lambda e: overdue(e, datetime.now(TIMEZONE).date().isoformat()),
    "recent_day": recent_day,
    "period": lambda b: rel.period(b["since"], b["until"]),
    "dialable": dialable,
    "message_link": message_link,
    "map_link": map_link,
    "website_url": website_url,
    "since": since,
    "subtitle": subtitle,
    "capitalized": capitalized,
}
TEMPLATES.globals |= {
    "t": t,
    "plural": plural,
    "language": current,
    "theme": current_theme,
    "map_services": MAP_SERVICES,
}


def page(name: str, status: int = 200, **values) -> HTMLResponse:
    return HTMLResponse(TEMPLATES.get_template(name).render(**values), status)


def message_page(text: str, status: int, **values) -> HTMLResponse:
    return page("message.html", status, text=text, **values)


def own_path(wanted: str, otherwise: str) -> str:
    """Where a form wants to go back to, as long as that is on this site."""
    return wanted if wanted.startswith("/") and not wanted.startswith(("//", "/\\")) else otherwise


# The calendar pages through these years. Anything else shows the current month.
CALENDAR_YEARS = range(1900, 2201)


def shown_month(wanted: str, today: date) -> date:
    """The first day of the month in the address, `2030-05`."""
    match = re.fullmatch(r"(\d{4})-(0[1-9]|1[0-2])", wanted)
    if match and int(match[1]) in CALENDAR_YEARS:
        return date(int(match[1]), int(match[2]), 1)
    return today.replace(day=1)


def redirect(path: str) -> RedirectResponse:
    return RedirectResponse(path, 303)


def account_pages(
    account: Account, origin: str, version: str, agent_client_id: str, github: feedback.GitHubApp | None
) -> Router:
    """All pages of one account. They only have the objects of this account, so there is nothing to mix up."""
    service, store = account.service, account.store
    reports = feedback.Limit()

    def off_devices(contacts: list[dict]) -> list[dict]:
        """Archived ones have a view of their own."""
        return [k for k in contacts if k["off_devices"] in ("never", "rules")]

    def no_calendar(contacts: list[dict]) -> list[dict]:
        return [k for k in contacts if k["no_birthday_event"]]

    def view(name: str, section: str, status: int = 200, **values) -> HTMLResponse:
        """A page with navigation and the numbers in it."""
        current = service.contacts()
        sidebar = {
            "everyone": len(current),
            "off_devices": len(off_devices(current)),
            "no_calendar": len(no_calendar(current)),
            "archive": len(service.contacts(archived=True)),
            "incomplete": len(service.contacts_to_complete()),
            "birthdays": len(service.upcoming_birthdays(30)),
            "circles": service.circles(current_only=True),
            "expiring": sum(k["days_left"] is not None and k["days_left"] < 14 for k in access()),
            "news": store.has_news(),
            "feedback": bool(feedback.REPOSITORY),
            # Contact -> the number of its oldest open conflict
            "conflicts": {c["uid"]: c["number"] for c in reversed(service.open_conflicts())},
        }
        # Tells another page whether the picture of the network has to be worked out again.
        latest = service.history(limit=1)
        stamp = f"{latest[0]['id'] if latest else 0}-{layout_version()}"
        return page(
            name, status, section=section, sidebar=sidebar, account=account.id, network_stamp=stamp, **values
        )

    def flash(request, text: str, can_undo: bool = False, undo: int | None = None) -> None:
        """What has just worked. Appears once, on the next page. `undo` is the number of an action that a
        button there takes back, `can_undo` only leads to the history."""
        request.session["success"] = {"text": text, "can_undo": can_undo, "undo": undo}

    def notice(request) -> dict | None:
        return request.session.pop("success", None)

    def endpoint(function):
        """Reads the form and shows errors from the service as a page."""

        async def respond(request):
            f = FormData()
            if request.method == "POST":
                if int(request.headers.get("content-length", 0)) > MAX_PHOTO_SIZE:
                    return message_page(t("That file is too big, the limit is 20 MB."), 413)
                values = (await request.form()).multi_items()
                f = FormData([(k, w if isinstance(w, str) else await w.read()) for k, w in values])
            try:
                return await run_in_threadpool(function, request, f)
            except (NotFound, Conflict, InvalidInput, KeyError, ValueError) as error:
                status = {NotFound: 404, Conflict: 409}.get(type(error), 400)
                if request.headers.get("x-fragment"):
                    return PlainTextResponse(str(error), status)
                return message_page(str(error), status)

        return respond

    # --- Contacts ---

    def selection(request) -> dict:
        """Who is in the list: by search, circle or one of the fixed views."""
        q = request.query_params
        search, circle, view = q.get("search", "").strip(), q.get("circle", ""), q.get("view", "")
        sort = "last_contact" if q.get("sort") == "last_contact" else ""
        interest = q.get("interest", "")
        if view == "to-complete":
            title, contacts = t("To complete"), service.contacts_to_complete()
        elif view == "birthdays":
            title, contacts = t("Birthdays"), with_contact(service.upcoming_birthdays(366))
        elif view == "conflicts":
            open_ones = {c["uid"] for c in service.open_conflicts()}
            title, contacts = t("Conflicts"), [k for k in service.everyone() if k["uid"] in open_ones]
        elif view == "archive":
            title, contacts = t("Archive|view"), service.contacts(archived=True)
        elif view == "off-devices":
            title, contacts = t("Not on devices"), off_devices(service.contacts())
        elif view == "no-calendar":
            title, contacts = t("Not in the calendar"), no_calendar(service.contacts())
        else:
            view, title = "", interest or circle or t("Everyone")
            contacts = service.contacts(search, by=sort or "name", interest=interest)
        if view:  # the fixed views have an order of their own
            sort = interest = ""
        if circle:
            contacts = [k for k in contacts if circle in k["circles"]]
        if search and view:
            found = {k["uid"] for k in service.contacts(search, archived=view == "archive")}
            contacts = [k for k in contacts if k["uid"] in found]
        groups = (
            [("", contacts)]
            if view or sort
            else by_letter([k for k in contacts if not (k["me"] or k["archived"])])
        )
        if not (view or sort) and (archived := [k for k in contacts if k["archived"]]):
            groups.append((t("Archived"), archived))
        if not (view or sort) and (me := [k for k in contacts if k["me"]]):
            groups.insert(0, (t("You"), me))

        def address(**values) -> str:
            query = urlencode([(n, w) for n, w in values.items() if w])
            return f"?{query}" if query else ""

        query_string = address(view=view, circle=circle, interest=interest, search=search, sort=sort)
        return {
            "search": search,
            "circle": circle,
            "interest": interest,
            "view": view,
            "title": title,
            "groups": groups,
            "count": len(contacts),
            "duplicates": 0
            if interest or circle or search or view == "birthdays"
            else len(service.duplicates()),
            "sort": sort,
            "orders": []
            if view
            else [
                (
                    name,
                    "/people" + address(circle=circle, interest=interest, search=search, sort=order),
                    order == sort,
                )
                for name, order in ((t("By name"), ""), (t("Longest without contact"), "last_contact"))
            ],
            "add_me": not (view or circle or interest or search or sort or any(k["me"] for k in contacts)),
            "query_string": query_string,
        }

    def with_contact(birthdays: list[dict]) -> list[dict]:
        everyone = {k["uid"]: k for k in service.everyone()}
        return [{**everyone[g["uid"]], **g} for g in birthdays]

    def band(home: dict, everyone: dict, today: date) -> list[dict]:
        """One column per day around today, with whoever belongs to it. Narrow windows show fewer of them."""
        past, ahead = {}, {}
        for m in home["moments"]:
            past.setdefault(m["date"], []).append(m)
        for c in home["coming"]:
            ahead.setdefault(c["date"], []).append(c)
        result = []
        for distance in range(-18, 19):
            day = today + timedelta(days=distance)
            faces = {
                p["uid"]: (everyone[p["uid"]], m) for m in past.get(day.isoformat(), []) for p in m["people"]
            }
            result.append(
                {
                    "distance": distance,
                    "day": day.isoformat(),
                    "weekday": t(WEEKDAYS[day.weekday()]),
                    "monday": day.weekday() == 0 and abs(distance) > 1,
                    "faces": list(faces.values())[:4],
                    "coming": [(everyone[c["person"]["uid"]], c) for c in ahead.get(day.isoformat(), [])],
                }
            )
        return result

    def home_page(request, status: int = 200, entered: dict | None = None, error: str = ""):
        today = datetime.now(TIMEZONE).date()
        data, everyone = service.home(today), {k["uid"]: k for k in service.everyone()}
        days = band(data, everyone, today)
        day = request.query_params.get("day", "")
        if entered is None and re.fullmatch(r"\d{4}-\d\d-\d\d", day):
            entered = {"date_text": format_date(parse_date(day))}
        return view(
            "home.html",
            "home",
            status,
            home=data,
            everyone=everyone,
            band=days,
            rows=min(4, max(2, *(len(d["faces"]) + len(d["coming"]) for d in days))),
            today=today.isoformat(),
            weekday=t(WEEKDAYS[today.weekday()]),
            entered=entered,
            error=error,
            moment_kind=ENTRY_KINDS["moment"],
            companions=[k for k in everyone.values() if not (k["me"] or k["archived"])],
            incomplete=service.contacts_to_complete()[:3],
            conflicts=service.open_conflicts(),
            places=service.place_suggestions(),
            notice=notice(request),
        )

    def home(request, _):
        return home_page(request)

    def add_moment(request, f):
        details = {name: f.get(name, "") for name in ("value", "title", "date", "place", "text")}
        chosen = f.getlist("people")
        try:
            service.add_moment(chosen, details, ACTOR)
        except InvalidInput as error:
            entered = {**details, "date_text": details["date"], "people": chosen}
            return home_page(request, 400, entered, str(error))
        flash(request, t("Moment added."))
        return redirect("/")

    def calendar(request, _):
        today = datetime.now(TIMEZONE).date()
        query = request.query_params
        first = shown_month(query.get("month", ""), today)
        deceased, view_name = query.get("deceased") == "1", query.get("view") == "year" and "year" or ""

        def address(
            month: date | None = None, mode: str = view_name, with_deceased: bool = deceased, day: str = ""
        ):
            """A year keeps its month, so that switching back to the month finds it again."""
            wanted = {"view": mode} if mode else {}
            wanted |= {"month": f"{month:%Y-%m}"} if month else {}
            wanted |= {"day": day} if day else {}
            wanted |= {"deceased": "1"} if with_deceased else {}
            return "/calendar" + ("?" + urlencode(wanted) if wanted else "")

        born = {}
        for k in service.birthdays_in(first.year, None if view_name else first.month, deceased):
            born.setdefault(k["date"], []).append(k)
        shared = {
            "today": today,
            "deceased": deceased,
            "yearly": bool(view_name),
            "toggle": address(first, with_deceased=not deceased),
            "as_month": address(first, ""),
            "as_year": address(first, "year"),
        }
        if view_name:
            months = []
            for number in range(1, 13):
                start = date(first.year, number, 1)
                length = ((start + timedelta(days=31)).replace(day=1) - start).days
                days = [start + timedelta(days=n) for n in range(length)]
                months.append(
                    {
                        "name": t(MONTHS[number - 1]),
                        "link": address(start, ""),
                        "lead": start.weekday(),
                        "days": [(d, born.get(d.isoformat(), [])) for d in days],
                    }
                )
            try:
                chosen = date.fromisoformat(query.get("day", ""))
            except ValueError:
                chosen = None
            if chosen and chosen.year == first.year and born.get(chosen.isoformat()):
                chosen = (
                    chosen,
                    f"{chosen.day} {t(MONTHS[chosen.month - 1])}",
                    born.get(chosen.isoformat(), []),
                )
            else:
                chosen = None
            return view(
                "calendar.html",
                "calendar",
                title=str(first.year),
                months=months,
                chosen=chosen,
                previous=address(first.replace(year=first.year - 1)),
                current=address(today.replace(day=1)),
                following=address(first.replace(year=first.year + 1)),
                day_address=lambda d: address(first, day=d.isoformat()) + "#day",
                **shared,
            )
        after = (first + timedelta(days=31)).replace(day=1)
        days = [first + timedelta(days=n) for n in range((after - first).days)]
        return view(
            "calendar.html",
            "calendar",
            title=f"{t(MONTHS[first.month - 1])} {first.year}",
            weekdays=[t(name) for name in WEEKDAYS],
            days=[(day, day.isoformat(), born.get(day.isoformat(), [])) for day in days],
            empty=not born,
            previous=address((first - timedelta(days=1)).replace(day=1)),
            current=address(),
            following=address(after),
            **shared,
        )

    def people(request, _):
        return view("people.html", "people", k=None, w=selection(request), notice=notice(request))

    def person_data(uid: str) -> dict:
        k = service.contact(uid)
        everyone = {a["uid"]: a for a in service.everyone()}
        others = [a for a in everyone.values() if a["uid"] != uid]
        others.sort(key=lambda a: not a["me"])
        connected = {b["uid"] for b in k["relationships"]}
        return {
            "k": k,
            "others": others,
            "companions": sorted(
                (a for a in others if not a["me"]), key=lambda a: (a["archived"], searchable(a["name"]))
            ),
            "connected": connected,
            "similar": [
                {**p, "reasons": pair["reasons"]}
                for pair in service.duplicates()
                if uid in (p["uid"] for p in pair["contacts"])
                for p in pair["contacts"]
                if p["uid"] != uid
            ],
            "connect": False,
            "chosen": "",
            "surroundings": grouped_relationships(
                k["relationships"], {a["uid"]: a for a in others}, service.couples()
            ),
            "kind_groups": kind_groups(),
            "entry_kinds": ENTRY_KINDS,
            "places": service.place_suggestions(),
            "interests": service.interests(),
            "history": service.history(uid, 10),
            "map_service": store.map_service,
        }

    def contact(request, _):
        values = person_data(uid_from(request.path_params["uid"]))
        values["chosen"] = request.query_params.get("person", "")
        values["connect"] = "connect" in request.query_params or bool(values["chosen"])
        if request.headers.get("x-fragment") == "person":
            return page("person.html", notice=None, **values)
        return view("people.html", "people", w=selection(request), notice=notice(request), **values)

    def set_entry(request, f):
        uid = uid_from(request.path_params["uid"])
        kind, details, number = forms.entry(f)
        service.set_entry(uid, kind, details, ACTOR, number, f.get("version"))
        return redirect(f"/contacts/{slug(uid)}")

    def delete_entry(request, _):
        uid = uid_from(request.path_params["uid"])
        service.remove_entry(uid, request.path_params["number"], ACTOR)
        return redirect(f"/contacts/{slug(uid)}")

    def set_done(request, f):
        uid = uid_from(request.path_params["uid"])
        done = f.get("done") == "yes"
        service.set_done(uid, request.path_params["number"], done, ACTOR)
        back = own_path(f.get("back", ""), "")
        if back:  # there the line is gone, on the page of the person it stays
            flash(request, t("Ticked off."), can_undo=True)
        return redirect(back or f"/contacts/{slug(uid)}")

    def promises(request, _):
        return view("promises.html", "home", promises=service.promises(), notice=notice(request))

    def complete(request, f):
        uid = uid_from(request.path_params["uid"])
        name = service.contact(uid)["name"]
        if f.get("skip") == "yes":
            service.update(uid, {"skipped": True}, f["version"], ACTOR)
            flash(request, t("You won’t be asked about {name} again.", name=name))
        return redirect(own_path(f.get("back", ""), "/"))

    def network(request, _):
        data = service.network()
        people = data["people"] + data["alone"] + data["apart"]
        index = {p["uid"]: n for n, p in enumerate(people)}
        requested = uid_from(request.query_params.get("person", ""))
        selected = requested if requested in index else None
        short = short_names(people)
        nodes = [
            {
                "name": p["name"],
                "short": short[p["uid"]],
                "last_name": p["last_name"],
                "initials": initials(p),
                "color": color(p),
                "gender": p["gender"],
                "circles": p["circles"],
                "photo": p["photo"],
                "path": f"/contacts/{slug(p['uid'])}",
                "slug": slug(p["uid"]),
                "uid": p["uid"],
                "me": p["me"],
                "archived": p["archived"],
            }
            for p in people
        ]
        neighbors = {p["uid"]: [] for p in data["people"]}
        for k in sorted(data["edges"], key=lambda k: k["ended"]):
            for one, other, role in ((k["a"], k["b"], k["b_is"]), (k["b"], k["a"], k["a_is"])):
                text = f"{role}, {k['period']}" if k["period"] else role
                neighbors[one].append((text, people[index[other]]))
        groups = [(t(title), kinds) for title, kinds in GROUPS]
        # A couple that is over is drawn as an ex, so that is the switch for it.
        existing = {"ex" if k["ended"] and k["kind"] in COUPLES else k["kind"] for k in data["edges"]}
        switches = [(n, title) for n, (title, kinds) in enumerate(groups) if existing & set(kinds)]
        if len(switches) < 2:
            switches = []
        kinds_shown = len(switches)
        owner = {p["uid"] for p in data["people"] if p["me"]}
        if any(owner & {k["a"], k["b"]} for k in data["edges"]):
            switches.append(("me", t("Lines to me")))
        if any(k["ended"] for k in data["edges"]):
            switches.append(("ended", t("Ended")))
        # Where the switches that only add to the kinds begin, to set them apart.
        extras = switches[kinds_shown][0] if 0 < kinds_shown < len(switches) else None
        return view(
            "network.html",
            "network",
            network={
                "nodes": nodes,
                "edges": [{**k, "a": index[k["a"]], "b": index[k["b"]]} for k in data["edges"]],
                "selected": index.get(selected),
                "kinds": {
                    kind: {
                        "inverse": rel.inverse(kind),
                        "sentence": t(SENTENCES.get(kind, SENTENCE)),
                        "together": t(rel.MUTUAL.get(kind, "")),
                        "names": {g: rel.word(kind, g) for g in ("", "m", "f")},
                    }
                    for kind in rel.KINDS
                },
                "version": layout_version(),
                "groups": [{"title": title, "kinds": kinds} for title, kinds in groups],
                "texts": {name: t(text) for name, text in NETWORK_TEXTS.items()},
            },
            switches=switches,
            extras=extras,
            items=[(p, neighbors[p["uid"]]) for p in data["people"]],
            alone=data["alone"],
            show_alone="alone" in request.query_params,
            notice=None,
            **(person_data(selected) if selected else {"k": None}),
        )

    def form_page(
        k: dict | None,
        entered: dict,
        status: int = 200,
        error: str = "",
        changed=(),
        me: bool = False,
        similar=(),
        connect: str = "",
    ):
        selected = entered["circles"]
        circles = service.circle_suggestions()
        return view(
            "edit.html",
            "people",
            status,
            connect=connect,
            circles=circles + [k for k in selected if k not in circles],
            k=k,
            me=me,
            e=entered,
            error=error,
            changed=changed,
            similar=similar,
            months=list(enumerate(map(t, MONTHS), 1)),
            genders=[(value, t(name)) for value, name in GENDERS.items()],
            types={
                kind: service.label_suggestions(field)
                for kind, field in (("phone", "phones"), ("email", "emails"), ("address", "addresses"))
            },
            services=[t("Website"), "Signal", "Telegram", "Threema", "WhatsApp", "Matrix", "Instagram"],
            countries=service.country_suggestions(),
            people=[p for p in service.everyone() if not k or p["uid"] != k["uid"]],
            device_choices=[(value, t(name)) for value, name in presence.CHOICES.items()],
        )

    def new(request, f):
        if request.method == "GET":
            query = request.query_params
            return form_page(None, forms.EMPTY, me=query.get("me") == "yes", connect=query.get("connect", ""))
        entered, me, connect = forms.from_form(f), f.get("me") == "yes", f.get("connect", "")
        try:
            fields = forms.fields(entered)
            similar = service.similar(fields)
            uids = [k["uid"] for k in similar]
            if not set(uids) <= set(f.getlist("someone_else")):
                return form_page(None, entered, 409, me=me, similar=similar, connect=connect)
            uid = service.create(fields, ACTOR, someone_else=uids)
        except InvalidInput as error:
            return form_page(None, entered, 400, str(error), me=me, connect=connect)
        if me:
            service.set_me(uid)
        flash(request, t("Contact added."))
        if connect:  # made for a relationship: back to that form, with the new person chosen
            return redirect(f"/contacts/{slug(uid_from(connect))}?person={slug(uid)}#relationships")
        return redirect(f"/contacts/{slug(uid)}")

    def edit(request, f):
        uid = uid_from(request.path_params["uid"])
        k = service.contact(uid)
        if request.method == "GET":
            return form_page(k, forms.from_contact(k))
        entered = forms.from_form(f)
        try:
            service.update(uid, forms.changes(entered, k), f["version"], ACTOR)
        except InvalidInput as error:
            # The old version stays in the form, otherwise a change from elsewhere would go unnoticed.
            return form_page({**k, "version": f["version"]}, entered, 400, str(error))
        except Conflict:
            k = service.contact(uid)
            changed = [
                (t(FIELD_LABELS[x]), display_value(x, k["met_through_name"] if x == "met_through" else k[x]))
                for x in forms.changes(entered, k)
            ]
            return form_page(k, entered, 409, changed=changed)
        flash(request, t("Saved."))
        return redirect(f"/contacts/{slug(uid)}")

    # --- Duplicates ---

    def duplicates(request, _):
        return view("duplicates.html", "people", pairs=service.duplicates(), notice=notice(request))

    def lines(field: str, k: dict) -> list[tuple[str, str]]:
        """What one of two contacts says about a field: values with their labels."""
        value = k[field]
        if field == "met_through" and value:
            return [(service.contact(value)["name"], "")]
        if not isinstance(value, list):
            return [(display_value(field, value), "")] if value else []
        return [
            (e, "")
            if isinstance(e, str)
            else (", ".join(w for part, w in e.items() if w and part != "label"), e["label"])
            for e in value
        ]

    def comparison(
        keep: str, other: str, status: int = 200, chosen: dict | None = None, error: str = ""
    ) -> HTMLResponse:
        plan, created = service.compare(keep, other), store.created()
        for k in (plan.keep, plan.other):
            k["added"] = created.get(k["uid"], {"by": "", "since": ""})
        choices = []
        for field, (a, b) in plan.differences.items():
            values = [("keep", a), ("other", b), ("both", field != "photo" and plan.joined(field))]
            if field == "met_through":
                values = [(choice, uid and service.contact(uid)["name"]) for choice, uid in values]
            shown = [
                (choice, w if field in (*JOINABLE, "met_through") else display_value(field, w))
                for choice, w in values
                if w
            ]
            choices.append((field, t(FIELD_LABELS[field]), shown))
        together = [
            (t(FIELD_LABELS[field]), lines(field, plan.keep), lines(field, plan.other))
            for field in FIELD_LABELS
            if field not in (*plan.differences, "photo", "skipped", "no_relationship")
            and field in plan.keep
            and (plan.keep[field] or plan.other[field])
        ]
        for name, count in (
            (t("Relationships"), lambda k: len(service.contact(k["uid"])["relationships"])),
            (t("Moments and entries"), lambda k: sum(map(len, k["entries"].values()))),
        ):
            counts = [count(plan.keep), count(plan.other)]
            if any(counts):
                together.append((name, *([(str(n), "")] if n else [] for n in counts)))
        return view(
            "merge.html",
            "people",
            status,
            plan=plan,
            choices=choices,
            together=together,
            chosen={f: plan.suggestion(f) for f in plan.differences} | (chosen or {}),
            error=error,
        )

    def merge(request, f):
        keep, other = (uid_from(request.path_params[x]) for x in ("uid", "other"))
        if request.method == "GET":
            return comparison(*service.who_stays(keep, other))
        plan = service.compare(keep, other)
        chosen = {field: f[field] for field in plan.differences if field in f}
        names = {"a": plan.keep["name"], "b": plan.other["name"]}
        try:
            number = service.merge(
                keep,
                other,
                {field: plan.value(field, choice) for field, choice in chosen.items()},
                ACTOR,
                {keep: f["version_keep"], other: f["version_other"]},
            )
        except (InvalidInput, Conflict) as error:
            status = 409 if isinstance(error, Conflict) else 400
            return comparison(keep, other, status, chosen, str(error))
        flash(request, t("{a} and {b} are one contact now.", **names), undo=number)
        return redirect(f"/contacts/{slug(keep)}")

    def settle(request, f):
        """A version from a device that contradicts a change made here: the owner chooses field by field."""
        uid, number = uid_from(request.path_params["uid"]), request.path_params["number"]
        c = service.conflict(uid, number)
        if request.method == "GET":
            return view("conflict.html", "people", c=c, chosen={}, error="")
        chosen = {r["key"]: f.get(r["key"], "here") for r in c["rows"]}
        take = {key for key, choice in chosen.items() if choice == "device"}
        try:
            service.resolve_conflict(uid, number, take, f.get("version", ""), ACTOR)
        except (InvalidInput, Conflict) as error:
            status = 409 if isinstance(error, Conflict) else 400
            return view("conflict.html", "people", status, c=c, chosen=chosen, error=str(error))
        flash(request, t("Saved."), can_undo=bool(take))
        return redirect(f"/contacts/{slug(uid)}")

    def set_distinct(request, _):
        uid, other = (uid_from(request.path_params[x]) for x in ("uid", "other"))
        number = service.set_distinct(uid, other, ACTOR)
        flash(request, t("These two won’t be suggested again."), undo=number)
        return redirect("/duplicates" if service.duplicates() else f"/contacts/{slug(uid)}")

    def archive(request, f):
        uid = uid_from(request.path_params["uid"])
        name, archived = service.contact(uid)["name"], f.get("archived") == "yes"
        service.archive(uid, ACTOR, archived)
        text = t("{name} has been archived.", name=name) if archived else t("{name} is back.", name=name)
        flash(request, text, can_undo=True)
        return redirect(f"/contacts/{slug(uid)}")

    def delete(request, _):
        uid = uid_from(request.path_params["uid"])
        name = service.contact(uid)["name"]
        service.delete(uid, ACTOR)
        flash(request, t("{name} has been deleted.", name=name), can_undo=True)
        return redirect("/people")

    def set_photo(request, f):
        uid = uid_from(request.path_params["uid"])
        if f.get("remove") == "yes":
            service.set_photo(uid, None, ACTOR)
            flash(request, t("Photo removed."))
        else:
            image = f.get("photo")
            service.set_photo(uid, image if isinstance(image, bytes) else b"", ACTOR)
            flash(request, t("Photo saved."))
        return redirect(f"/contacts/{slug(uid)}")

    def add_relationship(request, f):
        uid = uid_from(request.path_params["uid"])
        period = (f.get("since") or None, f.get("until") or None)
        # The field is there for every kind, but only one of them takes it.
        label = (f.get("custom_label") or "") if f["kind"] == rel.OWN_WORDS else None
        person = f["person"]
        if person.startswith("new:"):
            service.relate_new(person.removeprefix("new:"), f["kind"], uid, ACTOR, *period, label or None)
        else:
            service.set_relationship(person, f["kind"], uid, ACTOR, *period, label or None)
        return redirect(f"/contacts/{slug(uid)}#relationships")

    def set_alone(request, f):
        uid = uid_from(request.path_params["uid"])
        service.update(uid, {"no_relationship": f.get("needed") == "no"}, f["version"], ACTOR)
        back = f.get("back", "")
        local = back.startswith("/") and not back.startswith("//")
        return redirect(back if local else f"/contacts/{slug(uid)}#relationships")

    def change_relationship(request, f):
        number, since, until = request.path_params["number"], f.get("since", ""), f.get("until", "")
        if "kind" in f:
            uid = uid_from(request.path_params["uid"])
            label = f.get("custom_label", "") if f["kind"] == rel.OWN_WORDS else None
            service.set_relationship(f["who"], f["kind"], uid, ACTOR, since, until, label, replaces=number)
        else:  # only the period
            service.set_period(number, since, until, ACTOR)
        return redirect(f"/contacts/{request.path_params['uid']}#relationships")

    def delete_relationship(request, _):
        service.remove_relationship(request.path_params["number"], ACTOR)
        return redirect(f"/contacts/{request.path_params['uid']}#relationships")

    def photo(request, _):
        image = service.photo(uid_from(request.path_params["uid"])) or b""
        media_type = image_type(image)
        return Response(image, media_type=media_type) if media_type else PlainTextResponse(t("No photo"), 404)

    # --- History, settings, export ---

    def history(request, _):
        before = request.query_params.get("before", "")
        entries = service.history(changes=True, before=int(before) if before.isdecimal() else None)
        return view(
            "history.html",
            "history",
            days=by_day(entries),
            older=entries[-1]["id"] if len(entries) == 100 else None,
            existing={k["uid"] for k in service.everyone()},
            deleted=service.deleted_contacts(),
            notice=notice(request),
        )

    def erase(request, _):
        uid = uid_from(request.path_params["uid"])
        name = next((d["name"] for d in service.deleted_contacts() if d["uid"] == uid), "")
        service.erase(uid)
        flash(request, t("{name} has been erased for good.", name=name))
        return redirect("/history")

    def restore(request, _):
        service.restore(request.path_params["number"], ACTOR)
        flash(request, t("Change undone."))
        return redirect("/history")

    def access() -> list[dict]:
        """All access, with the days it is still valid. Expired access stays until it is renewed or revoked."""
        current = datetime.now(UTC)
        result = []
        for key in store.list_keys():
            end = key["expires"] and datetime.fromisoformat(key["expires"])
            days = (
                (end.astimezone(TIMEZONE).date() - current.astimezone(TIMEZONE).date()).days if end else None
            )
            result.append({**key, "days_left": days, "expired": bool(end and end <= current)})
        return result

    def valid_days(f) -> int | None:
        value = f.get("valid_days", "")
        if value == "until":
            try:
                days = (date.fromisoformat(f.get("valid_until", "")) - datetime.now(TIMEZONE).date()).days
            except ValueError:
                days = 0
            if not 0 < days <= 3650:
                raise InvalidInput(t("Please choose a day in the next ten years."))
            return days
        if value and value not in map(str, PERIODS):
            raise InvalidInput(t("Please choose one of the offered periods."))
        return int(value) if value else None

    # New secrets wait here until the next page shows them, once. The cookie only knows the ticket.
    fresh_secrets: dict[str, tuple[float, dict]] = {}

    def show_secret(request, new: dict) -> RedirectResponse:
        for ticket, (until, _) in list(fresh_secrets.items()):
            if until < time.monotonic():
                fresh_secrets.pop(ticket, None)
        ticket = request.session["new_access"] = secrets.token_urlsafe()
        fresh_secrets[ticket] = (time.monotonic() + SECRET_SHOWN_WITHIN, new)
        return redirect(f"/settings#access-{new['id']}")

    def fresh_secret(request) -> dict | None:
        until, new = fresh_secrets.pop(request.session.pop("new_access", ""), (0, None))
        return new if until > time.monotonic() else None

    def settings_page(request, status: int = 200, ask: dict | None = None, preview: list | None = None):
        chosen = store.device_rules() if preview is None else preview
        return view(
            "settings.html",
            "settings",
            status,
            ask=ask,
            circles=[(name, count) for name, count in service.circles() if count],
            devices=access(),
            periods=PERIODS,
            tomorrow=datetime.now(TIMEZONE).date() + timedelta(days=1),
            contacts=service.everyone(),
            rules=[(rule, t(name)) for rule, name in presence.RULES.items()],
            chosen_rules=chosen,
            conditions=presence.CONDITIONS,
            rule_circles=sorted(
                {name for name, count in service.circles() if count} | set(presence.chosen_circles(chosen)),
                key=searchable,
            ),
            in_words=presence.in_words(chosen),
            preview=preview is not None,
            counts=service.on_device_count(chosen),
            new=fresh_secret(request),
            origin=origin,
            version=version,
            agent_client_id=agent_client_id,
            username=store.username,
            account_name=store.name,
            languages=names(),
            map_service=store.map_service,
            reminders=store.reminders,
            reminder_choices=REMINDER_CHOICES,
            notice=notice(request),
        )

    def settings(request, f):
        if request.method == "GET":
            return settings_page(request)
        name = " ".join(f.get("name", "").split())[:60]
        if not name or f.get("kind") not in ("dav", "api", "api-read"):
            raise InvalidInput(t("Please enter a name."))
        kind = "api-read" if f["kind"] == "api" and f.get("may") != "edit" else f["kind"]
        secret = store.create_key(name, kind, valid_days(f))
        return show_secret(request, {"id": store.list_keys()[-1]["id"], "secret": secret})

    def set_device_rules(request, f):
        chosen = f.getlist("rule")
        if f.get("preview") == "yes":
            return settings_page(request, preview=chosen)
        service.set_device_rules(chosen)
        flash(request, t("Saved."))
        return redirect("/settings#device-rules")

    def set_circle(request, f):
        old, new = f["circle"], f.get("name", "")
        if f.get("remove") == "yes":
            number, text = service.remove_circle(old, ACTOR), t("“{old}” has been removed.", old=old)
        else:
            try:
                number = service.rename_circle(old, new, ACTOR, merge=f.get("merge") == "yes")
            except CircleExists as error:
                return settings_page(request, 409, {"text": str(error), "circle": old, "name": new})
            text = t("“{old}” is now “{new}”.", old=old, new=" ".join(new.split()))
        flash(request, text, undo=number)
        return redirect("/settings")

    def set_me(request, f):
        service.set_me(f.get("uid"))
        flash(request, t("Saved."))
        return redirect("/settings#you")

    def renew(request, f):
        new = store.renew_key(request.path_params["number"], valid_days(f))
        if new is None:
            raise NotFound(t("That access doesn’t exist any more."))
        return show_secret(request, {"id": request.path_params["number"], "secret": new["secret"]})

    def revoke(request, _):
        store.revoke_key(request.path_params["number"])
        flash(request, t("Access revoked."))
        return redirect("/settings")

    def set_reminders(request, f):
        service.set_reminders(f.getlist("days"))
        flash(request, t("Saved."))
        return redirect("/settings#reminders")

    def set_theme(request, f):
        service.set_theme(f.get("theme", ""))
        request.session["theme"] = store.theme  # for the pages shown without an account
        flash(request, t("Saved."))
        return redirect("/settings#appearance")

    def set_map_service(request, f):
        service.set_map_service(f.get("map_service", ""))
        flash(request, t("Saved."))
        return redirect("/settings#maps")

    def about(request, _):
        return view(
            "about.html",
            "settings",
            version=version,
            source_url=SOURCE_URL,
            license_url=LICENSE_URL,
            packages=packages(),
        )

    def news(request, _):
        store.see_news()  # before the page is put together, so that the dot is gone on it already
        return view("whats_new.html", "settings", releases=whats_new.NOTES)

    def send_feedback(request, f):
        if not feedback.REPOSITORY:
            return message_page(t("This page doesn’t exist."), 404)
        agent = request.headers.get("user-agent", "")
        if request.method == "POST":
            entered = feedback.Report.entered(f)
        else:
            area = feedback.SECTIONS.get(request.query_params.get("from", ""), "")
            entered = feedback.Report.entered({"kind": "bug", "area": area, "device": "yes"})

        def show(step: str, status: int = 200, error: str = "", **values) -> HTMLResponse:
            values |= {
                "step": step,
                "error": error,
                "entered": entered,
                "areas": feedback.AREAS,
                "limits": {"title": feedback.TITLE_LENGTH, "text": feedback.TEXT_LENGTH},
                "device": feedback.Report.read(
                    {"kind": "bug", "title": "-", "one": "-", "device": "yes"}, agent
                ).device,
                "version": version,
                # The window lies over a page that has its main heading already.
                "heading": "h2" if request.headers.get("x-fragment") else "h1",
            }
            if request.headers.get("x-fragment"):
                return page("_feedback.html", status, **values)
            return view("feedback.html", "feedback", status, **values)

        if request.method != "POST" or f.get("step") == "write":
            return show("write")
        try:
            report = feedback.Report.read(entered, agent)
        except feedback.Refused as error:
            return show("write", 400, str(error))
        once = f.get("once") or secrets.token_hex(8)
        checked = {"report": report, "link": "", "fits": True, "once": once}
        if github is None:
            link, fits = feedback.filled_link(report, version, current())
            checked |= {"link": link, "fits": fits}
        if f.get("step") != "send":
            return show("check", **checked)
        if github is None:
            return show("check", 400, t("Sending from here isn’t set up."), **checked)
        with reports.sending:
            if issue := reports.arrived.get(f.get("once", "")):
                return show("done", issue=issue)
            if (taken := reports.take()) is None:
                error = t("You’ve sent several reports just now. Please try again in an hour.")
                return show("check", 429, error, **checked)
            try:
                issue = github.create_issue(*report.compose(version, current()), report.labels)
            except feedback.GitHubError as error:
                log.warning("A report couldn't be sent to GitHub: %s", error)
                if error.unsure:
                    text = t("GitHub didn’t answer. Your report may have arrived: please look there first.")
                else:
                    reports.give_back(taken)
                    text = t(
                        "GitHub can’t be reached right now. Your text is still here, please try again later."
                    )
                return show("check", 502, text, **checked)
            if once := f.get("once", ""):
                reports.arrived[once] = issue
        return show("done", issue=issue)

    def kept_picture(request, _):
        """The picture of the network another device has worked out, if it still fits."""
        shape, key = request.query_params.get("shape", ""), request.query_params.get("key", "")
        stored = store.picture(shape) if shape in PICTURE_SHAPES else ""
        kept = json.loads(stored) if stored else {}
        return JSONResponse(kept["layout"]) if kept and kept["key"] == key else Response(status_code=204)

    def keep_picture(request, f):
        shape, key, text = f.get("shape", ""), f.get("key", ""), f.get("layout", "")
        if len(text) > MAX_PICTURE_SIZE:
            return Response(status_code=413)
        layout = json.loads(text)
        if shape not in PICTURE_SHAPES or not 0 < len(key) <= 32 or not isinstance(layout, dict):
            return Response(status_code=400)
        if not isinstance(layout.get("positions"), list):
            return Response(status_code=400)
        store.set_picture(shape, json.dumps({"key": key, "layout": layout}, separators=(",", ":")))
        return Response(status_code=204)

    def set_language(request, f):
        service.set_language(f.get("language", ""))
        flash(request, t("The language is now English."))
        return redirect("/settings")

    contact_url = "/contacts/{uid}"
    routes = [
        Route("/", endpoint(home)),
        Route("/moments", endpoint(add_moment), methods=["POST"]),
        Route("/new", endpoint(new), methods=["GET", "POST"]),
        Route("/people", endpoint(people)),
        Route("/calendar", endpoint(calendar)),
        Route("/duplicates", endpoint(duplicates)),
        Route("/promises", endpoint(promises)),
        Route("/network", endpoint(network)),
        Route("/network/picture", endpoint(kept_picture)),
        Route("/network/picture", endpoint(keep_picture), methods=["POST"]),
        Route(contact_url, endpoint(contact)),
        Route(contact_url + "/entries", endpoint(set_entry), methods=["POST"]),
        Route(contact_url + "/entries/{number:int}/delete", endpoint(delete_entry), methods=["POST"]),
        Route(contact_url + "/entries/{number:int}/done", endpoint(set_done), methods=["POST"]),
        Route(contact_url + "/complete", endpoint(complete), methods=["POST"]),
        Route(contact_url + "/edit", endpoint(edit), methods=["GET", "POST"]),
        Route(contact_url + "/merge/{other}", endpoint(merge), methods=["GET", "POST"]),
        Route(contact_url + "/distinct/{other}", endpoint(set_distinct), methods=["POST"]),
        Route(contact_url + "/conflicts/{number:int}", endpoint(settle), methods=["GET", "POST"]),
        Route(contact_url + "/archive", endpoint(archive), methods=["POST"]),
        Route(contact_url + "/delete", endpoint(delete), methods=["POST"]),
        Route(contact_url + "/erase", endpoint(erase), methods=["POST"]),
        Route(contact_url + "/photo", endpoint(photo)),
        Route(contact_url + "/photo", endpoint(set_photo), methods=["POST"]),
        Route(contact_url + "/relationships", endpoint(add_relationship), methods=["POST"]),
        Route(contact_url + "/no-relationship", endpoint(set_alone), methods=["POST"]),
        Route(contact_url + "/relationships/{number:int}", endpoint(change_relationship), methods=["POST"]),
        Route(
            contact_url + "/relationships/{number:int}/delete",
            endpoint(delete_relationship),
            methods=["POST"],
        ),
        Route("/history", endpoint(history)),
        Route("/history/{number:int}/restore", endpoint(restore), methods=["POST"]),
        Route("/settings", endpoint(settings), methods=["GET", "POST"]),
        Route("/settings/circles", endpoint(set_circle), methods=["POST"]),
        Route("/settings/devices", endpoint(set_device_rules), methods=["POST"]),
        Route("/settings/you", endpoint(set_me), methods=["POST"]),
        Route("/settings/appearance", endpoint(set_theme), methods=["POST"]),
        Route("/settings/map", endpoint(set_map_service), methods=["POST"]),
        Route("/settings/reminders", endpoint(set_reminders), methods=["POST"]),
        Route("/settings/access/{number:int}/renew", endpoint(renew), methods=["POST"]),
        Route("/settings/access/{number:int}/revoke", endpoint(revoke), methods=["POST"]),
        Route("/language", endpoint(set_language), methods=["POST"]),
        Route("/feedback", endpoint(send_feedback), methods=["GET", "POST"]),
        Route("/about", endpoint(about)),
        Route("/whats-new", endpoint(news)),
    ]
    return Router(routes)


def site(
    accounts: Accounts,
    oidc: Oidc,
    verifier: TokenVerifier,
    origin: str,
    version: str,
    agent_client_id: str,
    github: feedback.GitHubApp | None = None,
) -> Router:
    """Signing in and out, and behind that the pages of whoever is signed in."""

    def signed_in(request) -> Account | None:
        account = accounts.get(request.session.get("account", ""))
        return (
            account if account and account.store.session_subject(request.session.get("session", "")) else None
        )

    def forget(request) -> None:
        """Ends the session. Only the language stays, for the pages without an account."""
        if account := signed_in(request):
            account.store.end_session(request.session["session"])
        language = request.session.get("language", DEFAULT)
        request.session.clear()
        request.session["language"] = language

    def sign_in(request):
        try:
            target, pending = oidc.begin()
        except (httpx.HTTPError, SignInFailed):
            return message_page(t("The sign-in service can’t be reached right now."), 502)
        forget(request)
        request.session["sign_in"] = pending
        return redirect(target)

    def login_callback(request):
        pending = request.session.pop("sign_in", None)
        if not pending or request.query_params.get("state") != pending["state"]:
            return message_page(t("This sign-in has expired. Please start again."), 400, sign_in=True)
        try:
            person = oidc.finish(request.query_params.get("code", ""), pending)
        except (httpx.HTTPError, SignInFailed):
            return message_page(t("Signing in didn’t work. Please try again."), 400, sign_in=True)
        username = str(person.get("preferred_username") or "")
        account = accounts.open(person["sub"], str(person.get("name") or username), username)
        request.session.clear()
        request.session["account"] = account.id
        request.session["session"] = account.store.start_session(person["sub"], SESSION_DURATION)
        return redirect("/")

    def sign_out(request):
        forget(request)
        return message_page(t("You’re signed out."), 200, sign_in=True)

    def export(request):
        scheme, _, token = request.headers.get("Authorization", "").partition(" ")
        account = signed_in(request)
        if account is None and scheme.lower() == "bearer" and (access := verifier.check(token)):
            account = accounts.get(access.subject)
        if account is None:
            return redirect("/login")
        select_language(account.store.language)
        name = f"peoplebase-{datetime.now(TIMEZONE):%Y-%m-%d}.zip"
        return Response(
            account.service.export(),
            media_type="application/zip",
            headers={"Content-Disposition": f'attachment; filename="{name}"'},
        )

    @cache
    def pages(account: Account) -> Router:
        return account_pages(account, origin, version, agent_client_id, github)

    async def own_pages(scope, receive, send):
        account = await run_in_threadpool(signed_in, Request(scope))  # the database can make it wait
        if account is None:
            return await redirect("/login")(scope, receive, send)
        scope["session"]["language"] = account.store.language
        scope["session"]["theme"] = account.store.theme
        select_language(account.store.language)
        select_theme(account.store.theme)
        await pages(account)(scope, receive, send)

    return Router(
        [
            Mount("/static", StaticFiles(directory=Path(__file__).parent / "static")),
            Route("/login", sign_in),
            Route("/login/callback", login_callback),
            Route("/logout", sign_out, methods=["POST"]),
            Route("/export", export),
        ],
        default=own_pages,
    )
