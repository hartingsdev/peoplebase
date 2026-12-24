"""A bug or an idea, sent from the app as a public issue in the project's repository on GitHub.

Only what somebody typed or ticked goes along, plus version, language and the kind of page. Never an address
of a page, a name, an account or anything from the address book. Nothing is stored."""

import re
import time
from collections import deque
from dataclasses import dataclass
from threading import Lock
from urllib.parse import urlencode

import httpx
import jwt

from .about import SOURCE_URL
from .i18n import q, t

API = "https://api.github.com"
TRANSPORT = None  # the tests answer in place of GitHub
TITLE_LENGTH, TEXT_LENGTH = 80, 2000
PER_HOUR = 5  # reports of one account
LINK_LENGTH = 7000  # GitHub refuses longer addresses
REPOSITORY = match[1] if (match := re.fullmatch(r"https://github\.com/([^/]+/[^/]+?)/?", SOURCE_URL)) else ""

# The questions of the forms for issues, in English like everything in the repository.
QUESTIONS = {
    "bug": ("What happens, and what did you expect instead?", "How can it be reproduced?"),
    "idea": ("In which situation do you need this?", "What should the app do then?"),
}
# The value in the form -> what the interface calls it, and what the issue says
AREAS = {
    "home": (q("Home|page"), "Home"),
    "people": (q("People"), "People"),
    "network": (q("Network"), "Network"),
    "history": (q("History or settings"), "History or settings"),
    "sync": (q("Sync with phone or computer"), "Sync with eM Client or DAVx5"),
    "calendar": (q("Calendar or birthday calendar"), "Birthday calendar or calendar page"),
    "sign-in": (q("Sign-in"), "Sign-in"),
    "ai": (q("Claude or another AI"), "Claude or another AI (MCP)"),
}
# The section of a page -> what is chosen for it
SECTIONS = {
    "home": "home",
    "people": "people",
    "network": "network",
    "calendar": "calendar",
    "history": "history",
    "settings": "history",
}


class Refused(ValueError):
    """What is wrong with the form, to be shown above it."""


class GitHubError(Exception):
    """`unsure`: the issue may have been created although no answer came."""

    def __init__(self, text: str, unsure: bool = False):
        super().__init__(text)
        self.unsure = unsure


def _device(user_agent: str) -> str:
    """Browser and system, both from a fixed list: nothing else of the header gets out."""

    def first(names):
        return next((name for mark, name in names if mark in user_agent), "")

    browser = first(
        [("Edg", "Edge"), ("Firefox", "Firefox"), ("FxiOS", "Firefox"), ("Chrome", "Chrome"),
         ("CriOS", "Chrome"), ("Safari", "Safari")]
    )  # fmt: skip
    system = first(
        [("Android", "Android"), ("iPhone", "iOS"), ("iPad", "iOS"), ("Windows", "Windows"),
         ("Mac OS", "macOS"), ("Linux", "Linux")]
    )  # fmt: skip
    return ", ".join(filter(None, (browser, system)))


def _quiet(text: str) -> str:
    """Nobody on GitHub is notified because of an @ in the title."""
    return re.sub(r"@(?=[\w-])", "@\u200b", text)


def _literal(text: str) -> str:
    """As a block of code, so that GitHub shows exactly the text of the preview: no hidden comments, no
    pictures loaded from elsewhere, and nobody and nothing is mentioned."""
    longest = max(map(len, re.findall("`+", text)), default=0)
    fence = "`" * max(3, longest + 1)
    return f"{fence}text\n{text}\n{fence}"


@dataclass(frozen=True)
class Report:
    kind: str
    title: str
    one: str
    two: str
    area: str
    device: str

    @classmethod
    def entered(cls, values) -> dict:
        """What was typed, as it was typed, to put it into the form again."""
        names = ("kind", "title", "one", "two", "area", "device")
        return {n: str(values.get(n, "")).replace("\r\n", "\n").strip() for n in names}

    @classmethod
    def read(cls, values, user_agent: str) -> "Report":
        given = cls.entered(values)
        kind, area = given["kind"], given["area"]
        if kind not in QUESTIONS or (area and area not in AREAS):
            raise Refused(t("This choice doesn’t exist."))
        if not given["title"] or not given["one"]:
            raise Refused(t("Please fill in the required fields."))
        if len(given["title"]) > TITLE_LENGTH or max(len(given["one"]), len(given["two"])) > TEXT_LENGTH:
            raise Refused(t("That is too long, please shorten it."))
        bug = kind == "bug"
        return cls(
            kind,
            _quiet(" ".join(given["title"].split())),
            given["one"],
            given["two"],
            area if bug else "",
            _device(user_agent) if bug and given["device"] else "",
        )

    @property
    def labels(self) -> list[str]:
        return ["bug" if self.kind == "bug" else "enhancement", "from-app"]

    def sections(self) -> list[tuple[str, str]]:
        first, second = QUESTIONS[self.kind]
        where = AREAS[self.area][1] if self.area else ""
        return [(h, text) for h, text in ((first, self.one), (second, self.two), ("Where?", where)) if text]

    def footer(self, version: str, language: str) -> str:
        return " · ".join(filter(None, (f"Peoplebase {version}", f"language: {language}", self.device)))

    def compose(self, version: str, language: str) -> tuple[str, str]:
        parts = [f"### {heading}\n\n{_literal(text)}" for heading, text in self.sections()]
        parts.append(f"---\n{self.footer(version, language)}")
        return self.title, "\n\n".join(parts)


def filled_link(report: Report, version: str, language: str) -> tuple[str, bool]:
    """The page of GitHub for a new issue, filled in. And whether the text fitted into the address."""
    title, body = report.compose(version, language)
    start = f"https://github.com/{REPOSITORY}/issues/new?"
    values = {"title": title}  # with labels GitHub answers 404 to whoever may not set them
    link = start + urlencode(values | {"body": body})
    return (link, True) if len(link) < LINK_LENGTH else (start + urlencode(values), False)


class Limit:
    """How often one account may send within an hour. Kept in memory only."""

    def __init__(self):
        self.sent, self.lock = deque(), Lock()
        self.sending = Lock()  # one report after the other, so that a double click finds the first one
        self.arrived: dict[str, str] = {}  # the mark of a preview -> the issue it became

    def take(self) -> float | None:
        """A place for one report, or nothing if there is none left. `give_back` if it didn't arrive."""
        now = time.monotonic()
        with self.lock:
            while self.sent and self.sent[0] <= now - 3600:
                self.sent.popleft()
            if len(self.sent) >= PER_HOUR:
                return None
            self.sent.append(now)
            return now

    def give_back(self, taken: float) -> None:
        with self.lock:
            if taken in self.sent:
                self.sent.remove(taken)


class GitHubApp:
    """Creates issues as a GitHub App that may do nothing else."""

    def __init__(self, app_id: str, key: str):
        self.app_id, self.key = app_id, key

    def create_issue(self, title: str, body: str, labels: list[str]) -> str:
        """The address of the new issue."""
        now = int(time.time())
        claims = {"iat": now - 60, "exp": now + 540, "iss": self.app_id}
        headers = {"Accept": "application/vnd.github+json", "User-Agent": "Peoplebase"}
        creating = False
        try:
            signed = jwt.encode(claims, self.key, algorithm="RS256")
            with httpx.Client(base_url=API, headers=headers, timeout=15, transport=TRANSPORT) as client:

                def ask(method, path, token, **content):
                    bearer = {"Authorization": f"Bearer {token}"}
                    response = client.request(method, path, headers=bearer, **content)
                    response.raise_for_status()
                    return response.json()

                installed = ask("GET", f"/repos/{REPOSITORY}/installation", signed)["id"]
                narrowed = {"permissions": {"issues": "write"}, "repositories": [REPOSITORY.split("/")[1]]}
                path = f"/app/installations/{installed}/access_tokens"
                token = ask("POST", path, signed, json=narrowed)["token"]
                issue = {"title": title, "body": body, "labels": labels}
                creating = True
                return ask("POST", f"/repos/{REPOSITORY}/issues", token, json=issue)["html_url"]
        except (httpx.HTTPError, jwt.PyJWTError, KeyError, TypeError, ValueError) as error:
            unsure = creating and isinstance(error, (httpx.ReadTimeout, httpx.ReadError))
            raise GitHubError(f"{type(error).__name__}: {error}", unsure) from error
