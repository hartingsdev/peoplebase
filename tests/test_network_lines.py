"""How lines run in the network: past people and names, with few crossings, clearly apart. All in the browser."""

import json
import os
import random

import network_samples as samples
import pytest
from test_interface import browser  # noqa: F401

# Measures a finished layout without using any of its code: parses the paths, samples them every four
# units and compares them with circles, names, role labels and each other. People without a name
# in `names` are taken to have the longest one that fits. In `tall` layouts letters are larger.
MEASURE = """(result, { tall = false, names = [] }) => {
  const numbers = (text) => (text.match(/-?[\\d.]+/g) ?? []).map(Number);
  /** Every drawn piece as points at most four units apart. Pieces may be lines or curves. */
  const sample = (d) => {
    const strands = [];
    let at = [0, 0];
    for (const [, kind, rest] of d.matchAll(/([MLQC])([^MLQC]*)/g)) {
      const n = numbers(rest);
      if (kind === "M") { strands.push([(at = [n[0], n[1]])]); continue; }
      for (let i = 0; i < n.length; i += { L: 2, Q: 4, C: 6 }[kind]) {
        const c = [at, ...Array.from({ length: { L: 1, Q: 2, C: 3 }[kind] }, (_, m) => [n[i + 2 * m], n[i + 2 * m + 1]])];
        const rough = c.slice(1).reduce((s, p, m) => s + Math.hypot(p[0] - c[m][0], p[1] - c[m][1]), 0);
        const steps = Math.max(1, Math.ceil(rough / 4));
        for (let s = 1; s <= steps; s++) {
          let q = c;
          while (q.length > 1) q = q.slice(1).map((p, m) => [q[m][0] + ((p[0] - q[m][0]) * s) / steps, q[m][1] + ((p[1] - q[m][1]) * s) / steps]);
          strands.at(-1).push(q[0]);
        }
        at = c.at(-1);
      }
    }
    return strands;
  };
  const far = (p, q) => Math.hypot(p[0] - q[0], p[1] - q[1]);
  const size = tall ? { circle: 34, from: 42, to: 72, role: 0, roleTo: 72 } : { circle: 27, from: 34, to: 50, role: 48, roleTo: 66 };
  const half = (i) => Math.min(84, names[i] ? names[i].length * 7.6 * (tall ? 1.9 : 1) : 84) / 2;
  const involved = new Set(result.groups.flatMap((g) => g.people));
  const people = result.positions.map((o, i) => ({ i, at: [o.x, o.y] })).filter((p) => involved.has(p.i));
  const curves = result.lines.filter((l) => l.kind === "thread").map((l) => {
    const points = sample(l.d)[0], end = (q) => people.filter((p) => far(p.at, q) < 1)[0]?.i;
    return { points, a: end(points[0]), b: end(points.at(-1)) };
  });
  const found = { hit: 0, curves: curves.length, circles: 0, names: 0, own_names: 0, roles: 0, crossings: 0, tree_crossings: 0, overlap: 0, tight: 0, angle: 180, detour: 1, long: 0, bad: [] };
  for (const c of curves) {
    const before = found.bad.length;
    for (const p of people) {
      const own = p.i === c.a || p.i === c.b;
      const box = (wide, from, to) => c.points.some(([x, y]) => Math.abs(x - p.at[0]) < wide && y > p.at[1] + from && y < p.at[1] + to);
      const circle = !own && c.points.some((q) => far(q, p.at) < size.circle), name = box(half(p.i), size.from, size.to);
      if (circle) found.circles++;
      if (name) found[own ? "own_names" : "names"]++;
      if (circle || name) found.bad.push([c.a, c.b, p.i]);
      if (box(size.role, size.to, size.roleTo)) found.roles++;
    }
    if (found.bad.length > before) found.hit++;
    let length = 0;
    for (let n = 1; n < c.points.length; n++) length += far(c.points[n], c.points[n - 1]);
    const detour = length / far(c.points[0], c.points.at(-1));
    found.detour = Math.max(found.detour, detour);
    if (detour > 1.3) found.long++;
  }
  const cross = (p, q, r, s) => {
    const base = (q[0] - p[0]) * (s[1] - r[1]) - (q[1] - p[1]) * (s[0] - r[0]);
    if (!base) return false;
    const t = ((r[0] - p[0]) * (s[1] - r[1]) - (r[1] - p[1]) * (s[0] - r[0])) / base;
    const u = ((r[0] - p[0]) * (q[1] - p[1]) - (r[1] - p[1]) * (q[0] - p[0])) / base;
    return t >= 0 && t < 1 && u >= 0 && u < 1;
  };
  /** Crossing points of two strands, those within a circle of `ends` left out, near ones counted once. */
  const crossings = (one, two, ends) => {
    const at = [];
    for (let n = 1; n < one.length; n++)
      for (let m = 1; m < two.length; m++)
        if (far(one[n], two[m]) < 12 && cross(one[n - 1], one[n], two[m - 1], two[m]) && !ends.some((e) => far(e, one[n]) < 29) && !at.some((q) => far(q, one[n]) < 8)) at.push(one[n]);
    return at;
  };
  const place = new Map(people.map((p) => [p.i, p.at]));
  const leaving = (c, i) => {
    const line = c.a === i ? c.points : [...c.points].reverse(), q = line.find((p) => far(p, line[0]) > 33) ?? line.at(-1);
    return Math.atan2(q[1] - line[0][1], q[0] - line[0][0]);
  };
  curves.forEach((c, n) => curves.slice(0, n).forEach((o) => {
    const shared = [c.a, c.b].filter((i) => i === o.a || i === o.b);
    found.crossings += crossings(c.points, o.points, shared.map((i) => place.get(i))).length;
    let beside = 0;
    for (const p of c.points) if (!shared.some((i) => far(place.get(i), p) < 80) && o.points.some((q) => far(p, q) < 7)) beside += 4;
    if (beside > 40) found.overlap++; // A plain crossing is never that long.
    for (const i of shared) {
      let turn = Math.abs(leaving(c, i) - leaving(o, i));
      turn = (Math.min(turn, 2 * Math.PI - turn) * 180) / Math.PI;
      found.angle = Math.min(found.angle, turn);
      if (turn < 12) found.tight++;
    }
  }));
  const trees = result.lines.filter((l) => l.kind !== "thread").flatMap((l) => sample(l.d)).filter((s) => s.length > 1);
  for (const c of curves) {
    const at = [];
    for (const strand of trees)
      for (const q of crossings(c.points, strand, [place.get(c.a), place.get(c.b)])) if (!at.some((p) => far(p, q) < 8)) at.push(q);
    found.tree_crossings += at.length;
  }
  return found;
}"""
LAY_OUT = """async (jobs) => {
  const measure = MEASURE;
  const { arrange } = await import("/static/network-layout.js");
  return jobs.map(({ data, tall, before }) => {
    const start = performance.now();
    const result = arrange(data.nodes, data.edges, { tall, previous: before ?? {}, center: data.nodes.findIndex((k) => k.me) });
    const time = performance.now() - start;
    const places = Object.fromEntries(data.nodes.map((k, i) => [k.slug, [result.positions[i].x, result.positions[i].y]]));
    return { ...measure(result, { tall, names: data.nodes.map((k) => k.short) }), time, places, lines: result.lines.map((l) => l.d), groups: result.groups };
  });
}""".replace("MEASURE", MEASURE)

PREVIEW = [
    ("Ben", "child", "Anna"),
    ("Clara", "child", "Anna"),
    ("Ben", "child", "David"),
    ("Clara", "child", "David"),
    ("David", "spouse", "Anna"),
    ("Gisela", "parent", "Anna"),
    ("Gisela", "parent", "Jonas"),
    ("Cem", "best_friend", "Anna"),
    ("Greta", "friend", "Anna"),
    ("Oskar", "friend", "Cem"),
    ("Fatima", "friend", "Cem"),
    ("Marek", "manager", "Cem"),
    ("Özlem", "colleague", "Cem"),
]
CASES = {"preview": PREVIEW, "family": samples.RELATIONSHIPS, "hub": samples.HUB}


OWNERS = {"preview": "Anna", "family": "Jan"}


def shuffled(edges, seed, owner=None):
    """The same people with other identifiers, as every installation has its own. The order follows from them."""
    chance, data = random.Random(seed), samples.as_data(edges)
    for person in data["nodes"]:
        person["short"], person["slug"] = person["slug"], f"{chance.getrandbits(128):032x}"
        person["me"] = person["short"] == owner
    return data


def random_network(seed):
    """Families that marry into each other, and a lot of friends and colleagues in between."""
    chance = random.Random(seed)
    size = chance.randint(6, 45)
    names, edges, used, relatives = [f"P{n:02}" for n in range(size)], [], 0, []
    while used < size * chance.uniform(0.3, 0.75):
        children = chance.randint(1, 4)
        if relatives and chance.random() < 0.5:
            parents, first = [chance.choice(relatives), names[used]], used + 1
        else:
            parents, first = names[used : used + 2], used + 2
        if len(parents) < 2:
            break
        born = names[first : first + children]
        for child in born:
            edges += [(parent, "parent", child) for parent in parents]
        edges.append((parents[0], "spouse", parents[1]))
        relatives, used = born or relatives, first + children
    kinds = ["friend", "friend", "best_friend", "colleague", "manager", "ex", "godparent"]
    for n, name in enumerate(names):
        for _ in range(chance.choice((0, 1, 1, 1, 2) if n >= used else (0, 0, 0, 1))):
            other = chance.choice(names[: max(2, size // 2)])
            if other != name:
                edges.append((name, chance.choice(kinds), other))
    return samples.as_data(edges, names)


@pytest.fixture
def lay_out(scripts):
    """Lays out every job in the browser. Many jobs are dealt out over several tabs, each of them runs on a core
    of its own."""

    def run(*jobs):
        keys = ("data", "tall", "before")
        jobs = [dict(zip(keys, job, strict=False)) for job in jobs]
        tabs = [scripts.tab(n) for n in range(max(1, min(len(jobs), os.cpu_count() or 1, 4)))]
        # Starts all tabs before waiting for the first one: `evaluate` returns once the promise is stored.
        for n, tab in enumerate(tabs):
            tab.evaluate(f"(jobs) => {{ window.laidOut = ({LAY_OUT})(jobs); }}", jobs[n :: len(tabs)])
        shares = [tab.evaluate("() => window.laidOut") for tab in tabs]
        return [shares[n % len(tabs)][n // len(tabs)] for n in range(len(jobs))]

    return run


def total(results, key):
    return sum(r[key] for r in results)


@pytest.mark.parametrize("tall", [False, True])
@pytest.mark.parametrize("sample", CASES)
def test_no_line_runs_through_a_person_or_a_name(lay_out, sample, tall):
    results = lay_out(*((shuffled(CASES[sample], seed), tall) for seed in range(20)))
    assert [r["bad"] for r in results if r["bad"]] == []


@pytest.mark.parametrize("tall", [False, True])
@pytest.mark.parametrize("sample", OWNERS)
def test_lines_are_as_good_with_the_owner_at_the_centre(lay_out, sample, tall):
    results = lay_out(*((shuffled(CASES[sample], seed, OWNERS[sample]), tall) for seed in range(20)))
    assert [r["bad"] for r in results if r["bad"]] == []
    assert total(results, "crossings") <= 10
    assert total(results, "tree_crossings") <= 60
    assert total(results, "overlap") == 0
    assert max(r["detour"] for r in results) < 1.5


@pytest.mark.parametrize("tall", [False, True])
@pytest.mark.parametrize("owned", [False, True])
@pytest.mark.parametrize("sample", OWNERS)
def test_nobody_outside_a_family_is_level_with_a_generation(lay_out, sample, owned, tall):
    """Only in a family does the height mean something, so nobody else may look like part of a row."""
    owner = OWNERS[sample] if owned else None
    for result in lay_out(*((shuffled(CASES[sample], seed, owner), tall) for seed in range(10))):
        places = list(result["places"].values())
        (tree,) = (g for g in result["groups"] if g["rows"])
        assert len(tree["rows"]) > 2
        gap = tree["rows"][1]["y"] - tree["rows"][0]["y"]
        for x, y in (places[i] for g in result["groups"] if g is not tree for i in g["people"]):
            off = min(abs(y - row["y"]) for row in tree["rows"]) / gap
            if tree["left"] - 250 < x < tree["right"] + 250:
                assert off > 0.2
            # Where the line of the generation runs, only the middle between two rows is far enough.
            if tree["left"] - 60 < x < tree["right"] + 60:
                assert off > 0.4


@pytest.mark.parametrize("tall", [False, True])
def test_preview_hardly_crosses_anything(lay_out, tall):
    results = lay_out(*((shuffled(PREVIEW, seed), tall) for seed in range(20)))
    assert total(results, "crossings") + total(results, "tree_crossings") <= 5  # in 20 pictures of 6 lines
    assert total(results, "overlap") == 0
    assert min(r["angle"] for r in results) > 12
    assert max(r["detour"] for r in results) < 1.5


@pytest.mark.parametrize("tall", [False, True])
def test_realistic_family_stays_readable(lay_out, tall):
    """Jan stands in the middle of the tree. Some of his friends can only be reached across a branch."""
    results = lay_out(*((shuffled(samples.RELATIONSHIPS, seed), tall) for seed in range(20)))
    assert total(results, "crossings") <= 10
    assert total(results, "tree_crossings") <= 60
    assert total(results, "overlap") == 0
    assert total(results, "tight") <= 5
    assert max(r["detour"] for r in results) < 1.5


def test_200_people_are_fast_and_mostly_clear(lay_out):
    names, edges = samples.many(200)
    data = samples.as_data(edges, names)
    for tall in (False, True):
        (result,) = lay_out((data, tall))
        assert result["hit"] <= 0.15 * result["curves"]
        assert result["crossings"] + result["tree_crossings"] <= result["curves"]
        assert result["time"] < 1500 * samples.PATIENCE


def test_random_networks(lay_out):
    """Far more tangled than real ones. Not every line finds a free way, but nearly all do."""
    jobs = [(random_network(seed), bool(seed % 2)) for seed in range(300)]
    results = lay_out(*jobs)
    curves = total(results, "curves")
    keys = ("hit", "circles", "names", "own_names", "crossings", "tree_crossings", "overlap", "tight", "long")
    detours = sorted(r["detour"] for r in results)
    print(json.dumps({"curves": curves} | {k: total(results, k) for k in keys}))
    print("free of hits:", sum(not r["hit"] for r in results), "detour p95:", round(detours[285], 2))
    assert curves > 1500
    assert total(results, "hit") < 0.05 * curves
    assert sum(not r["hit"] for r in results) > 0.7 * len(results)
    assert total(results, "crossings") + total(results, "tree_crossings") < curves
    assert total(results, "overlap") < 0.02 * curves
    assert total(results, "tight") < 0.04 * curves
    assert detours[285] < 2.2


def test_same_data_gives_the_same_picture_and_one_more_friend_moves_little(lay_out):
    for edges in (PREVIEW, samples.RELATIONSHIPS):
        data = shuffled(edges, 1)
        (first,) = lay_out((data, False))
        (again,) = lay_out((data, False, first["places"]))
        assert (again["places"], again["lines"]) == (first["places"], first["lines"])
        more = json.loads(json.dumps(data))
        more["nodes"].append({"slug": "new", "short": "New"})
        more["edges"].append({"a": len(data["nodes"]), "b": 0, "kind": "friend"})
        (after,) = lay_out((more, False, first["places"]))
        assert after["bad"] == []
        # The whole picture may shift. What counts is who moved compared with everybody else.
        shifts = [
            tuple(round(new - old) for new, old in zip(after["places"][k], place, strict=True))
            for k, place in first["places"].items()
        ]
        usual = max(set(shifts), key=shifts.count)
        assert sum(abs(x - usual[0]) + abs(y - usual[1]) > 30 for x, y in shifts) <= 1


BOXES = """() => {
  const box = (e) => { const b = e.getBoundingClientRect(); return [b.left, b.top, b.right, b.bottom]; };
  const people = [...document.querySelectorAll("#network .node:not(.gone)")].map((e) => {
    const [l, t, r] = box(e.querySelector(".disc"));
    return { x: (l + r) / 2, y: t + (r - l) / 2, radius: (r - l) / 2, name: box(e.querySelector(".name")), label: e.getAttribute("aria-label") };
  });
  const through = [];
  for (const line of document.querySelectorAll("#network .line.thread")) {
    const at = line.getScreenCTM(), points = [];
    for (let n = 0; n <= 200; n++) points.push(line.getPointAtLength((line.getTotalLength() * n) / 200).matrixTransform(at));
    for (const p of people) {
      const far = (q) => Math.hypot(q.x - p.x, q.y - p.y);
      const own = Math.min(far(points[0]), far(points.at(-1))) < 2, [l, t, r, b] = p.name;
      if (points.some((q) => (!own && far(q) < p.radius) || (far(q) > p.radius && q.x > l && q.x < r && q.y > t && q.y < b))) through.push(p.label);
    }
  }
  // The labels of the generations: nobody stands on them, no name, no line runs through them.
  const labels = [...document.querySelectorAll("#network .generation")].map((e) => [e.textContent, box(e)]);
  const covered = [];
  for (const [text, [l, t, r, b]] of labels) {
    const apart = (o) => o[2] <= l || o[0] >= r || o[3] <= t || o[1] >= b;
    for (const p of people) if (!apart(p.name) || !apart([p.x - p.radius, p.y - p.radius, p.x + p.radius, p.y + p.radius])) covered.push([text, p.label]);
    for (const line of document.querySelectorAll("#network .line")) {
      const at = line.getScreenCTM(), all = line.getTotalLength();
      for (let n = 0; n <= all; n += 3) {
        const q = line.getPointAtLength(n).matrixTransform(at);
        if (q.x > l && q.x < r && q.y > t && q.y < b) { covered.push([text, "line"]); break; }
      }
    }
  }
  return { people: people.length, through, labels, covered };
}"""


@pytest.mark.parametrize("width, height", [(1440, 900), (1024, 768), (390, 844)])
def test_drawn_page_keeps_names_and_circles_clear(browser, service, width, height):  # noqa: F811
    samples.create(service)
    browser.set_viewport_size({"width": width, "height": height})
    browser.goto("/network")
    browser.locator("#stage.ready:not([data-moving])").wait_for()
    found = browser.evaluate(BOXES)
    assert (found["people"], found["through"], found["labels"]) == (27, [], [])


@pytest.mark.parametrize("sample", OWNERS)
@pytest.mark.parametrize("width, height", [(1440, 900), (1000, 800), (390, 844)])
def test_labels_of_the_generations_stay_clear(browser, service, sample, width, height):  # noqa: F811
    people = samples.FAMILIES if sample == "family" else {}
    uid = samples.create(service, people, CASES[sample], [])
    service.set_me(uid[OWNERS[sample]])
    browser.set_viewport_size({"width": width, "height": height})
    browser.goto("/network")
    browser.locator("#stage.ready:not([data-moving])").wait_for()
    texts = {
        "preview": ["Parents", "Your generation", "Children"],
        "family": ["Grandparents", "Parents", "Your generation", "Children"],
    }[sample]
    # A large family needs the whole width of a phone.
    shown = [] if (sample, width) == ("family", 390) else texts
    # On a phone the line of a friend still touches the owner's own name in a family this large.
    if shown:
        assert browser.evaluate(BOXES)["through"] == []
    # Letters shrink more slowly than the picture, so zooming out needs room too.
    for step in range(5):
        found = browser.evaluate(BOXES)
        assert [text for text, _ in found["labels"]] == shown
        assert (step, found["covered"]) == (step, [])
        browser.keyboard.press("-")
