"""Made-up networks for tests and screenshots: (people, relationships), a relationship reads `a is the kind of b`."""

import os
import random
from itertools import combinations, islice

# How much longer a layout may take than on our own computer. The machines of GitHub are slower and shared.
PATIENCE = 4 if os.environ.get("CI") else 1

# First name: (last name, gender, circle)
FAMILIES = {
    **dict.fromkeys(("Walter", "Klaus", "Paul"), ("Berger", "m", "Family")),
    **dict.fromkeys(("Hilde", "Sabine", "Monika", "Nina"), ("Berger", "f", "Family")),
    **dict.fromkeys(("Ernst", "Martin", "Jan", "Tim", "Emil"), ("Sommer", "m", "Family")),
    **dict.fromkeys(("Ruth", "Petra", "Lea", "Ida"), ("Sommer", "f", "Family")),
    "Ute": ("Krüger", "f", "Family"),
    "Frank": ("Krüger", "m", "Family"),
    "Mia": ("Krüger", "f", "Family"),
    "Yusuf": ("Demir", "m", "Family"),
    "Elif": ("Demir", "f", "Family"),
    "Sara": ("Demir", "f", "Family"),
    "Cem": ("Sample", "m", "Friends"),
    "Oskar": ("Reuter", "m", "Friends"),
    "Greta": ("Voss", "f", "Choir"),
    "Marek": ("Novák", "m", "Work"),
    "Özlem": ("Aydın", "", "Work"),
}


def _couple(a, b, *children):
    return [(a, "spouse", b)] + [(p, "parent", k) for k in children for p in (a, b)]


RELATIONSHIPS = [
    *_couple("Walter", "Hilde", "Petra", "Klaus", "Sabine"),
    *_couple("Ernst", "Ruth", "Martin", "Ute"),
    *_couple("Petra", "Martin", "Jan", "Lea", "Tim"),
    *_couple("Klaus", "Monika", "Nina", "Paul"),
    *_couple("Ute", "Frank", "Mia"),
    *_couple("Yusuf", "Elif", "Sara"),
    *_couple("Jan", "Sara", "Emil", "Ida"),
    ("Jan", "sibling", "Lea"),
    ("Lea", "sibling", "Tim"),
    ("Nina", "sibling", "Paul"),
    ("Petra", "sibling", "Klaus"),
    ("Walter", "grandparent", "Jan"),
    ("Hilde", "grandparent", "Lea"),
    ("Klaus", "aunt_uncle", "Jan"),
    ("Nina", "cousin", "Lea"),
    ("Cem", "best_friend", "Jan"),
    ("Greta", "friend", "Lea"),
    ("Oskar", "friend", "Cem"),
    ("Marek", "manager", "Jan"),
    ("Özlem", "colleague", "Jan"),
]
UNCONNECTED = "Lena Tom Fatima Dora Henrik Aylin Moritz Svenja Pavel Judith Rafael Maximiliane".split()

HUB = [
    ("Hub", kind, f"P{n}")
    for n, kind in enumerate(
        "child child parent parent sibling sibling spouse grandchild niece_nephew cousin"
        " friend friend best_friend colleague report".split()
    )
]


def many(count):
    """Lots of small families over three generations, each one friends with another family."""
    names, edges = [f"V{n}" for n in range(count)], []
    for n in range(0, count - 9, 10):
        o, p, e, f, k, l, m, x, y, z = names[n : n + 10]
        edges += [*_couple(o, p, e, x), *_couple(e, f, k, l, m), (y, "friend", k), (z, "colleague", e)]
        if n:
            edges.append((z, "friend", names[n - 2]))
    return names, edges


def busy(count):
    """Like a real address book: families, groups of friends who know each other, teams, and "V000" who knows many."""
    names, edges, known = [f"V{n:03}" for n in range(count)], [], set()

    def add(a, kind, b):
        if a != b and (pair := frozenset((a, b))) not in known:
            known.add(pair)
            edges.append((a, kind, b))

    chance = random.Random(7)
    waiting = iter(names[1:])
    while group := list(islice(waiting, 16)):
        family, friends, team = group[:5], group[5:11], group[11:]
        if len(family) == 5:
            for one, kind, other in _couple(*family):
                add(one, kind, other)
        for a, b in combinations(friends, 2):
            if chance.random() < 0.67:
                add(a, "friend", b)
        for friend in friends[:3]:
            add(names[0], "friend", friend)
        for other in team[1:]:
            add(team[0], "manager", other)
        if team:
            add(names[0], "colleague", team[0])
        for _ in range(4):
            add(chance.choice(group), "acquaintance", chance.choice(names[: names.index(group[-1]) + 1]))
    return names, edges


def as_data(edges, names=()):
    """As the page gets it: nodes with a slug, edges with indexes."""
    everyone = sorted({*names, *(p for a, _, b in edges for p in (a, b))})
    index = {name: n for n, name in enumerate(everyone)}
    return {
        "nodes": [{"slug": n} for n in everyone],
        "edges": [{"a": index[a], "b": index[b], "kind": kind} for a, kind, b in edges],
    }


def create(service, people=FAMILIES, edges=RELATIONSHIPS, unconnected=UNCONNECTED):
    uid = {}
    for name in dict.fromkeys([*people, *(p for a, _, b in edges for p in (a, b)), *unconnected]):
        last_name, gender, circle = people.get(name, ("Muster", "", "Friends"))
        fields = {"first_name": name, "last_name": last_name, "gender": gender, "circles": [circle]}
        uid[name] = service.create(fields, "Sample")
    for a, kind, b in edges:
        service.set_relationship(uid[a], kind, uid[b], "Sample")
    return uid
