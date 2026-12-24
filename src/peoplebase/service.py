"""Everything the app can do. The web interface and MCP use the same actions."""

import hashlib
import io
import json
import logging
import re
import uuid
import zipfile
from collections import Counter
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta

from . import changes as what_changed
from . import conflicts, duplicates, merging, presence, schema, vcard
from . import entries as entry_types
from . import relationships as rel
from .appearance import THEMES
from .countries import COUNTRIES
from .dates import format_date, parse_date
from .dav import Conflict, Dav
from .i18n import CATALOGUES, capitalized, current, in_all_languages, q, t
from .photos import shrink
from .store import (
    AI,
    BROWSER,
    MAP_CHOICES,
    NO_EXTRAS,
    REMINDER_CHOICES,
    TIMEZONE,
    Change,
    Store,
    to_json,
)
from .text import searchable
from .vcard import FIELD_LABELS, InvalidInput

# A contact with one of these doesn't need completing any more.
COMPLETE_IF_ANY = ("how_met", "met_on", "met_place", "met_through", "deceased", "skipped")
# What the start page shows
FAR_AHEAD = 45  # days
QUIET_AFTER = 90  # days
ANNIVERSARIES = {1, *range(5, 101, 5)}
ESTIMATE_OFF = 10  # years an estimated year of birth may be wrong
COMMON_CIRCLES = (q("Family"), q("Friends"), q("Work"))
# Offered in the form as well, but not shown anywhere before somebody is in them.
MORE_CIRCLES = (q("School"), q("University"), q("Neighbours"), q("Club"))
# Offered as the type of an entry, before the ones that are in use.
USUAL_LABELS = {
    "phones": (q("Mobile"), q("Home"), q("Work"), q("Fax"), q("Other")),
    "emails": (q("Home"), q("Work"), q("Other")),
    "addresses": (q("Home"), q("Work"), q("Other")),
}
# All other names in the history were chosen by the user.
ACTORS = {BROWSER: q("Browser"), AI: q("AI (OAuth)")}

log = logging.getLogger(__name__)


KEPT_DELETED = timedelta(days=30)  # then a deleted contact is erased for good


def _erased_at(deleted: str) -> datetime:
    return datetime.fromisoformat(deleted) + KEPT_DELETED


class NotFound(LookupError):
    pass


class CircleExists(InvalidInput):
    """Renaming a circle would make one out of two."""


class ContactService:
    def __init__(self, dav: Dav, store: Store):
        self.dav, self.store = dav, store
        # (UID, ETag, language) -> parsed card. The common labels in it are already translated.
        self._parsed: dict[tuple[str, str, str], dict] = {}
        self._finish()

    # --- Reading ---

    def _everyone(self) -> dict[str, dict]:
        """All contacts with their extras, plus ETag and vCard for internal use."""
        extras, cards, language = self.store.extras(), self.dav.cards(), current()
        me, rules = self.store.me(), self.store.device_rules()
        parsed = {
            (uid, etag, language): self._parsed.get((uid, etag, language)) or vcard.as_dict_safe(text, uid)
            for uid, (_, etag, text) in cards.items()
        }
        self._parsed = parsed
        entries = {uid: {kind: [] for kind in entry_types.KINDS} for uid in cards}
        for e in self.store.entries():
            version = hashlib.sha256(to_json(e).encode()).hexdigest()[:16]
            for uid in entry_types.participants(e) & entries.keys():
                seen = entry_types.shared(e, uid, cards)
                entries[uid][e["kind"]].append({**seen, "version": version})
        result, today = {}, _today().isoformat()
        for uid, (_, etag, text) in cards.items():
            extra = extras.get(uid, NO_EXTRAS)
            version = hashlib.sha256((etag + to_json(extra)).encode()).hexdigest()[:16]
            result[uid] = {
                **parsed[uid, etag, language],
                **extra,
                "birthday": parsed[uid, etag, language]["birthday"] or extra["born"],
                "entries": {kind: entry_types.ordered(kind, e) for kind, e in entries[uid].items()},
                "me": uid == me,
                "off_devices": presence.off_devices(
                    lambda uid=uid, etag=etag: parsed[uid, etag, language], extra, rules
                ),
                # There is no contact with yourself.
                "last_contact": None
                if uid == me
                else entry_types.last_contact(entry_types.ordered("moment", entries[uid]["moment"]), today),
                "version": version,
                "_etag": etag,
                "_text": text,
            }
        return result

    def everyone(self) -> list[dict]:
        """All contacts, also archived ones, which come last. For choosing and looking up."""
        return sorted(
            map(self._public, self._everyone().values()),
            key=lambda k: (k["archived"], searchable(k["name"])),
        )

    def contacts(
        self, search: str = "", by: str = "name", interest: str = "", archived: bool = False
    ) -> list[dict]:
        """Contacts by name. Every word of the search has to appear somewhere.

        Archived ones are only found by searching, after all others, or with `archived` alone. By
        "last_contact" the longest without contact come first, those without any moment last. Whoever
        has died or is archived is not in this order, and neither are you."""
        matches = []
        for k in self._everyone().values():
            if k["archived"] != archived and not (search and k["archived"]):
                continue
            texts = (
                *vcard.NAME_PARTS,
                *vcard.SIMPLE,
                "name",
                "how_met",
                "met_place",
                "food",
                "note",
            )
            values = [k[f] for f in texts] + k["circles"]
            values += [e["value"] for f in ("phones", "emails", "contact_methods") for e in k[f]]
            values += [
                e[f]
                for kind, items in k["entries"].items()
                for e in items
                for f in ("title", "value", "place", "text")
                if f != "value" or not entry_types.KINDS[kind].choices
            ]
            values += [w for a in k["addresses"] for w in a.values()]
            haystack = searchable(" ".join(values))
            numbers = " ".join(
                re.sub(r"\D", "", variant)
                for number in k["phones"]
                for variant in (number["value"], number["value"].replace("(0)", ""))
            )
            words = searchable(search).split()
            shared = not interest or any(
                e["title"].casefold() == interest.casefold() for e in k["entries"]["interest"]
            )
            if shared and all(w in haystack or (w.isdigit() and w in numbers) for w in words):
                matches.append(self._public(k))
        matches.sort(key=lambda k: (k["archived"], searchable(k["name"])))
        if by == "name":
            return matches
        matches = [k for k in matches if not (k["deceased"] or k["me"] or k["archived"])]
        return sorted(
            matches, key=lambda k: (not k["last_contact"], (k["last_contact"] or {}).get("date", ""))
        )

    def contact(self, uid: str) -> dict:
        everyone = self._everyone()
        if uid not in everyone:
            raise NotFound(t("That contact doesn’t exist."))
        items = []
        for b in self.store.relationships():
            if b["a"] == uid:
                other, kind = b["b"], rel.inverse(b["kind"])
            elif b["b"] == uid:
                other, kind = b["a"], b["kind"]
            else:
                continue
            if other in everyone:
                k = everyone[other]
                items.append(
                    {
                        "id": b["id"],
                        "uid": other,
                        "name": k["name"],
                        "kind": kind,
                        "label": b.get("custom_label") or rel.label(kind, k["gender"]),
                        "custom_label": b.get("custom_label", ""),
                        "since": b["since"],
                        "until": b["until"],
                        "ended": _has_ended(b),
                    }
                )
        order = list(rel.KINDS)
        items.sort(key=lambda b: (b["ended"], order.index(b["kind"]), searchable(b["name"])))
        through = everyone.get(everyone[uid]["met_through"])
        entries = everyone[uid]["entries"]

        def named(e: dict) -> dict:
            others = sorted((everyone[p] for p in e["people"]), key=lambda k: searchable(k["name"]))
            return {**e, "people": [k["uid"] for k in others], "with": [k["name"] for k in others]}

        return {
            **self._public(everyone[uid]),
            "entries": {**entries, **{kind: list(map(named, entries[kind])) for kind in ("moment", "event")}},
            "relationships": items,
            "met_through_name": through["name"] if through else "",
            "conflicts": [_conflict_summary(c) for c in self.store.conflicts(uid)],
        }

    def circles(self, current_only: bool = False) -> list[tuple[str, int]]:
        """All circles with the number of their contacts, the common ones first.

        A common one is called whatever it is already called in use, in any language. Otherwise it
        would appear twice after switching the language."""
        everyone = self._everyone().values()
        counts = Counter(name for k in everyone for name in k["circles"])
        common = [
            name
            for circle in COMMON_CIRCLES
            for name in ([n for n in in_all_languages(circle) if counts[n]] or [t(circle)])
        ]
        custom = sorted(counts.keys() - set(common), key=searchable)
        if current_only:
            counts = Counter(name for k in everyone if not k["archived"] for name in k["circles"])
        return [(name, counts[name]) for name in (*common, *custom)]

    def circle_suggestions(self) -> list[str]:
        """All circles and a few more that many people need."""
        names = [name for name, _ in self.circles()]
        return names + [t(c) for c in MORE_CIRCLES if not set(in_all_languages(c)) & set(names)]

    def country_suggestions(self) -> list[str]:
        """All countries. The own one comes first, then those used most in the address book."""
        known = {name.casefold(): t(c) for c in COUNTRIES for name in in_all_languages(c)}
        everyone = self._everyone().values()

        def of(k: dict) -> list[str]:
            return [c for a in k["addresses"] if (c := known.get(a["country"].casefold()))]

        own = [c for k in everyone if k["me"] for c in of(k)]
        used = Counter(c for k in everyone for c in of(k))
        rest = sorted(map(t, COUNTRIES), key=searchable)
        return list(dict.fromkeys([*own, *(c for c, _ in used.most_common()), *rest]))

    def label_suggestions(self, field: str) -> list[str]:
        """The usual types of a phone number, email address or postal address, then others in use."""
        usual = [t(label) for label in USUAL_LABELS[field]]
        used = Counter(z["label"] for k in self._everyone().values() for z in k[field] if z["label"])
        known = {label.casefold() for label in usual}
        for label, _ in sorted(used.items(), key=lambda x: (-x[1], x[0].casefold())):
            if label.casefold() not in known:
                known.add(label.casefold())
                usual.append(label)
        return usual

    def _connected(self, everyone: dict) -> list[dict]:
        return [b for b in self.store.relationships() if b["a"] in everyone and b["b"] in everyone]

    def couples(self) -> set[frozenset[str]]:
        """Pairs of uids who are together now: spouses, engaged or partners."""
        return {
            frozenset((b["a"], b["b"]))
            for b in self.store.relationships()
            if b["kind"] in rel.TOGETHER and not _has_ended(b)
        }

    def contacts_to_complete(self) -> list[dict]:
        """Contacts where it isn't known yet how you met. The newest first."""
        everyone, created = self._everyone(), self.store.created()
        connected = {uid for b in self._connected(everyone) for uid in (b["a"], b["b"])}
        unknown = {"since": None, "by": "", "number": 0}
        incomplete = [
            {**self._public(k), **since, "by": _actor_name(since["by"])}
            for uid, k in everyone.items()
            if not (any(k[f] for f in COMPLETE_IF_ANY) or uid in connected or k["me"] or k["archived"])
            for since in [created.get(uid, unknown)]
        ]
        return sorted(incomplete, key=lambda k: -k["number"])

    def interests(self) -> list[str]:
        """All interests in use, the most frequent first, as suggestions while typing."""
        entries = (k["entries"]["interest"] for k in self._everyone().values())
        counts = Counter(e["title"] for items in entries for e in items)
        return sorted(counts, key=lambda name: (-counts[name], searchable(name)))

    def place_suggestions(self) -> list[str]:
        """Where moments have been so far, the most frequent places first, then the latest."""
        places = Counter(e["place"] for e in reversed(self.store.entries()) if e["place"])
        return [place for place, _ in places.most_common()]

    def promises(self, today: date | None = None) -> list[dict]:
        """Everything promised and not ticked off yet, to contacts that exist. Those due first come first,
        those without a date last."""
        return self._promises(self._everyone(), today or _today())

    @staticmethod
    def _promises(everyone: dict, today: date) -> list[dict]:
        found = [
            {
                **{f: e[f] for f in ("id", "title", "date", "text", "version")},
                "uid": uid,
                "name": k["name"],
                "overdue": entry_types.overdue(e, today.isoformat()),
            }
            for uid, k in everyone.items()
            if not k["archived"]
            for e in k["entries"]["promise"]
            if not e["done"]
        ]
        return sorted(found, key=lambda p: (entry_types.due_order(p), searchable(p["name"]), p["id"]))

    def network(self) -> dict:
        everyone = self._everyone()
        shown = self._in_network(everyone)
        edges = [
            {
                "a": b["a"],
                "b": b["b"],
                "kind": b["kind"],
                "a_is": b.get("custom_label") or rel.label(b["kind"], everyone[b["a"]]["gender"]),
                "b_is": b.get("custom_label")
                or rel.label(rel.inverse(b["kind"]), everyone[b["b"]]["gender"]),
                **({"custom_label": b["custom_label"]} if "custom_label" in b else {}),
                "period": rel.period(b["since"], b["until"]),
                "ended": _has_ended(b),
            }
            for b in self._connected(shown)
        ]
        connected = {uid for k in edges for uid in (k["a"], k["b"])} | {
            u for u in everyone if everyone[u]["me"]
        }
        ordered = sorted(shown.values(), key=lambda k: searchable(k["name"]))
        unconnected = [k for k in ordered if k["uid"] not in connected]
        return {
            "people": [self._public(k) for k in ordered if k["uid"] in connected],
            "alone": [self._public(k) for k in unconnected if not k["no_relationship"]],
            # Without a relationship on purpose.
            "apart": [self._public(k) for k in unconnected if k["no_relationship"]],
            "edges": edges,
        }

    def _in_network(self, everyone: dict) -> dict:
        """Archived people stay only where they connect others."""
        shown = dict(everyone)
        while True:
            neighbours = {uid: set() for uid in shown}
            for b in self._connected(shown):
                neighbours[b["a"]].add(b["b"])
                neighbours[b["b"]].add(b["a"])
            ends = [uid for uid, k in shown.items() if k["archived"] and len(neighbours[uid]) < 2]
            if not ends:
                return shown
            for uid in ends:
                del shown[uid]

    def photo(self, uid: str) -> bytes | None:
        card = self.dav.cards().get(uid)
        return card and vcard.photo(vcard.parse(card[2]))

    def upcoming_birthdays(self, days: int = 60, today: date | None = None) -> list[dict]:
        today = today or _today()
        result = []
        for k in self._everyone().values():
            if not vcard.has_day(k["birthday"]) or k["deceased"] or k["archived"]:
                continue
            month, day = int(k["birthday"][-5:-3]), int(k["birthday"][-2:])
            when = _next_date(today, month, day)
            in_days = (when - today).days
            if in_days <= days:
                without_year = k["birthday"].startswith("--")
                result.append(
                    {
                        "uid": k["uid"],
                        "name": k["name"],
                        "date": when.isoformat(),
                        "in_days": in_days,
                        "turns": None if without_year else when.year - int(k["birthday"][:4]),
                    }
                )
        return sorted(result, key=lambda g: (g["in_days"], searchable(g["name"])))

    def birthdays_in(self, year: int, month: int | None = None, with_deceased: bool = False) -> list[dict]:
        """The birthdays of one month or, without one, of a whole year, past or future, in order."""
        first, result = date(year, month or 1, 1), []
        for k in self._everyone().values():
            birthday = k["birthday"]
            if not vcard.has_day(birthday) or k["archived"] or (k["deceased"] and not with_deceased):
                continue
            when = _next_date(first, int(birthday[-5:-3]), int(birthday[-2:]))
            born = None if birthday.startswith("--") else int(birthday[:4])
            if when.year != year or month not in (None, when.month) or (born and year < born):
                continue
            # Nobody turns an age any more who has died, and the day of the birth is none yet.
            turns = None if born is None or k["deceased"] else year - born or None
            result.append({**self._public(k), "date": when.isoformat(), "turns": turns})
        return sorted(result, key=lambda g: (g["date"], searchable(g["name"])))

    def home(self, today: date | None = None) -> dict:
        """The time around today: what was, what is coming, who hasn't been around, this day in other years,
        and what is still promised."""
        today = today or _today()
        with_me = self._everyone()
        everyone = {uid: k for uid, k in with_me.items() if not (k["me"] or k["archived"])}

        def person(uid: str) -> dict:
            return {f: with_me[uid][f] for f in ("uid", "name", "first_name")}

        seen = {}
        for uid, k in everyone.items():
            for m in k["entries"]["moment"]:
                if m["date"] <= today.isoformat():
                    seen.setdefault(m["id"], {**m, "people": []})["people"].append(person(uid))
        moments = sorted(seen.values(), key=lambda m: (m["date"], m["id"]), reverse=True)
        for m in moments:
            del m["uid"]
            m["people"].sort(key=lambda p: searchable(p["name"]))
        look_back = [
            {**m, "years": today.year - int(m["date"][:4])}
            for m in moments
            if len(m["date"]) == 10
            and m["date"][5:] == today.isoformat()[5:]
            and m["date"] < today.isoformat()
        ]
        last = {}
        for m in moments:
            for p in m["people"]:
                last.setdefault(p["uid"], m)
        limit = (today - timedelta(days=QUIET_AFTER)).isoformat()
        quiet = [
            {"person": person(uid), "last": m}
            for uid, m in last.items()
            if not everyone[uid]["deceased"] and m["date"][:10] < limit[: len(m["date"])]
        ]
        return {
            "moments": moments,
            "lately": moments[:5],
            "look_back": look_back,
            "quiet": quiet[:3],
            "coming": self._coming(with_me, today, person),
            "promises": self._promises(with_me, today),
        }

    def _coming(self, everyone: dict, today: date, person) -> list[dict]:
        """Birthdays, round anniversaries of the day you met and of couples, and what is marked for every year."""
        found = []

        def add(kind: str, day: str, uid: str, **more) -> None:
            when = _next_date(today, int(day[-5:-3]), int(day[-2:]))
            years = None if day.startswith("--") else when.year - int(day[:4])
            if kind == "birthday" or years in ANNIVERSARIES:
                in_days = (when - today).days
                found.append(
                    {
                        "kind": kind,
                        "person": person(uid),
                        "date": when.isoformat(),
                        "in_days": in_days,
                        "years": years,
                        **more,
                    }
                )

        everyone = {uid: k for uid, k in everyone.items() if not k["archived"]}
        for uid, k in everyone.items():
            if k["deceased"] or k["me"]:
                continue
            if vcard.has_day(k["birthday"]):
                add("birthday", k["birthday"], uid)
            if len(k["met_on"]) == 10:
                add("met", k["met_on"], uid)
        for b in self._connected(everyone):
            # The owner of the address book comes second: "Anna and you".
            a, other = sorted((b["a"], b["b"]), key=lambda u: (everyone[u]["me"], everyone[u]["name"]))
            alive = not (everyone[a]["deceased"] or everyone[other]["deceased"])
            if b["kind"] in ("spouse", "partner") and len(b["since"]) == 10 and alive and not _has_ended(b):
                add(b["kind"], b["since"], a, **{"with": person(other)})
        yearly = self._every_year(everyone, today, person)
        # A wedding that was written down takes the place of the anniversary the app works out itself.
        written = {
            (c["date"], frozenset(p["uid"] for p in (c["person"], *c.get("people", ())))) for c in yearly
        }
        found = [
            c
            for c in found
            if "with" not in c
            or (c["date"], frozenset((c["person"]["uid"], c["with"]["uid"]))) not in written
        ]
        found += yearly
        found.sort(key=lambda c: (c["in_days"], searchable(c["person"]["name"])))
        # A couple can have two anniversaries, as partners and as spouses. The next one is enough.
        couples = {}
        for c in found:
            if "with" in c:
                couples.setdefault(frozenset((c["person"]["uid"], c["with"]["uid"])), c)
        found = [c for c in found if "with" not in c or c in couples.values()]
        near = [c for c in found if c["in_days"] <= FAR_AHEAD]
        return near or [c for c in found if c["kind"] == "birthday"][:1]

    def _every_year(self, contacts: dict, today: date, person) -> list[dict]:
        """Marked events, each once, and the days of death somebody chose to be reminded of."""
        events = {}
        for uid, k in contacts.items():
            for e in k["entries"]["event"]:
                if e["yearly"]:
                    events.setdefault(e["id"], (e, []))[1].append(uid)
        found = []
        for e, uids in events.values():
            uids.sort(key=lambda u: (contacts[u]["me"], searchable(contacts[u]["name"])))
            found.append(
                {
                    "kind": "event",
                    "entry": e["id"],
                    "title": e["title"],
                    "person": person(uids[0]),
                    "people": [person(u) for u in uids[1:]],
                    **_next_time(today, e["date"]),
                }
            )
        for uid, k in contacts.items():
            if k["death_yearly"] and len(k["death_date"]) == 10:
                when = _next_time(today, k["death_date"])
                found.append({"kind": "death", "person": person(uid), **when, "years": None})
        return [c for c in found if c["in_days"] <= FAR_AHEAD]

    @staticmethod
    def _public(k: dict) -> dict:
        """`born` is already in the birthday."""
        return {f: w for f, w in k.items() if not f.startswith("_") and f != "born"}

    # --- Versions from devices that contradict a change made elsewhere ---

    def open_conflicts(self) -> list[dict]:
        """For contacts that still exist, with their name."""
        everyone = self._everyone()
        return [
            {**_conflict_summary(c), "uid": c["uid"], "name": everyone[c["uid"]]["name"]}
            for c in self.store.conflicts()
            if c["uid"] in everyone
        ]

    def _stored_conflict(self, uid: str, number: int) -> dict:
        found = [c for c in self.store.conflicts(uid) if c["id"] == number]
        if not found:
            raise NotFound(t("This has already been settled."))
        return found[0]

    def conflict(self, uid: str, number: int) -> dict:
        """What differs between the contact now and the version a device sent."""
        c, k = self._stored_conflict(uid, number), self._existing(uid)
        rows = [
            {f: r[f] for f in ("key", "label", "here", "there")}
            for r in conflicts.differences(k["_text"], c["card"])
        ]
        return {**_conflict_summary(c), "uid": uid, "name": k["name"], "version": k["version"], "rows": rows}

    def resolve_conflict(
        self, uid: str, number: int, take: Iterable[str], version: str | None, actor: str
    ) -> None:
        """Takes the fields in `take` from the version of the device, keeps the rest and settles it."""
        with self.dav.lock:
            c, k = self._stored_conflict(uid, number), self._existing(uid)
            if version is not None and version != k["version"]:
                raise Conflict(t("This contact has changed in the meantime. Please reload and try again."))
            text = conflicts.chosen(k["_text"], c["card"], set(take))
            if text != k["_text"]:
                self.dav.save(uid, text, k["_etag"], actor)
            self.store.remove_conflict(number)

    def _existing(self, uid: str) -> dict:
        k = self._everyone().get(uid)
        if k is None:
            raise NotFound(t("That contact doesn’t exist."))
        return k

    # --- Changing ---

    def create(
        self, fields: dict, actor: str, today: date | None = None, someone_else: Iterable[str] = ()
    ) -> str:
        """Adds a contact. `someone_else` are the UIDs of similar ones that are not the same person."""
        uid = str(uuid.uuid4())
        text, extras = self._new_card(uid, fields, today)
        with self.dav.lock:
            self._check_met_through(uid, extras, {}, self.dav.cards())
            stored = {**NO_EXTRAS, **extras}
            self.dav.save(uid, text, None, actor, stored)
            try:
                self.store.set_extras(uid, stored, actor)
                self.dav.refresh()
            except Exception:
                self.dav.delete(uid, self.dav.cards()[uid][1], actor)
                raise
            for existing in someone_else:
                self.store.set_distinct(uid, existing)
            self.dav.sync_birthdays()
        return uid

    def _new_card(self, uid: str, fields: dict, today: date | None = None) -> tuple[str, dict]:
        fields, extras = self._split(fields)
        nothing = {**NO_EXTRAS, "birthday": ""}
        self._check_dates({**nothing, **fields, **extras}, nothing, today or _today())
        self._check_every_year(extras, {**nothing, **extras})
        self._place_birthday(fields, extras, "")
        return vcard.apply(None, {"first_name": "", **fields, "uid": uid}), extras

    def update(
        self, uid: str, fields: dict, version: str | None, actor: str, today: date | None = None
    ) -> dict:
        """Changes only the given fields. Does nothing if `version` no longer matches."""
        with self.dav.lock:
            everyone = self._everyone()
            k = everyone.get(uid)
            if k is None:
                raise NotFound(t("That contact doesn’t exist."))
            if version is not None and version != k["version"]:
                raise Conflict(t("This contact has changed in the meantime. Please reload and try again."))
            text, extras = self._changed(k, fields, today)
            self._check_every_year(fields, extras)
            if "birthday" in fields:
                self._check_ages(uid, str(fields["birthday"] or "").strip(), everyone)
            if text != k["_text"]:
                self.dav.save(uid, text, k["_etag"], actor, extras)
            self.store.set_extras(uid, extras, actor)
            self.dav.refresh()
            return self.contact(uid)

    def _changed(self, k: dict, fields: dict, today: date | None = None) -> tuple[str, dict]:
        """The card and the extras of `k` with other values. Everything is checked, nothing saved."""
        fields, extras = self._split(fields)
        self._check_met_through(k["uid"], extras, k, self.dav.cards())
        if extras.get("death_date") == "" and k["death_date"]:  # nothing left to remember
            extras["death_yearly"] = False
        self._check_dates({**k, **fields, **extras}, k, today or _today())
        self._place_birthday(fields, extras, k["birthday"])
        changed = any(k[f] != w for f, w in fields.items())
        text = vcard.apply(k["_text"], fields) if changed else k["_text"]
        return text, {**{f: k[f] for f in NO_EXTRAS}, **extras}

    def _check_ages(self, uid: str, birthday: str, everyone: dict) -> None:
        """Parents and children still have to fit. What was wrong before can be changed step by step."""
        new = {**everyone, uid: {**everyone[uid], "birthday": birthday}}
        for b in self._connected(everyone):
            if uid not in (b["a"], b["b"]) or rel.too_young(b, everyone):
                continue
            if problem := rel.too_young(b, new):
                raise InvalidInput(problem)

    def set_photo(self, uid: str, image: bytes | None, actor: str) -> None:
        small = shrink(image) if image is not None else None
        with self.dav.lock:
            card = self.dav.cards().get(uid)
            if card is None:
                raise NotFound(t("That contact doesn’t exist."))
            self.dav.save(uid, vcard.set_photo(card[2], small), card[1], actor)

    @staticmethod
    def _split(fields: dict) -> tuple[dict, dict]:
        extras = {f: w for f, w in fields.items() if f in NO_EXTRAS}
        rest = {f: w for f, w in fields.items() if f not in NO_EXTRAS}
        for target, f in ((extras, "how_met"), (extras, "food"), (rest, "note")):
            if f in target:
                target[f] = vcard.check(f, target[f], multiline=True)
        if "met_place" in extras:
            extras["met_place"] = vcard.check(q("Place"), extras["met_place"])
        if "birthday" in rest:
            rest["birthday"] = vcard.check_birthday(rest["birthday"])
        for f in {"met_on", "death_date"} & extras.keys():
            extras[f] = parse_date(extras[f])
        if extras.get("death_date"):
            extras["deceased"] = True
        elif "deceased" in extras and not extras["deceased"]:
            extras["death_date"], extras["death_yearly"] = "", False
        if extras.get("gender", "") not in ("", "m", "f", "x"):
            raise InvalidInput(t("Gender: only m, f, x or nothing is allowed."))
        if extras.get("on_devices", "") not in presence.CHOICES:
            raise InvalidInput(t("On your devices: only always, never or nothing is allowed."))
        for f in {
            *("deceased", "skipped", "death_yearly", "no_relationship", "no_birthday_event", "archived")
        } & extras.keys():
            extras[f] = bool(extras[f])
        return rest, extras

    @staticmethod
    def _check_dates(new: dict, old: dict, today: date) -> None:
        """Refuses what can't be, but only in what is being changed. Devices may have sent anything."""
        changed = [f for f in ("birthday", "death_date", "met_on") if new[f] != old[f]]
        for f in changed:
            if (day := new[f].removeprefix("~")) > today.isoformat()[: len(day)]:
                raise InvalidInput(
                    t("{field}: {date} is in the future.", field=t(FIELD_LABELS[f]), date=format_date(new[f]))
                )
        for f in ("death_date", "met_on"):
            if {f, "birthday"} & {*changed} and _is_before(new[f], new["birthday"]):
                raise InvalidInput(
                    t(
                        "{field}: {date} is before the birth ({birth}).",
                        field=t(FIELD_LABELS[f]),
                        date=format_date(new[f]),
                        birth=format_date(new["birthday"]),
                    )
                )

    @staticmethod
    def _check_every_year(given: dict, extras: dict) -> None:
        """Only where somebody enters it: merging and restoring may leave the mark without its date."""
        marked = {"death_yearly", "death_date"} & given.keys() and extras.get("death_yearly")
        if marked and len(extras.get("death_date", "")) != 10:
            raise InvalidInput(
                t("To remember it every year, enter the date of death with day, month and year.")
            )

    @staticmethod
    def _place_birthday(fields: dict, extras: dict, old: str) -> None:
        """With day and month it belongs on the card. Devices can't cope with less, that stays in the app.

        If a device adds a whole birthday later, that one counts and `born` waits behind it."""
        if fields.get("birthday", old) == old:
            fields.pop("birthday", None)
            return
        new = fields.pop("birthday")
        on_card = vcard.has_day(new)
        extras["born"] = "" if on_card else new
        if on_card or vcard.has_day(old):
            fields["birthday"] = new if on_card else ""

    @staticmethod
    def _check_met_through(uid: str, extras: dict, previous: dict, existing) -> None:
        new = extras.get("met_through")
        if new and new != previous.get("met_through") and (new == uid or new not in existing):
            raise InvalidInput(t("Introduced by: choose someone else from your contacts."))

    def set_entry(
        self,
        uid: str,
        kind: str,
        details: dict,
        actor: str,
        number: int | None = None,
        version: str | None = None,
    ) -> None:
        """Adds an entry or replaces the one with this ID. A moment is the same for everyone in it."""
        new = {"uid": uid, "kind": kind, **entry_types.checked(kind, details)}
        with self.dav.lock:
            everyone = self._everyone()
            k = everyone.get(uid)
            if k is None:
                raise NotFound(t("That contact doesn’t exist."))
            if not set(new["people"]) <= everyone.keys():
                raise InvalidInput(t("Choose the other people from your contacts."))
            new["people"] = sorted({*new["people"]} - {uid})
            if number is not None:
                old = next((e for e in k["entries"][kind] if e["id"] == number), None)
                if old is None:
                    raise NotFound(t("That entry doesn’t exist."))
                if version is not None and version != old["version"]:
                    raise Conflict(t("This entry has changed in the meantime. Please reload and try again."))
                new["id"] = number
                stored = next(e for e in self.store.entries() if e["id"] == number)
                # Deleted people are hidden. They stay in it, so that restoring brings back everything.
                everybody = entry_types.participants(new) | (
                    entry_types.participants(stored) - everyone.keys()
                )
                owner = stored["uid"] if stored["uid"] in everybody else uid
                new = entry_types.shared({**new, "people": everybody}, owner, everybody)
            if kind == "interest":
                self._spell_interest(new, k)
            self.store.set_entry(new, actor)
            self.dav.sync_birthdays()

    def _spell_interest(self, new: dict, k: dict) -> None:
        """ "climbing" and "Climbing" are one interest, written the way somebody else already has it."""
        others = [e for e in self.store.entries() if e["id"] != new.get("id") and e["kind"] == "interest"]
        new["title"] = next((e["title"] for e in others if entry_types.same(e, new)), new["title"])
        if any(e["id"] != new.get("id") and entry_types.same(e, new) for e in k["entries"]["interest"]):
            raise InvalidInput(
                t("{name} already has the interest “{interest}”.", name=k["name"], interest=new["title"])
            )

    def add_moment(self, people: list[str], details: dict, actor: str) -> None:
        """A moment that isn't added from one person's page."""
        if not people:
            raise InvalidInput(t("Choose who was there."))
        self.set_entry(people[0], "moment", {**details, "people": people[1:]}, actor)

    def remove_entry(self, uid: str, number: int, actor: str) -> None:
        if not any(e["id"] == number and uid in entry_types.participants(e) for e in self.store.entries()):
            raise NotFound(t("That entry doesn’t exist."))
        with self.dav.lock:
            self.store.remove_entry(number, actor)
            self.dav.sync_birthdays()

    def set_done(self, uid: str, number: int, done: bool, actor: str) -> None:
        """Ticks a promise off, or takes the tick away."""
        with self.dav.lock:
            e = next((e for e in self._existing(uid)["entries"]["promise"] if e["id"] == number), None)
            if e is None:
                raise NotFound(t("That entry doesn’t exist."))
            details = {f: e[f] for f in entry_types.KINDS["promise"].fields}
            self.set_entry(uid, "promise", {**details, "done": done}, actor, number)

    def archive(self, uid: str, actor: str, archived: bool = True) -> None:
        """Out of the lists and off the devices, with everything kept. `archived=False` brings it back."""
        if archived and uid == self.store.me():
            raise InvalidInput(t("You can’t archive yourself."))
        self.update(uid, {"archived": archived}, None, actor)

    # --- What goes to the devices ---

    def set_device_rules(self, rules: Iterable[str]) -> None:
        with self.dav.lock:
            rules = self._checked_rules(rules)
            self.store.set_device_rules(rules)
            self.dav.refresh()

    def on_device_count(self, rules: Iterable[str] | None = None) -> tuple[int, int]:
        """How many contacts go to the devices with these rules, or the current ones, and how many there are."""
        rules = self.store.device_rules() if rules is None else self._checked_rules(rules)
        everyone = self._everyone().values()
        there = sum(not presence.off_devices(lambda k=k: k, k, rules) for k in everyone)
        return there, len(everyone)

    def _checked_rules(self, rules: Iterable[str]) -> tuple[str, ...]:
        chosen = set(rules)
        circles = sorted(presence.chosen_circles(chosen), key=searchable)
        others = {rule for rule in chosen if not rule.startswith(presence.CIRCLE)}
        if not others <= presence.RULES.keys():
            names = ", ".join(presence.RULES)
            raise InvalidInput(t("Unknown rule. Choose from: {rules}.", rules=names))
        if circles:
            # One that is chosen already stays choosable when nobody is left in it.
            known = {name for name, count in self.circles() if count}
            known |= set(presence.chosen_circles(self.store.device_rules()))
            unknown = [name for name in circles if name not in known]
            if unknown:
                raise InvalidInput(t("There is no circle “{name}”.", name=unknown[0]))
        plain = [rule for rule in presence.RULES if rule in others]
        return (*plain, *(presence.CIRCLE + name for name in circles))

    def delete(self, uid: str, actor: str) -> None:
        """Extras and relationships stay, hidden, so that restoring brings back everything."""
        with self.dav.lock:
            card = self.dav.cards().get(uid)
            if card is None:
                raise NotFound(t("That contact doesn’t exist."))
            self.dav.delete(uid, card[1], actor)

    def deleted_contacts(self) -> list[dict]:
        """Who can still be restored, or erased for good. The last one deleted comes first."""
        existing = self.dav.cards()
        return [
            {
                "uid": d["uid"],
                "name": vcard.as_dict_safe(d["before"], d["uid"])["name"],
                "time": d["time"],
                "erased_on": (_erased_at(d["time"])).astimezone(TIMEZONE).date().isoformat(),
            }
            for d in self.store.deleted()
            if d["uid"] not in existing
        ]

    def erase_expired(self, now: datetime | None = None) -> int:
        """Erases for good who was deleted more than `KEPT_DELETED` ago. Returns how many."""
        now = now or datetime.now(UTC)
        expired = [d["uid"] for d in self.deleted_contacts() if _erased_at(d["time"]) <= now]
        for uid in expired:
            self.erase(uid)
        return len(expired)

    def erase(self, uid: str) -> None:
        """Removes a deleted contact for good, from the history too. Not offered to an AI."""
        with self.dav.lock:
            if uid in self.dav.cards():
                raise InvalidInput(t("Only a deleted contact can be erased for good."))
            if uid not in {d["uid"] for d in self.store.deleted()}:
                raise NotFound(t("That contact doesn’t exist."))
            self._finish()
            self.dav.forget_deleted()
            # Made by an update, it still contains everyone.
            for copy in schema.copies(self.store.file):
                copy.unlink()
            self.store.erase(uid)

    def set_relationship(
        self,
        person: str,
        kind: str,
        of: str,
        actor: str,
        since: str | None = None,
        until: str | None = None,
        custom_label: str | None = None,
        replaces: int | None = None,
    ) -> None:
        """`person` is the `kind` of `of`, for example: Ben is the child of Anna.

        Without `since`, `until` or `custom_label`, an existing relationship keeps what it has.
        `replaces` is the number of a relationship of these two whose kind this changes."""
        self._check_kind(kind)
        if person == of:
            raise InvalidInput(t("A relationship needs two different people."))
        with self.dav.lock:
            everyone = self._everyone()
            if not {person, of} <= everyone.keys():
                raise NotFound(t("At least one of the two people doesn’t exist."))
            key = rel.normalized(person, kind, of)
            others = self._connected(everyone)
            same = next((b for b in others if (b["a"], b["kind"], b["b"]) == key), None)
            old = same
            if replaces is not None:
                old = self._relationship(replaces)
                if {old["a"], old["b"]} != {person, of}:
                    raise NotFound(t("That relationship doesn’t exist."))
                if same and same["id"] != replaces:
                    names = {uid: k["name"] for uid, k in everyone.items()}
                    text = rel.full_sentence(same, names)
                    raise InvalidInput(t("“{text}” is already there.", text=text))
            changed_kind = old is not None and (old["a"], old["kind"], old["b"]) != key
            before = {f: old[f] if old else "" for f in ("since", "until")}
            period = {
                f: before[f] if given is None else parse_date(given)
                for f, given in (("since", since), ("until", until))
            }
            self._check_order(period["since"], period["until"])
            label = custom_label
            if label is None:
                label = old.get("custom_label", "") if old and kind == rel.OWN_WORDS else ""
            details = {**period, "custom_label": self._check_label(kind, label)}
            new = {**dict(zip(("a", "kind", "b"), key, strict=True)), **details}
            others = [b for b in others if not (old and b["id"] == old["id"])]
            problem = rel.contradiction(new, others, everyone)
            # What already was contradictory can still be changed, step by step. A new kind has to fit.
            if problem and not (old and not changed_kind and rel.contradiction(old, others, everyone)):
                raise InvalidInput(problem)
            if changed_kind:
                self.store.replace_relationship(old, new, actor)
            else:
                self.store.set_relationship(*key, actor, **details)

    def relate_new(
        self,
        name: str,
        kind: str,
        of: str,
        actor: str,
        since: str | None = None,
        until: str | None = None,
        custom_label: str | None = None,
    ) -> str:
        """Adds somebody with this name and says they are the `kind` of `of`. Returns their UID.

        Everything that could be refused is checked first, so that nobody is left over. Who is new has no
        birthday and no relationships, so nothing can contradict them."""
        first, _, last = " ".join(name.split()).rpartition(" ")
        if not last:
            raise InvalidInput(t("Enter the name of the new contact."))
        with self.dav.lock:
            self._check_kind(kind)
            if of not in self.dav.cards():
                raise NotFound(t("That contact doesn’t exist."))
            self._check_order(parse_date(since or ""), parse_date(until or ""))
            self._check_label(kind, custom_label)
            uid = self.create({"first_name": first or last, "last_name": last if first else ""}, actor)
            self.set_relationship(uid, kind, of, actor, since, until, custom_label)
        return uid

    @staticmethod
    def _check_kind(kind: str) -> None:
        if kind not in rel.KINDS:
            raise InvalidInput(t("Unknown relationship. Choose one of: {types}.", types=", ".join(rel.KINDS)))

    @staticmethod
    def _check_order(since: str, until: str) -> None:
        if rel.is_before(until, since):
            raise InvalidInput(t("A relationship can’t end before it starts."))

    @staticmethod
    def _check_label(kind: str, custom_label: str | None) -> str:
        label = vcard.check(q("Description"), custom_label)
        if kind != rel.OWN_WORDS:
            if label:
                raise InvalidInput(t("A description only goes with “{kind}”.", kind=rel.word(rel.OWN_WORDS)))
        elif not label:
            raise InvalidInput(t("Say in a few words what they are, for example doctor or piano teacher."))
        elif len(label) > rel.LONGEST_LABEL:
            raise InvalidInput(t("The description can be at most {n} characters long.", n=rel.LONGEST_LABEL))
        return label

    def set_period(self, number: int, since: str, until: str, actor: str) -> None:
        b = self._relationship(number)
        self.set_relationship(b["a"], b["kind"], b["b"], actor, since, until)

    def remove_relationship(self, number: int, actor: str) -> None:
        b = self._relationship(number)
        self.store.remove_relationship(b["a"], b["kind"], b["b"], actor)

    def _relationship(self, number: int) -> dict:
        for b in self.store.relationships():
            if b["id"] == number:
                return b
        raise NotFound(t("That relationship doesn’t exist."))

    # --- Several changes at once ---

    def _act(self, kind: str, details: dict, changes: list[Change], actor: str) -> int:
        """Makes all changes or, after an interruption, completes them at the next start.

        Returns the number in the history with which `restore` takes everything back."""
        with self.dav.lock:
            self._finish()
            number = self.store.begin(kind, details, changes, actor)
            self._finish()
            self.dav.sync_birthdays()
        return number

    def _finish(self) -> None:
        """Brings the cards of open actions to where the history says they are."""
        for action in self.store.actions().values():
            if action["done"]:
                continue
            with self.dav.lock:
                _, changes = self.store.action(action["id"])
                cards, untouched = self.dav.cards(), True
                drop = self._add_circle_rule(action["details"])
                for c in changes:
                    if c.kind != "contact":
                        continue
                    _, etag, text = cards.get(c.uid, (None, None, None))
                    if vcard.same_card(text, c.after):
                        continue
                    if not vcard.same_card(text, c.before, gone_photo_matches=True):
                        log.warning("The contact %s was changed before an action was completed", c.uid)
                        untouched = False
                    elif c.after:
                        self.dav.save(c.uid, c.after, etag, None)
                    elif untouched:  # otherwise what it had might be nowhere
                        self.dav.delete(c.uid, etag, None)
                if drop:
                    self.store.set_device_rules(tuple(r for r in self.store.device_rules() if r != drop))
                self.store.finish(action["id"])
                self.dav.refresh()

    def _add_circle_rule(self, details: dict) -> str | None:
        """For renaming a circle that is chosen for the devices. Both names count while the cards change,
        so that none leaves a device only to come back. Returns the rule to drop afterwards."""
        if "rule" not in details:
            return None
        old, new = presence.CIRCLE + details["old"], presence.CIRCLE + details["new"]
        if details.get("undone"):
            source, target, drop = new, old, new if details["rule"]["added"] else None
        else:
            source, target, drop = old, new, old
        rules = self.store.device_rules()
        if source not in rules:  # no longer chosen, or done already
            return None
        self.store.set_device_rules(tuple(dict.fromkeys((*rules, target))))
        return drop

    def _undo(self, number: int, actor: str) -> int:
        self._finish()
        action, changes = self.store.action(number)
        cards = self.dav.cards()
        changed = self.store.changed_since(changes) + [
            c
            for c in changes
            if c.kind == "contact" and not vcard.same_card(cards.get(c.uid, (None, None, None))[2], c.after)
        ]
        if changed:
            names = self._names(changes)
            texts = dict.fromkeys(merging.described(c, names) for c in changed)
            raise InvalidInput(
                t(
                    "This can’t be undone any more, something has changed since then: {changes}.",
                    changes="; ".join(texts),
                )
            )
        details = {**action["details"], "undone": not action["details"].get("undone", False)}
        return self._act(action["kind"], details, merging.opposite(changes), actor)

    def _names(self, changes: list[Change] = ()) -> dict[str, str]:
        """The names of all contacts, and of deleted ones as far as the changes know them."""
        names = {d["uid"]: d["name"] for d in self.deleted_contacts()}
        for c in changes:
            if c.kind == "contact":
                names[c.uid] = vcard.display_name(vcard.parse(c.before or c.after))
        return names | {u: vcard.display_name(vcard.parse(k)) for u, (_, _, k) in self.dav.cards().items()}

    # --- Duplicates ---

    def duplicates(self) -> list[dict]:
        """Pairs that are probably the same person, with the reasons in words."""
        everyone = self._everyone()
        known = {frozenset((b["a"], b["b"])) for b in self.store.relationships()}
        known |= {frozenset(pair) for pair in self.store.distinct()}
        return [
            {
                "contacts": [self._public(everyone[uid]) for uid in self.who_stays(a["uid"], b["uid"])],
                "reasons": [t(reason) for reason in reasons],
            }
            for a, b, reasons in duplicates.pairs(
                sorted(everyone.values(), key=lambda k: searchable(k["name"]))
            )
            if frozenset((a["uid"], b["uid"])) not in known
        ]

    def similar(self, fields: dict) -> list[dict]:
        """Who is probably meant already, before a contact with these fields is added."""
        card, extras = self._new_card("new", fields)
        new = vcard.as_dict(vcard.parse(card))
        new["birthday"] = new["birthday"] or extras.get("born", "")
        return [
            {**self._public(k), "reasons": [t(reason) for reason in reasons]}
            for k in self._everyone().values()
            if (reasons := duplicates.reasons(new, k))
        ]

    def set_distinct(self, a: str, b: str, actor: str) -> int | None:
        """Remembers that these two aren't the same person. Returns None if that was known."""
        pair = tuple(sorted((a, b)))
        if a == b or not {a, b} <= self.dav.cards().keys():
            raise NotFound(t("At least one of the two people doesn’t exist."))
        if pair in self.store.distinct():
            return None
        changes = [Change("distinct", pair[0], None, to_json(pair))]
        return self._act("distinct", {"keep": a, "other": b}, changes, actor)

    def who_stays(self, a: str, b: str) -> tuple[str, str]:
        """Which UID should stay, then the other one.

        The owner, otherwise the one with more connections: then less has to move and change. If that
        is the same, the older one, because devices and links have known it for longer."""
        me, created = self.store.me(), self.store.created()
        links = Counter(uid for r in self.store.relationships() for uid in (r["a"], r["b"]))
        links += Counter(uid for e in self.store.entries() for uid in entry_types.participants(e))
        links += Counter(extra["met_through"] for extra in self.store.extras().values())
        # Without an entry in the history it is from before that.
        first, second = sorted(
            (a, b), key=lambda u: (u != me, -links[u], created[u]["number"] if u in created else 0)
        )
        return first, second

    def compare(self, keep: str, other: str, values: dict | None = None) -> merging.Plan:
        """What becomes of these two as one contact. Without `values` with the suggested ones."""
        return self._merged(keep, other, values)[0]

    def merge(
        self, keep: str, other: str, values: dict, actor: str, versions: dict[str, str] | None = None
    ) -> int:
        """Makes one contact out of two. `values` decides about the single values that differ, for the
        photo it is the UID of the contact whose photo stays."""
        with self.dav.lock:
            everyone = self._everyone()
            for uid, version in (versions or {}).items():
                if uid in everyone and everyone[uid]["version"] != version:
                    raise Conflict(
                        t("One of the two has changed in the meantime. Please look at them again.")
                    )
            plan, text, extras = self._merged(keep, other, values)
            if plan.problem:
                raise InvalidInput(plan.problem)
            ours, theirs, stored = everyone[keep], everyone[other], self.store.extras()
            before, after = to_json(stored.get(keep, NO_EXTRAS)), to_json(extras)
            changes = [Change("contact", keep, *map(vcard.as_stored, (ours["_text"], text)))]
            changes += [Change("extras", keep, before, after)] + plan.moving
            changes = [c for c in changes if c.before != c.after]
            # Last, so that the other one only disappears when everything it had is in its new place.
            changes.append(Change("contact", other, vcard.as_stored(theirs["_text"]), None))
            return self._act("merge", {"keep": keep, "other": other}, changes, actor)

    def _merged(self, keep: str, other: str, values: dict | None) -> tuple[merging.Plan, str, dict]:
        """The plan, and the card and the extras of the one that stays."""
        everyone = self._everyone()
        if not {keep, other} <= everyone.keys():
            raise NotFound(t("At least one of the two people doesn’t exist."))
        if keep == other:
            raise InvalidInput(t("Merging needs two different contacts."))
        ours, theirs = everyone[keep], everyone[other]
        photos = tuple(vcard.photo(vcard.parse(k["_text"])) for k in (ours, theirs))
        plan = merging.compare(self._public(ours), self._public(theirs), everyone, photos)
        suggested = values is None
        values = plan.suggested() if suggested else values
        fields = merging.new_fields(plan, values)
        taken = {f for f in vcard.SIMPLE if f in fields and fields[f] == theirs[f]}
        if values.get("photo", keep if ours["photo"] else other) == other:
            taken.add("photo")
        card, plan.notes = vcard.merge(ours["_text"], theirs["_text"], taken)
        try:
            text, extras = self._changed({**ours, **plan.keep, "_text": card}, fields)
        except InvalidInput as error:
            if not suggested:
                raise
            plan.problem = str(error)  # another choice may be possible
            return plan, "", {}
        name = vcard.display_name(vcard.parse(text))
        for lost in dict.fromkeys(vcard.own_name(k["_text"]) for k in (ours, theirs)):
            if lost and lost != name:
                plan.notes.append(t("The name “{name}” is dropped", name=lost))
        birthday = str(fields.get("birthday", ours["birthday"])).strip()
        merging.move(plan, birthday, everyone, self.store)
        return plan, text, extras

    # --- Circles ---

    def rename_circle(self, name: str, new_name: str, actor: str, merge: bool = False) -> int | None:
        """Everywhere at once. With `merge` the new name may be one that exists already."""
        new = vcard.check("circles", new_name)
        if not new:
            raise InvalidInput(t("Please enter a name."))
        others = [c for c, n in self.circles() if n and c != name]
        if same := next((c for c in others if c.casefold() == new.casefold()), None):
            new = same
            if not merge:
                message = t(
                    "“{new}” already exists. If “{old}” gets the same name, the two become one circle.",
                    new=new,
                    old=name,
                )
                chosen = presence.chosen_circles(self.store.device_rules())
                if (name in chosen) != (new in chosen):
                    message += " " + t("This also changes who goes to your devices.")
                raise CircleExists(message)
        return self._replace_circle(name, new, actor)

    def remove_circle(self, name: str, actor: str) -> int | None:
        """From all contacts. The contacts stay."""
        return self._replace_circle(name, "", actor)

    def _replace_circle(self, old: str, new: str, actor: str) -> int | None:
        with self.dav.lock:
            members = [k for k in self._everyone().values() if old in k["circles"]]
            if not members:
                raise NotFound(t("That circle doesn’t exist."))
            if old == new:
                return None
            changes = []
            for k in members:
                circles = [c for c in (new if c == old else c for c in k["circles"]) if c]
                text = vcard.apply(k["_text"], {"circles": circles})
                changes.append(Change("contact", k["uid"], *map(vcard.as_stored, (k["_text"], text))))
            details = {"old": old, "new": new}
            was, renamed, rules = presence.CIRCLE + old, presence.CIRCLE + new, self.store.device_rules()
            if new and was in rules:
                # Part of the action, so that completing and undoing it take the rule along.
                details["rule"] = {"added": renamed not in rules}
            return self._act("circle", details, changes, actor)

    # --- Yourself ---

    def set_me(self, uid: str | None) -> None:
        """Says which contact is the owner. Only one can be."""
        if uid and uid not in self.dav.cards():
            raise NotFound(t("That contact doesn’t exist."))
        if uid and self.store.extras().get(uid, NO_EXTRAS)["archived"]:
            raise InvalidInput(t("This contact is archived. Bring it back first."))
        self.store.set_me(uid or "")

    # --- Map service ---

    def set_map_service(self, name: str) -> None:
        if name not in MAP_CHOICES:
            raise InvalidInput(t("That map service isn’t available. Please choose one from the list."))
        self.store.set_map_service(name)

    # --- Light or dark ---

    def set_theme(self, theme: str) -> None:
        if theme not in THEMES:
            raise InvalidInput(t("That appearance isn’t available. Please choose one from the list."))
        self.store.set_theme(theme)

    # --- Reminders ---

    def set_reminders(self, days: Iterable[int | str]) -> None:
        """When the calendar announces a date, in days before it. Nothing means never."""
        chosen = {str(d) for d in days}
        if not chosen <= {str(d) for d in REMINDER_CHOICES}:
            raise InvalidInput(t("Reminders are possible on the day and 1, 3, 7 or 14 days before."))
        with self.dav.lock:
            self.store.set_reminders(tuple(d for d in REMINDER_CHOICES if str(d) in chosen))
            self.dav.sync_birthdays()

    # --- Language ---

    def set_language(self, code: str) -> None:
        """The titles in the birthday calendar are translated, so they change too."""
        if code not in CATALOGUES:
            raise InvalidInput(t("That language isn’t available."))
        with self.dav.lock:
            self.store.set_language(code)
            self.dav.sync_birthdays()

    # --- History ---

    def history(
        self, uid: str | None = None, limit: int = 100, changes: bool = False, before: int | None = None
    ) -> list[dict]:
        """With `changes`, what each line changed, field by field."""
        entries, actions, names = self.store.history(uid, limit, before), self.store.actions(), self._names()
        rows = self.store.rows_of([e["action"] for e in entries if e["action"]]) if changes else {}
        for e in [*entries, *(r for group in rows.values() for r in group)]:
            if e["kind"] == "contact":
                names.setdefault(e["uid"], vcard.display_name(vcard.parse(e["before"] or e["after"])))
        result = []
        for e in entries:
            line = {
                "id": e["id"],
                "time": e["time"],
                "actor": _actor_name(e["actor"]),
                **_subject(e, actions.get(e["action"]), names),
            }
            if changes:
                line["changes"] = _groups(rows[e["action"]], names) if e["action"] else _single(e, names)
            result.append(line)
        return result

    def restore(self, number: int, actor: str) -> int | None:
        """Brings back how things were before this change. That shows up in the history too."""
        with self.dav.lock:
            e = self.store.history_entry(number)
            if e is None:
                raise NotFound(t("That entry doesn’t exist."))
            if e["action"]:
                return self._undo(e["action"], actor)
            self._check_not_merged(e)
            uid = e["uid"]
            if e["kind"] == "extras":
                self.store.set_extras(uid, {**NO_EXTRAS, **json.loads(e["before"])}, actor)
                self.dav.refresh()
            elif e["kind"] == "entry":
                if e["before"]:
                    self.store.set_entry(json.loads(e["before"]), actor)
                else:
                    self.store.remove_entry(json.loads(e["after"])["id"], actor)
            elif e["kind"] == "relationship":
                b = json.loads(e["before"] or e["after"])
                now = json.loads(e["after"] or e["before"])
                if any(b[f] != now[f] for f in ("a", "kind", "b")):  # the kind was changed
                    if not self.store.replace_relationship(now, b, actor):
                        raise InvalidInput(
                            t("This relationship has been changed since. Undo the later change first.")
                        )
                elif e["before"]:
                    self.store.set_relationship(**b, actor=actor)
                else:
                    self.store.remove_relationship(b["a"], b["kind"], b["b"], actor)
            else:
                card = self.dav.cards().get(uid)
                if e["before"]:
                    text = vcard.keep_photo(e["before"], card[2] if card else None)
                    self.dav.save(uid, text, card and card[1], actor)
                elif card:
                    self.dav.delete(uid, card[1], actor)
            self.dav.sync_birthdays()
        return None

    def _check_not_merged(self, e: dict) -> None:
        """What belonged to someone who was merged is with the other contact now. Bringing back one
        piece of it would hide that piece together with the deleted contact."""
        merged = {}
        for details in (a["details"] for a in self.store.actions().values() if a["kind"] == "merge"):
            merged[details["other"]] = None if details.get("undone") else details["keep"]
        about = {e["uid"]}
        if e["kind"] in ("entry", "relationship") and e["before"]:
            before = json.loads(e["before"])
            about |= entry_types.participants(before) if e["kind"] == "entry" else {before["a"], before["b"]}
        elif e["kind"] == "extras":
            about.add(json.loads(e["before"]).get("met_through", ""))
        for uid in {u for u in about if merged.get(u)} - self.dav.cards().keys():
            name = self._names().get(merged[uid], t("Deleted contact"))
            raise InvalidInput(
                t("This belonged to a contact that was merged with {name}. Undo that first.", name=name)
            )

    # --- Export ---

    def export(self) -> bytes:
        everyone = self._everyone()
        contacts = sorted(everyone.values(), key=lambda k: searchable(k["name"]))
        data = {
            # Without what is only calculated from the rest.
            "contacts": [
                {f: w for f, w in self._public(k).items() if f not in ("version", "last_contact")}
                for k in contacts
            ],
            "relationships": [
                {
                    "person": b["a"],
                    "is": b["kind"],
                    "of": b["b"],
                    "since": b["since"],
                    "until": b["until"],
                    **({"custom_label": b["custom_label"]} if "custom_label" in b else {}),
                }
                for b in self._connected(everyone)
            ],
        }
        target = io.BytesIO()
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
            z.writestr("contacts.vcf", "".join(k["_text"].rstrip() + "\r\n" for k in contacts))
            z.writestr("contacts.json", json.dumps(data, ensure_ascii=False, indent=2))
        return target.getvalue()


def _today() -> date:
    return datetime.now(TIMEZONE).date()


def _is_before(day: str, birthday: str) -> bool:
    """Only as precisely as both are known: `1980` is not before `1980-03`."""
    if birthday.startswith("--"):
        return False
    if birthday.startswith("~"):
        birthday = str(int(birthday[1:]) - ESTIMATE_OFF)
    return rel.is_before(day, birthday)


def _next_date(today: date, month: int, day: int) -> date:
    when = _date_in_year(today.year, month, day)
    return when if when >= today else _date_in_year(today.year + 1, month, day)


def _next_time(today: date, day: str) -> dict:
    """When `day` (`YYYY-MM-DD` or `--MM-DD`) comes round next, and for which time."""
    first = None if day.startswith("--") else date.fromisoformat(day)
    when = _next_date(max(today, first) if first else today, int(day[-5:-3]), int(day[-2:]))
    years = when.year - first.year if first else None
    return {"date": when.isoformat(), "in_days": (when - today).days, "years": years}


def _date_in_year(year: int, month: int, day: int) -> date:
    try:
        return date(year, month, day)
    except ValueError:  # 29 February
        return date(year, 3, 1) - timedelta(days=1)


def _has_ended(b: dict) -> bool:
    """The last day still counts. "Until 2026", entered in 2026, is taken as over."""
    return bool(b["until"]) and b["until"] < _today().isoformat()


def _conflict_summary(c: dict) -> dict:
    return {"number": c["id"], "device": c["actor"], "time": c["time"]}


def _actor_name(stored: str) -> str:
    return t(ACTORS[stored]) if stored in ACTORS else stored


def _subject(e: dict, action: dict | None, names: dict) -> dict:
    """Whom a line in the history is about, and what happened."""
    unknown = t("Deleted contact")
    if action is None:
        return {"uid": e["uid"], "name": names.get(e["uid"], unknown), "text": _description(e, names)}
    details = action["details"]
    if action["kind"] == "circle":
        text = (
            t("“{old}” is now “{new}”", **details)
            if details["new"]
            else t("“{old}” has been removed", **details)
        )
        about = {"uid": "", "name": t("Circles")}
    else:
        a, b = (names.get(details[k], unknown) for k in ("keep", "other"))
        both = {"a": a, "b": b}
        text = (
            t("Merged: {a} and {b}", **both)
            if action["kind"] == "merge"
            else t("Not the same person: {a} and {b}", **both)
        )
        about = {"uid": details["keep"], "name": a}
    return {**about, "text": t("Undone: {text}", text=text) if details.get("undone") else text}


def _single(e: dict, names: dict) -> list[dict]:
    found = what_changed.of(e, names)
    return [{"name": "", "text": "", "changes": found}] if found else []


def _groups(rows: list[dict], names: dict) -> list[dict]:
    """What an action changed, by person. Who had the same changes appears once, for renamed circles."""
    by_person, groups = {}, []
    for e in rows:
        found = what_changed.of(e, names)
        if e["kind"] in ("entry", "relationship"):
            groups.append({"name": "", "text": _description(e, names), "changes": found})
            continue
        whole = e["kind"] == "contact" and None in (e["before"], e["after"])
        if not (found or whole):
            continue
        key = (e["uid"], whole)
        if key not in by_person:
            by_person[key] = {"name": names.get(e["uid"], t("Deleted contact")), "text": "", "changes": []}
            groups.append(by_person[key])
        by_person[key]["text"] = _description(e, names) if whole else ""
        by_person[key]["changes"] += found
    combined = []
    for g in sorted(groups, key=lambda g: not g["name"]):  # people first, then entries and relationships
        same = (c for c in combined if c["name"] and (c["text"], c["changes"]) == (g["text"], g["changes"]))
        if g["name"] and (twin := next(same, None)):
            twin["names"].append(g["name"])
        else:
            combined.append({**g, "names": [g["name"]]})
    return [{**g, "name": ", ".join(sorted(g.pop("names"), key=searchable))} for g in combined]


def _description(e: dict, names: dict) -> str:
    if e["kind"] == "relationship":
        sentence = rel.full_sentence(json.loads(e["after"] or e["before"]), names)
        if e["before"] and e["after"]:
            old, new = (json.loads(e[side]) for side in ("before", "after"))
            if any(old[f] != new[f] for f in ("a", "kind", "b")):
                sentence = f"{rel.full_sentence(old, names)} → {sentence}"
            return t("Relationship changed: {text}", text=sentence)
        if e["after"]:
            return t("Relationship added: {text}", text=sentence)
        return t("Relationship removed: {text}", text=sentence)
    if e["kind"] == "entry":
        entry = json.loads(e["after"] or e["before"])
        values = {
            "entry": capitalized(t(entry_types.KINDS[entry["kind"]].name)),
            "text": entry_types.summary(entry),
        }
        if e["before"] and e["after"]:
            return t("{entry} changed: {text}", **values)
        return t("{entry} added: {text}", **values) if e["after"] else t("{entry} removed: {text}", **values)
    if e["kind"] == "contact":
        if e["before"] is None:
            return t("Contact added")
        if e["after"] is None:
            return t("Contact deleted")
        cards = [vcard.parse(e[s]) for s in ("before", "after")]
        old, new = map(vcard.as_dict, cards)
        # "Has a photo" is the same before and after a replacement, and an old photo isn't kept.
        old["photo"], new["photo"] = map(vcard.photo_value, cards)
    else:
        old, new = json.loads(e["before"]), json.loads(e["after"])
    fields = [t(name) for f, name in FIELD_LABELS.items() if old.get(f) != new.get(f)]
    return t("Changed: {fields}", fields=", ".join(fields) or t("other details"))
