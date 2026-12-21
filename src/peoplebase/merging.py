"""Making one contact out of two: what is compared, what moves, and what can't be kept.

Nothing is saved here. `plan` works out the changes, and the service makes them all at once.
"""

import json
from dataclasses import dataclass, field
from datetime import date

from . import relationships as rel
from .entries import ONCE, participants, same, shared, summary
from .i18n import t
from .store import Change, to_json
from .vcard import FIELD_LABELS, InvalidInput, keep_photo

# Every field is in one of these, so a new one is compared without doing anything here.
LISTS = ("phones", "emails", "addresses", "contact_methods", "circles")
SINGLE = tuple(f for f in FIELD_LABELS if f not in (*LISTS, "photo"))
JOINABLE = ("how_met", "food", "note")
DATES = ("birthday", "met_on", "death_date")


class Undecided(InvalidInput):
    """Values differ and nobody has said which one is right."""

    def __init__(self, fields: list[str]):
        self.fields = fields
        names = ", ".join(t(FIELD_LABELS[f]) for f in fields)
        super().__init__(t("These details differ, please choose for each one: {fields}.", fields=names))


@dataclass
class Plan:
    """What becomes of two contacts, before anything happens."""

    keep: dict
    other: dict
    differences: dict[str, tuple]  # field -> both values, the one of `keep` first
    notes: list[str] = field(default_factory=list)  # what is dropped
    problem: str = ""  # why it isn't possible like this
    moving: list[Change] = field(default_factory=list)

    def suggestion(self, name: str) -> str:
        """The more complete value. Texts are joined, then nothing is lost."""
        a, b = self.differences[name]
        if self.joined(name):
            return "both"
        if name in ("photo", "met_through"):
            return "keep"
        # An estimated year says less than any other date.
        ours, theirs = (0 if name in DATES and value.startswith("~") else len(value) for value in (a, b))
        return "other" if theirs > ours else "keep"

    def joined(self, name: str) -> str:
        """Both values as one, where that makes sense."""
        a, b = self.differences[name]
        if name in JOINABLE:
            return f"{a}\n{b}"
        if name == "birthday":  # a day without a year, and a year with nothing or the same month
            for day, year in ((a, b), (b, a)):
                if (
                    day.startswith("--")
                    and year[:4].isdecimal()
                    and len(year) < 10
                    and year[4:] in ("", day[1:4])
                ):
                    return _if_it_exists(year[:4] + day[1:])
        return ""

    def value(self, name: str, choice: str):
        """`choice` is keep, other or both."""
        a, b = self.differences[name]
        if name == "photo":
            a, b = self.keep["uid"], self.other["uid"]
        options = {"keep": a, "other": b} | ({"both": both} if (both := self.joined(name)) else {})
        if choice not in options:
            raise Undecided([name])
        return options[choice]

    def suggested(self) -> dict:
        return {f: self.value(f, self.suggestion(f)) for f in self.differences}


def _if_it_exists(day: str) -> str:
    """29 February needs a leap year."""
    try:
        return date.fromisoformat(day).isoformat()
    except ValueError:
        return ""


def _containing(name: str, a: str, b: str) -> str:
    """The value that already says what the other one says, or nothing if they differ."""
    if name in JOINABLE and (a in b or b in a):
        return b if a in b else a
    if name in DATES:
        for less, more in ((a, b), (b, a)):
            in_year = less.startswith("~") and more[:4] == less[1:]
            in_day = less.startswith("--") and len(more) == 10 and more.endswith(less[1:])
            if more.startswith(less) or in_year or in_day:
                return more
    return a if a == b else ""


def compare(keep: dict, other: dict, everyone: dict, photos: tuple) -> Plan:
    """`keep` without its connection to `other`, and the single values in which the two differ."""
    for k, second in ((keep, other), (other, keep)):
        # Introduced by each other, or by someone who was deleted: that says nothing any more.
        if k["met_through"] == second["uid"] or (second["met_through"] and k["met_through"] not in everyone):
            k["met_through"] = ""
    differences = {f: (keep[f], other[f]) for f in SINGLE if f in keep and keep[f] and other[f]}
    differences = {f: both for f, both in differences.items() if not _containing(f, *both)}
    if all(photos) and photos[0] != photos[1]:
        differences["photo"] = (keep["uid"], other["uid"])
    return Plan(keep, other, differences)


def new_fields(plan: Plan, values: dict) -> dict:
    """The single values for the contact that stays, as fields for the service."""
    if undecided := [f for f in plan.differences if f not in values]:
        raise Undecided(undecided)
    if more := values.keys() - plan.differences.keys():
        names = ", ".join(sorted(more))
        raise InvalidInput(t("Only values that differ can be chosen, not: {fields}", fields=names))
    if values.get("photo", plan.keep["uid"]) not in (plan.keep["uid"], plan.other["uid"]):
        raise Undecided(["photo"])
    result = {f: w for f, w in values.items() if f != "photo"}
    for f in SINGLE:
        ours, theirs = plan.keep.get(f), plan.other.get(f)
        if f == "archived":  # Who is merged into someone current doesn't take them out of the lists.
            continue
        if theirs and f not in plan.differences:
            value = _containing(f, ours, theirs) if ours else theirs
            if value != ours:
                result[f] = value
    return result


def move(plan: Plan, birthday: str, everyone: dict, store) -> None:
    """Everything that points to `other` points to `keep` afterwards."""
    keep, other = plan.keep["uid"], plan.other["uid"]
    changes = plan.moving
    for uid, extra in store.extras().items():
        if extra["met_through"] == other and uid not in (keep, other):
            new = to_json({**extra, "met_through": keep})
            changes.append(Change("extras", uid, to_json(extra), new))
    kept = [e for e in store.entries() if e["uid"] == keep]
    for e in store.entries():
        if e["uid"] == other and e["kind"] in ONCE and any(same(e, k) for k in kept):
            changes.append(Change("entry", other, to_json(e), None))
        elif other in (people := participants(e)):
            people = people - {other} | {keep}  # a moment both were in stays one
            new = shared({**e, "people": people}, keep if e["uid"] == other else e["uid"], people)
            changes.append(Change("entry", new["uid"], to_json(e), to_json(new)))
    _move_relationships(plan, birthday, everyone, store.relationships())
    if store.me() == other:
        changes.append(Change("me", keep, to_json(other), to_json(keep)))
    distinct = store.distinct()
    for pair in sorted(distinct):
        if other in pair:
            changes.append(Change("distinct", pair[0], to_json(pair), None))
            (third,) = {*pair} - {other}
            new = tuple(sorted((keep, third)))
            if third != keep and new not in distinct:
                changes.append(Change("distinct", new[0], None, to_json(new)))


def _move_relationships(plan: Plan, birthday: str, everyone: dict, existing: list[dict]) -> None:
    keep, other = plan.keep["uid"], plan.other["uid"]
    names = {uid: k["name"] for uid, k in everyone.items()}
    existing = [{f: w for f, w in b.items() if f != "id"} for b in existing]
    stored = {(b["a"], b["kind"], b["b"]): b for b in existing}
    after, moved = {key: b for key, b in stored.items() if other not in key}, {}
    for key, b in stored.items():
        if other not in key:
            continue
        plan.moving.append(Change("relationship", b["a"], to_json(b), None))
        if keep in key:
            text = rel.full_sentence(b, names)
            plan.notes.append(t("The relationship between the two is dropped: {text}", text=text))
            continue
        a, kind, c = rel.normalized(*(keep if part == other else part for part in key))
        new = {**b, "a": a, "kind": kind, "b": c}
        if old := after.get((a, kind, c)):
            new = {**old, **rel.combined_period(old, b)}
            if dropped := [p for p in (rel.period(b["since"], b["until"]),) if p and not _contains(new, b)]:
                text = rel.full_sentence(new, names)
                plan.notes.append(t("{text}: “{period}” is dropped", text=text, period=dropped[0]))
            if b.get("custom_label", "") != new.get("custom_label", ""):
                text = rel.full_sentence(new, names)
                plan.notes.append(t("{text}: “{period}” is dropped", text=text, period=b["custom_label"]))
        after[a, kind, c] = moved[a, kind, c] = new
    for key, new in moved.items():
        before = stored.get(key)
        if new != before:
            plan.moving.append(Change("relationship", new["a"], before and to_json(before), to_json(new)))
    people = {**everyone, keep: {**everyone[keep], "birthday": birthday}}
    visible = [b for b in after.values() if {b["a"], b["b"]} <= everyone.keys()]
    for b in visible:
        if keep not in (b["a"], b["b"]):
            continue
        problem = rel.contradiction(b, [x for x in visible if x is not b], people)
        # What was contradictory before doesn't get worse.
        if problem and not _was_contradictory(b, keep, other, existing, everyone):
            plan.problem = problem
            return


def _contains(new: dict, old: dict) -> bool:
    return all(new[f].startswith(old[f]) for f in ("since", "until"))


def _was_contradictory(b: dict, keep: str, other: str, existing: list[dict], everyone: dict) -> bool:
    visible = [x for x in existing if {x["a"], x["b"]} <= everyone.keys()]
    parts = (b["a"], b["kind"], b["b"])
    keys = {rel.normalized(*(uid if part == keep else part for part in parts)) for uid in (keep, other)}
    return any(
        rel.contradiction(old, [x for x in visible if x is not old], everyone)
        for old in visible
        if (old["a"], old["kind"], old["b"]) in keys
    )


def opposite(changes: list[Change]) -> list[Change]:
    """What brings back how it was, the last change first."""
    return [
        # A photo that the history didn't keep doesn't come back.
        Change(
            c.kind,
            c.uid,
            c.after,
            keep_photo(c.before, None) if c.kind == "contact" and c.before else c.before,
        )
        for c in reversed(changes)
    ]


def described(c: Change, names: dict[str, str]) -> str:
    """What a change is about, for saying what is in the way."""
    value = json.loads(c.after or c.before) if c.kind in ("relationship", "entry") else None
    if c.kind == "relationship":
        return rel.full_sentence(value, names)
    name = names.get(c.uid, t("Deleted contact"))
    if c.kind == "entry":
        return f"{name} ({summary(value)})"
    return name
