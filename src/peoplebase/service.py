"""Everything the app can do. The web interface and MCP use the same actions."""

import hashlib
import io
import json
import re
import unicodedata
import uuid
import zipfile
from collections import Counter
from datetime import date, datetime, timedelta

from . import entries as entry_types
from . import relationships as rel
from . import schema, vcard
from .dates import format_date, parse_date
from .dav import Conflict, Dav
from .i18n import CATALOGUES, capitalized, current, in_all_languages, q, t
from .photos import shrink
from .store import AI, BROWSER, NO_EXTRAS, TIMEZONE, Store, to_json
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
# All other names in the history were chosen by the user.
ACTORS = {BROWSER: q("Browser"), AI: q("AI (OAuth)")}


class NotFound(LookupError):
    pass


# Unicode doesn't split these letters into a base letter and a mark.
BASE_LETTERS = str.maketrans(
    {"ł": "l", "ø": "o", "đ": "d", "ð": "d", "þ": "th", "æ": "ae", "œ": "oe", "ı": "i"}
)


def searchable(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold()).translate(BASE_LETTERS)
    return "".join(z for z in decomposed if not unicodedata.combining(z))


class ContactService:
    def __init__(self, dav: Dav, store: Store):
        self.dav, self.store = dav, store
        # (UID, ETag, language) -> parsed card. The common labels in it are already translated.
        self._parsed: dict[tuple[str, str, str], dict] = {}

    # --- Reading ---

    def _everyone(self) -> dict[str, dict]:
        """All contacts with their extras, plus ETag and vCard for internal use."""
        extras, cards, language = self.store.extras(), self.dav.cards(), current()
        me = self.store.me()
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
        result = {}
        for uid, (_, etag, text) in cards.items():
            extra = extras.get(uid, NO_EXTRAS)
            version = hashlib.sha256((etag + to_json(extra)).encode()).hexdigest()[:16]
            result[uid] = {
                **parsed[uid, etag, language],
                **extra,
                "birthday": parsed[uid, etag, language]["birthday"] or extra["born"],
                "entries": {kind: entry_types.ordered(kind, e) for kind, e in entries[uid].items()},
                "me": uid == me,
                "version": version,
                "_etag": etag,
                "_text": text,
            }
        return result

    def contacts(self, search: str = "") -> list[dict]:
        """Contacts by name. Every word of the search has to appear somewhere."""
        matches = []
        for k in self._everyone().values():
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
            if all(w in haystack or (w.isdigit() and w in numbers) for w in words):
                matches.append(self._public(k))
        return sorted(matches, key=lambda k: searchable(k["name"]))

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
                        "label": rel.label(kind, k["gender"]),
                        "since": b["since"],
                        "until": b["until"],
                        "ended": _has_ended(b),
                    }
                )
        order = list(rel.KINDS)
        items.sort(key=lambda b: (b["ended"], order.index(b["kind"]), searchable(b["name"])))
        through = everyone.get(everyone[uid]["met_through"])
        entries = everyone[uid]["entries"]
        moments = []
        for m in entries["moment"]:
            others = sorted((everyone[p] for p in m["people"]), key=lambda k: searchable(k["name"]))
            names = {"people": [k["uid"] for k in others], "with": [k["name"] for k in others]}
            moments.append({**m, **names})
        return {
            **self._public(everyone[uid]),
            "entries": {**entries, "moment": moments},
            "relationships": items,
            "met_through_name": through["name"] if through else "",
        }

    def circles(self) -> list[tuple[str, int]]:
        """All circles with the number of their contacts, the common ones first.

        A common one is called whatever it is already called in use, in any language. Otherwise it
        would appear twice after switching the language."""
        counts = Counter(name for k in self._everyone().values() for name in k["circles"])
        common = [
            name
            for circle in COMMON_CIRCLES
            for name in ([n for n in in_all_languages(circle) if counts[n]] or [t(circle)])
        ]
        custom = sorted(counts.keys() - set(common), key=searchable)
        return [(name, counts[name]) for name in (*common, *custom)]

    def circle_suggestions(self) -> list[str]:
        """All circles and a few more that many people need."""
        names = [name for name, _ in self.circles()]
        return names + [t(c) for c in MORE_CIRCLES if not set(in_all_languages(c)) & set(names)]

    def _connected(self, everyone: dict) -> list[dict]:
        return [b for b in self.store.relationships() if b["a"] in everyone and b["b"] in everyone]

    def contacts_to_complete(self) -> list[dict]:
        """Contacts where it isn't known yet how you met. The newest first."""
        everyone, created = self._everyone(), self.store.created()
        connected = {uid for b in self._connected(everyone) for uid in (b["a"], b["b"])}
        unknown = {"since": None, "by": "", "number": 0}
        incomplete = [
            {**self._public(k), **since, "by": _actor_name(since["by"])}
            for uid, k in everyone.items()
            if not (any(k[f] for f in COMPLETE_IF_ANY) or uid in connected or k["me"])
            for since in [created.get(uid, unknown)]
        ]
        return sorted(incomplete, key=lambda k: -k["number"])

    def how_met_suggestions(self, limit: int) -> list[str]:
        """The most frequent answers to "How do you know each other?" so far, as suggestions."""
        first_lines = (k["how_met"].split("\n")[0] for k in self._everyone().values())
        return [value for value, _ in Counter(e for e in first_lines if e).most_common(limit)]

    def place_suggestions(self) -> list[str]:
        """Where moments have been so far, the most frequent places first, then the latest."""
        places = Counter(e["place"] for e in reversed(self.store.entries()) if e["place"])
        return [place for place, _ in places.most_common()]

    def network(self) -> dict:
        everyone = self._everyone()
        edges = [
            {
                "a": b["a"],
                "b": b["b"],
                "kind": b["kind"],
                "a_is": rel.label(b["kind"], everyone[b["a"]]["gender"]),
                "b_is": rel.label(rel.inverse(b["kind"]), everyone[b["b"]]["gender"]),
                "period": rel.period(b["since"], b["until"]),
                "ended": _has_ended(b),
            }
            for b in self._connected(everyone)
        ]
        connected = {uid for k in edges for uid in (k["a"], k["b"])} | {
            u for u in everyone if everyone[u]["me"]
        }
        ordered = sorted(everyone.values(), key=lambda k: searchable(k["name"]))
        return {
            "people": [self._public(k) for k in ordered if k["uid"] in connected],
            "alone": [self._public(k) for k in ordered if k["uid"] not in connected],
            "edges": edges,
        }

    def photo(self, uid: str) -> bytes | None:
        card = self.dav.cards().get(uid)
        return card and vcard.photo(vcard.parse(card[2]))

    def upcoming_birthdays(self, days: int = 60, today: date | None = None) -> list[dict]:
        today = today or _today()
        result = []
        for k in self._everyone().values():
            if not vcard.has_day(k["birthday"]) or k["deceased"]:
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

    def home(self, today: date | None = None) -> dict:
        """The time around today: what was, what is coming, who hasn't been around, this day in other years."""
        today = today or _today()
        with_me = self._everyone()
        everyone = {uid: k for uid, k in with_me.items() if not k["me"]}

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
        }

    def _coming(self, everyone: dict, today: date, person) -> list[dict]:
        """Birthdays, round anniversaries of the day you met, and of couples."""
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
        found.sort(key=lambda c: (c["in_days"], searchable(c["person"]["name"])))
        # A couple can have two anniversaries, as partners and as spouses. The next one is enough.
        couples = {}
        for c in found:
            if "with" in c:
                couples.setdefault(frozenset((c["person"]["uid"], c["with"]["uid"])), c)
        found = [c for c in found if "with" not in c or c in couples.values()]
        near = [c for c in found if c["in_days"] <= FAR_AHEAD]
        return near or [c for c in found if c["kind"] == "birthday"][:1]

    @staticmethod
    def _public(k: dict) -> dict:
        """`born` is already in the birthday."""
        return {f: w for f, w in k.items() if not f.startswith("_") and f != "born"}

    # --- Changing ---

    def create(self, fields: dict, actor: str, today: date | None = None) -> str:
        fields, extras = self._split(fields)
        nothing = {**NO_EXTRAS, "birthday": ""}
        self._check_dates({**nothing, **fields, **extras}, nothing, today or _today())
        self._place_birthday(fields, extras, "")
        uid = str(uuid.uuid4())
        text = vcard.apply(None, {"first_name": "", **fields, "uid": uid})
        with self.dav.lock:
            self._check_met_through(uid, extras, {}, self.dav.cards())
            self.dav.save(uid, text, None, actor)
            try:
                self.store.set_extras(uid, {**NO_EXTRAS, **extras}, actor)
            except Exception:
                self.dav.delete(uid, self.dav.cards()[uid][1], actor)
                raise
        return uid

    def update(
        self, uid: str, fields: dict, version: str | None, actor: str, today: date | None = None
    ) -> dict:
        """Changes only the given fields. Does nothing if `version` no longer matches."""
        fields, extras = self._split(fields)
        with self.dav.lock:
            k = self._everyone().get(uid)
            if k is None:
                raise NotFound(t("That contact doesn’t exist."))
            if version is not None and version != k["version"]:
                raise Conflict(t("This contact has changed in the meantime. Please reload and try again."))
            self._check_met_through(uid, extras, k, self.dav.cards())
            self._check_dates({**k, **fields, **extras}, k, today or _today())
            self._place_birthday(fields, extras, k["birthday"])
            if any(k[f] != w for f, w in fields.items()):
                self.dav.save(uid, vcard.apply(k["_text"], fields), k["_etag"], actor)
            self.store.set_extras(uid, {**{f: k[f] for f in NO_EXTRAS}, **extras}, actor)
            return self.contact(uid)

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
            extras["death_date"] = ""
        if extras.get("gender", "") not in ("", "m", "f", "x"):
            raise InvalidInput(t("Gender: only m, f, x or nothing is allowed."))
        for f in {"deceased", "skipped"} & extras.keys():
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
                raise InvalidInput(t("Moment: choose the others from your contacts."))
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
            self.store.set_entry(new, actor)

    def add_moment(self, people: list[str], details: dict, actor: str) -> None:
        """A moment that isn't added from one person's page."""
        if not people:
            raise InvalidInput(t("Choose who was there."))
        self.set_entry(people[0], "moment", {**details, "people": people[1:]}, actor)

    def remove_entry(self, uid: str, number: int, actor: str) -> None:
        if not any(e["id"] == number and uid in entry_types.participants(e) for e in self.store.entries()):
            raise NotFound(t("That entry doesn’t exist."))
        self.store.remove_entry(number, actor)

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
            {"uid": d["uid"], "name": vcard.as_dict_safe(d["before"], d["uid"])["name"], "time": d["time"]}
            for d in self.store.deleted()
            if d["uid"] not in existing
        ]

    def erase(self, uid: str) -> None:
        """Removes a deleted contact for good, from the history too. Not offered to an AI."""
        with self.dav.lock:
            if uid in self.dav.cards():
                raise InvalidInput(t("Only a deleted contact can be erased for good."))
            if uid not in {d["uid"] for d in self.store.deleted()}:
                raise NotFound(t("That contact doesn’t exist."))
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
    ) -> None:
        """`person` is the `kind` of `of`, for example: Ben is the child of Anna.

        Without `since` or `until`, an existing relationship keeps what it has."""
        if kind not in rel.KINDS:
            raise InvalidInput(t("Unknown relationship. Choose one of: {types}.", types=", ".join(rel.KINDS)))
        if person == of:
            raise InvalidInput(t("A relationship needs two different people."))
        with self.dav.lock:
            everyone = self._everyone()
            if not {person, of} <= everyone.keys():
                raise NotFound(t("At least one of the two people doesn’t exist."))
            key = rel.normalized(person, kind, of)
            others = self._connected(everyone)
            old = next((b for b in others if (b["a"], b["kind"], b["b"]) == key), None)
            before = {f: old[f] if old else "" for f in ("since", "until")}
            period = {
                f: before[f] if given is None else parse_date(given)
                for f, given in (("since", since), ("until", until))
            }
            if rel.is_before(period["until"], period["since"]):
                raise InvalidInput(t("A relationship can’t end before it starts."))
            new = {**dict(zip(("a", "kind", "b"), key, strict=True)), **period}
            others = [b for b in others if b is not old]
            problem = rel.contradiction(new, others, everyone)
            # What already was contradictory can still be changed, step by step.
            if problem and not (old and rel.contradiction(old, others, everyone)):
                raise InvalidInput(problem)
            self.store.set_relationship(*key, actor, **period)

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

    # --- Yourself ---

    def set_me(self, uid: str | None) -> None:
        """Says which contact is the owner. Only one can be."""
        if uid and uid not in self.dav.cards():
            raise NotFound(t("That contact doesn’t exist."))
        self.store.set_me(uid or "")

    # --- Language ---

    def set_language(self, code: str) -> None:
        """The titles in the birthday calendar are translated, so they change too."""
        if code not in CATALOGUES:
            raise InvalidInput(t("That language isn’t available."))
        with self.dav.lock:
            self.store.set_language(code)
            self.dav.sync_birthdays()

    # --- History ---

    def history(self, uid: str | None = None, limit: int = 100) -> list[dict]:
        entries = self.store.history(uid, limit)
        names = {u: vcard.display_name(vcard.parse(k)) for u, (_, _, k) in self.dav.cards().items()}
        for e in entries:
            if e["kind"] == "contact":
                names.setdefault(e["uid"], vcard.display_name(vcard.parse(e["before"] or e["after"])))
        return [
            {
                "id": e["id"],
                "time": e["time"],
                "actor": _actor_name(e["actor"]),
                "uid": e["uid"],
                "name": names.get(e["uid"], t("Deleted contact")),
                "text": _description(e, names),
            }
            for e in entries
        ]

    def restore(self, number: int, actor: str) -> None:
        """Brings back how things were before this change. That shows up in the history too."""
        with self.dav.lock:
            e = self.store.history_entry(number)
            if e is None:
                raise NotFound(t("That entry doesn’t exist."))
            uid = e["uid"]
            if e["kind"] == "extras":
                self.store.set_extras(uid, {**NO_EXTRAS, **json.loads(e["before"])}, actor)
            elif e["kind"] == "entry":
                if e["before"]:
                    self.store.set_entry(json.loads(e["before"]), actor)
                else:
                    self.store.remove_entry(json.loads(e["after"])["id"], actor)
            elif e["kind"] == "relationship":
                b = json.loads(e["before"] or e["after"])
                if e["before"]:
                    self.store.set_relationship(**b, actor=actor)
                else:
                    self.store.remove_relationship(b["a"], b["kind"], b["b"], actor)
            else:
                card = self.dav.cards().get(uid)
                if e["before"]:
                    self.dav.save(uid, e["before"], card and card[1], actor)
                elif card:
                    self.dav.delete(uid, card[1], actor)

    # --- Export ---

    def export(self) -> bytes:
        everyone = self._everyone()
        contacts = sorted(everyone.values(), key=lambda k: searchable(k["name"]))
        data = {
            "contacts": [{f: w for f, w in self._public(k).items() if f != "version"} for k in contacts],
            "relationships": [
                {"person": b["a"], "is": b["kind"], "of": b["b"], "since": b["since"], "until": b["until"]}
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


def _date_in_year(year: int, month: int, day: int) -> date:
    try:
        return date(year, month, day)
    except ValueError:  # 29 February
        return date(year, 3, 1) - timedelta(days=1)


def _has_ended(b: dict) -> bool:
    """The last day still counts. "Until 2026", entered in 2026, is taken as over."""
    return bool(b["until"]) and b["until"] < date.today().isoformat()


def _actor_name(stored: str) -> str:
    return t(ACTORS[stored]) if stored in ACTORS else stored


def _description(e: dict, names: dict) -> str:
    if e["kind"] == "relationship":
        sentence = rel.full_sentence(json.loads(e["after"] or e["before"]), names)
        if e["before"] and e["after"]:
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
        old, new = (vcard.as_dict(vcard.parse(e[s])) for s in ("before", "after"))
    else:
        old, new = json.loads(e["before"]), json.loads(e["after"])
    fields = [t(name) for f, name in FIELD_LABELS.items() if old.get(f) != new.get(f)]
    return t("Changed: {fields}", fields=", ".join(fields) or t("other details"))
