// Who stands where in the network. Pure calculation without a page: the same data always gives the same picture.
//
// Families become family trees: one row per generation, couples side by side, siblings together.
// Everyone else finds a free place around them, as close as possible to the people they know.

export const R = 27; // Radius of a circle
const PAIR_GAP = 88, SIBLING_GAP = 102, OTHER_GAP = 128; // Gaps within a row
const ROW_GAP = { wide: 156, tall: 178 }; // Distance between generations, a phone has more room downwards

// `a is the kind of b`: how many generations older a is, and how reliable that is (small first).
const FAMILY = {
  parent: [1, 0], child: [-1, 0], spouse: [0, 1], partner: [0, 1], sibling: [0, 2],
  step_parent: [1, 3], step_child: [-1, 3], grandparent: [2, 4], grandchild: [-2, 4],
  aunt_uncle: [1, 5], niece_nephew: [-1, 5], cousin: [0, 6],
};
const WORK = ["colleague", "manager", "report", "mentor", "mentee"];
const LOVE = ["date", "lover", "in_love_with", "loved_by", "ex"];
const GODPARENTS = { godparent: 1, godchild: -1 };
export const groupOf = (kind) =>
  kind in FAMILY || kind in GODPARENTS ? 0 : WORK.includes(kind) ? 3 : LOVE.includes(kind) ? 2 : 1;

const mean = (numbers) => numbers.reduce((a, b) => a + b, 0) / numbers.length;
const sum = (numbers) => numbers.reduce((a, b) => a + b, 0);
const byNumber = (a, b) => a - b;
const rounded = (value) => Math.round(value * 10) / 10;

/** The side someone leans to, from -1 to 1. Depends only on the slug. */
function side(slug) {
  let h = 7;
  for (const z of String(slug)) h = (Math.imul(h, 31) + z.charCodeAt(0)) >>> 0;
  return ((Math.imul(h ^ (h >>> 15), 2654435761) >>> 0) / 2 ** 31) - 1;
}

/** Everything there is to know about kinship. People are numbered in a fixed order. */
function kinship(n, edges) {
  const emptySets = () => Array.from({ length: n }, () => new Set());
  const v = { parents: emptySets(), children: emptySets(), stepParents: emptySets(), partners: emptySets(), siblings: emptySets() };
  for (const { a, b, kind } of edges) {
    if (kind === "parent") { v.parents[b].add(a); v.children[a].add(b); }
    if (kind === "step_parent") v.stepParents[b].add(a);
    if (kind === "sibling") { v.siblings[a].add(b); v.siblings[b].add(a); }
    if (kind === "spouse" || kind === "partner") { v.partners[a].add(b); v.partners[b].add(a); }
  }
  const overlap = (x, y) => [...x].some((e) => y.has(e));
  // Parents through siblings count too: Jan's sister has the same grandparents as Jan.
  const allParents = (i) => new Set([...v.parents[i], ...[...v.siblings[i]].flatMap((g) => [...v.parents[g]])]);
  const areSiblings = (a, b) => v.siblings[a].has(b) || overlap(v.parents[a], v.parents[b]);
  const isAuntOrUncle = (a, b) =>
    [...allParents(b)].some((e) => e !== a && (areSiblings(e, a) || [...v.partners[a]].some((p) => areSiblings(e, p))));
  /** Does the family tree already show this relationship? Then it needs no line of its own. */
  v.isDerived = ({ a, b, kind }) => {
    if (kind === "sibling") return overlap(v.parents[a], v.parents[b]);
    if (kind === "grandparent") return [...allParents(b)].some((e) => v.parents[e].has(a));
    if (kind === "aunt_uncle") return isAuntOrUncle(a, b);
    if (kind === "cousin") return [...allParents(a)].some((e) => isAuntOrUncle(e, b));
    if (kind === "step_parent") return overlap(v.parents[b], v.partners[a]);
    return false;
  };
  return v;
}

/** Generations. If details contradict each other, the more reliable one counts and the other is ignored. */
function computeGenerations(n, edges) {
  const above = Array.from({ length: n }, (_, i) => i), height = Array(n).fill(0);
  const findRoot = (i) => {
    let h = 0;
    while (above[i] !== i) { h += height[i]; i = above[i]; }
    return [i, h];
  };
  const ordered = edges.filter((k) => k.kind in FAMILY)
    .sort((p, q) => FAMILY[p.kind][1] - FAMILY[q.kind][1] || p.a - q.a || p.b - q.b);
  for (const { a, b, kind } of ordered) {
    const [wa, ha] = findRoot(a), [wb, hb] = findRoot(b);
    if (wa === wb) continue;
    const [joined, root, h] = wa > wb ? [wa, wb, hb + FAMILY[kind][0] - ha] : [wb, wa, ha - FAMILY[kind][0] - hb];
    above[joined] = root;
    height[joined] = h;
  }
  return Array.from({ length: n }, (_, i) => findRoot(i));
}

/** Keeps the order and the minimum gaps, and stays as close as possible to the wishes. */
function lineUp(wishes, weights, gaps) {
  const stack = [];
  let offset = 0;
  const offsets = wishes.map((w, i) => {
    if (i) offset += gaps[i - 1];
    let block = { sum: (w - offset) * weights[i], weight: weights[i], count: 1 };
    while (stack.length && stack.at(-1).sum / stack.at(-1).weight > block.sum / block.weight) {
      const v = stack.pop();
      block = { sum: v.sum + block.sum, weight: v.weight + block.weight, count: v.count + block.count };
    }
    stack.push(block);
    return offset;
  });
  const values = stack.flatMap((b) => Array(b.count).fill(b.sum / b.weight));
  return values.map((w, i) => w + offsets[i]);
}

/** A family tree. Result: x for each person, plus the families (parents and the children they share). */
function familyTree(people, gen, edges, v, leaning, previous) {
  const inside = new Set(people);
  const bonds = new Map(people.map((i) => [i, []]));
  const bond = (a, b, weight) => { bonds.get(a).push([b, weight]); bonds.get(b).push([a, weight]); };

  const families = new Map();
  for (const child of people) {
    const parents = [...v.parents[child]].filter((e) => gen[e] === gen[child] + 1).sort(byNumber);
    if (!parents.length) continue;
    const name = parents.join();
    if (!families.has(name)) families.set(name, { parents, children: [] });
    families.get(name).children.push(child);
  }
  for (const k of edges)
    if (inside.has(k.a) && inside.has(k.b) && k.kind in FAMILY && k.kind !== "parent" && !v.isDerived(k))
      bond(k.a, k.b, k.kind === "sibling" ? 0.8 : 0.3);

  // Couples and parents of the same child stand side by side as a fixed unit.
  const beside = new Map(people.map((i) => [i, new Set([...v.partners[i]].filter((p) => gen[p] === gen[i]))]));
  for (const { parents } of families.values())
    for (const e of parents) for (const p of parents) if (e !== p) beside.get(e).add(p);
  const units = [], unitOf = new Map();
  for (const start of [...people].sort((a, b) => beside.get(a).size - beside.get(b).size || a - b)) {
    if (unitOf.has(start)) continue;
    const unit = { people: [], gen: gen[start] };
    const walk = (i) => {
      if (unitOf.has(i)) return;
      unitOf.set(i, unit);
      unit.people.push(i);
      for (const p of [...beside.get(i)].sort(byNumber)) walk(p);
    };
    walk(start);
    units.push(unit);
  }
  const family = [...families.values()];
  const asChild = new Map(people.map((i) => [i, family.filter((f) => f.children.includes(i))]));
  const asParent = new Map(people.map((i) => [i, family.filter((f) => f.parents.includes(i))]));
  const related = (e, f) => e.people.some((a) => f.people.some((b) =>
    asChild.get(a).some((x) => asChild.get(b).includes(x)) || bonds.get(a).some(([c]) => c === b)));
  const gapCache = new Map();
  const gapBetween = (e, f) => {
    if (!gapCache.has(e)) gapCache.set(e, new Map());
    const cached = gapCache.get(e);
    if (!cached.has(f)) cached.set(f, (related(e, f) ? SIBLING_GAP : OTHER_GAP) + ((e.people.length + f.people.length - 2) * PAIR_GAP) / 2);
    return cached.get(f);
  };

  const x = new Map();
  const place = (e, center) => e.people.forEach((i, n) => x.set(i, center + (n - (e.people.length - 1) / 2) * PAIR_GAP));
  const present = (i) => x.has(i);
  function align(rows, rounds, fresh = true) {
    if (fresh) {
      x.clear();
      for (const row of rows) {
        const gaps = row.slice(1).map((e, i) => gapBetween(row[i], e));
        let position = -sum(gaps) / 2;
        row.forEach((e, i) => { place(e, position); position += gaps[i] ?? 0; });
      }
    }
    for (let r = 0; r < rounds; r++)
      for (let z = 0; z < rows.length; z++) {
        const row = rows[r % 2 ? rows.length - 1 - z : z];
        const wishes = [], weights = [];
        for (const e of row) {
          let s = 0, g = 0;
          e.people.forEach((i, n) => {
            const ownOffset = (n - (e.people.length - 1) / 2) * PAIR_GAP;
            const pull = (target, weight) => { s += (target - ownOffset) * weight; g += weight; };
            for (const f of asChild.get(i)) {
              const parents = f.parents.filter(present);
              if (parents.length) pull(mean(parents.map((p) => x.get(p))), 1);
            }
            for (const f of asParent.get(i)) {
              const children = f.children.filter(present);
              // The middle of the parents should be above the middle of the children.
              if (children.length) pull(mean(children.map((k) => x.get(k))) + x.get(i) - mean(f.parents.filter(present).map((p) => x.get(p))), 1);
            }
            for (const [b, weight] of bonds.get(i)) if (present(b) && !e.people.includes(b)) pull(x.get(b), weight * 0.3);
          });
          const now = mean(e.people.map((i) => x.get(i)));
          wishes.push(g ? s / g : now);
          weights.push(g || 0.05);
        }
        const positions = lineUp(wishes, weights, row.slice(1).map((e, i) => gapBetween(row[i], e)));
        row.forEach((e, i) => place(e, positions[i]));
      }
  }
  let crossings = 0;
  function cost(rows) {
    align(rows, 5);
    let total = 0;
    crossings = 0;
    const strokes = new Map();
    for (const f of family) {
      const parents = f.parents.filter(present), children = f.children.filter(present);
      if (!parents.length || !children.length) continue;
      const above = mean(parents.map((p) => x.get(p)));
      const height = gen[f.children[0]];
      if (!strokes.has(height)) strokes.set(height, []);
      for (const k of children) {
        total += Math.abs(x.get(k) - above);
        strokes.get(height).push([above, x.get(k)]);
      }
    }
    for (const list of strokes.values())
      for (let i = 0; i < list.length; i++)
        for (let j = 0; j < i; j++)
          if ((list[i][0] - list[j][0]) * (list[i][1] - list[j][1]) < -1) crossings++;
    for (const [a, list] of bonds) if (present(a)) for (const [b, weight] of list) if (present(b) && a < b) total += Math.abs(x.get(a) - x.get(b)) * weight;
    // Mirror images would be equally good. Everyone pulls a little to their side so that nothing flips.
    for (const [i, position] of x) total += position * leaning(i) * 0.06;
    return total + 1500 * crossings;
  }

  // Insert the units one by one, each where it disturbs the least.
  const neighbors = new Map(units.map((e) => [e, new Set()]));
  for (const e of units)
    for (const i of e.people) {
      const others = [...asChild.get(i).flatMap((f) => [...f.parents, ...f.children]), ...asParent.get(i).flatMap((f) => f.children), ...bonds.get(i).map(([b]) => b)];
      for (const b of others) if (unitOf.get(b) !== e) neighbors.get(e).add(unitOf.get(b));
    }
  const heights = [...new Set(people.map((i) => gen[i]))].sort((a, b) => b - a);
  const rows = heights.map(() => []);
  const rank = new Map(units.map((e) => [e, Math.min(...e.people)]));
  const isLarge = people.length > 60;
  function insert(e) {
    const row = rows[heights.indexOf(e.gen)];
    let best = null, slots = row.length + 1, start = 0;
    if (isLarge && row.length > 6) {
      // With very many people, only try the places where the relatives are.
      const positions = [...neighbors.get(e)].filter((b) => present(b.people[0])).map((b) => x.get(b.people[0]));
      const target = positions.length ? mean(positions) : 0;
      start = Math.max(0, row.filter((u) => x.get(u.people[0]) < target).length - 2);
      slots = Math.min(row.length + 1, start + 5);
    }
    const forwards = e.people, backwards = [...e.people].reverse();
    for (const side of e.people.length > 1 ? [forwards, backwards] : [forwards])
      for (let slot = start; slot < slots; slot++) {
        e.people = side;
        row.splice(slot, 0, e);
        const value = cost(rows);
        row.splice(slot, 1);
        if (!best || value < best.value - 0.5) best = { value, slot, side };
      }
    e.people = [...best.side];
    row.splice(best.slot, 0, e);
    return best.value;
  }
  function build(first) {
    for (const row of rows) row.length = 0;
    x.clear();
    const remaining = new Set(units);
    const countPlaced = (e) => [...neighbors.get(e)].filter((b) => !remaining.has(b)).length;
    for (let e = first; e; e = [...remaining].sort((a, b) => countPlaced(b) - countPlaced(a) || rank.get(a) - rank.get(b))[0]) {
      remaining.delete(e);
      insert(e);
    }
  }
  // A branch is what falls off when a unit is taken out. Whole branches can be mirrored.
  const branches = [new Set(units)];
  for (const removed of isLarge ? [] : units) {
    const seen = new Set([removed]);
    for (const start of neighbors.get(removed)) {
      if (seen.has(start)) continue;
      const branch = new Set([start]);
      for (const e of branch) for (const f of neighbors.get(e)) if (f !== removed) branch.add(f);
      for (const e of branch) seen.add(e);
      branches.push(branch);
    }
  }
  const mirror = (branch) => {
    for (const row of rows) {
      const reversed = row.filter((e) => branch.has(e)).reverse();
      row.forEach((e, i) => { if (branch.has(e)) row[i] = reversed.shift(); });
    }
    for (const e of branch) e.people.reverse();
  };
  // Improving: take out every unit once more and insert it again, mirror every branch once.
  const snapshot = () => rows.map((r) => r.map((e) => [e, [...e.people]]));
  const revert = (saved) => saved.forEach((row, z) => { rows[z] = row.map(([e, order]) => Object.assign(e, { people: order })); });
  function improve() {
    let soFar = cost(rows);
    for (let round = 0; round < (isLarge ? 0 : 8); round++) {
      let value = soFar;
      for (const e of units) {
        const row = rows[heights.indexOf(e.gen)];
        row.splice(row.indexOf(e), 1);
        value = insert(e);
      }
      for (const branch of branches) {
        mirror(branch);
        const candidate = cost(rows);
        if (candidate < value - 0.01) value = candidate;
        else mirror(branch);
      }
      // If lines still cross, take out small branches completely and insert them again as a whole.
      cost(rows);
      for (const branch of crossings ? branches.filter((z) => z.size > 1 && z.size < 7) : []) {
        const saved = snapshot();
        for (const row of rows) row.splice(0, Infinity, ...row.filter((e) => !branch.has(e)));
        let candidate = value;
        for (const e of branch) candidate = insert(e);
        if (candidate < value - 0.01) value = candidate;
        else revert(saved);
      }
      if (value > soFar - 0.5) break;
      soFar = value;
    }
    return soFar;
  }
  let bestOverall = null;
  // If there was a picture before, its order stays and new people are added. It is only rearranged if
  // lines would cross that don't have to.
  const known = (e) => e.people.filter((i) => previous(i) !== undefined);
  if (units.some((e) => known(e).length)) {
    for (const row of rows) row.length = 0;
    x.clear();
    const position = new Map(units.map((e) => [e, known(e).length ? mean(known(e).map(previous)) : null]));
    for (const e of units.filter((e) => position.get(e) !== null).sort((a, b) => position.get(a) - position.get(b))) {
      const [left, right] = [e.people[0], e.people.at(-1)].map(previous);
      if (left > right) e.people = [...e.people].reverse();
      rows[heights.indexOf(e.gen)].push(e);
    }
    for (const e of units.filter((e) => position.get(e) === null)) insert(e);
    const value = cost(rows);
    // The head start almost makes up for one crossing.
    bestOverall = { value: value - 1200, crossings, old: true, rows: snapshot() };
  }
  // Otherwise search from several starting points and take the best result. That takes time, so it
  // only goes on as long as lines still cross.
  const starts = [...units].sort((a, b) => neighbors.get(b).size - neighbors.get(a).size || rank.get(a) - rank.get(b)).slice(0, isLarge ? 1 : 24);
  for (const [n, start] of starts.entries()) {
    if (bestOverall?.crossings === 0 && (n > 4 || bestOverall.old)) break;
    build(start);
    const value = improve();
    cost(rows);
    if (!bestOverall || value < bestOverall.value - 0.01) bestOverall = { value, crossings, rows: snapshot() };
  }
  revert(bestOverall.rows);
  align(rows, 80);
  const center = (Math.min(...x.values()) + Math.max(...x.values())) / 2;
  for (const i of people) x.set(i, x.get(i) - center);
  return { x, families: family };
}

/** Does someone at `p` stand on the straight line from `a` to `b`? */
function liesOn(p, a, b) {
  const lx = b.x - a.x, ly = b.y - a.y, t = ((p.x - a.x) * lx + (p.y - a.y) * ly) / (lx * lx + ly * ly || 1);
  return t > 0 && t < 1 && Math.hypot(a.x + t * lx - p.x, a.y + t * ly - p.y) < R + 8;
}

/** Puts blocks on free places one by one, as close as possible to the people they know. */
function distribute(blocks, edges, tall, row, previous) {
  const [gx, gy] = [51, row / 2];
  const stretch = tall ? 0.45 : 1.5;
  const positions = new Map(), blockOf = new Map();
  for (const b of blocks) for (const i of b.positions.keys()) blockOf.set(i, b);
  const cells = new Map();
  const cellKey = (x, y) => `${Math.floor(x / 200)},${Math.floor(y / 200)}`;
  const isFree = (block, dx, dy) => {
    for (const [i, o] of block.positions) {
      const px = o.x + dx, py = o.y + dy;
      for (let ix = -1; ix <= 1; ix++)
        for (let iy = -1; iy <= 1; iy++)
          for (const j of cells.get(cellKey(px + ix * 200, py + iy * 200)) ?? []) {
            const other = blockOf.get(j), p = positions.get(j);
            const tight = !block.family && !other.family && block.group === other.group;
            // The name of a family is above it, so that needs more room.
            const clearance = (block.family && py > p.y) || (other.family && py < p.y) ? 195 : 155;
            if (Math.abs(px - p.x) < (tight ? 100 : 150) && Math.abs(py - p.y) < (tight ? 117 : clearance)) return false;
          }
    }
    return true;
  };
  /** How often a line would pass through bystanders here: its own lines and those already drawn. */
  const grazed = (block, anchors, drawn, dx, dy) => {
    const here = [...block.positions].map(([i, o]) => [i, { x: o.x + dx, y: o.y + dy }]), own = new Map(here);
    let count = 0;
    for (const [i, j] of anchors) for (const [k, p] of positions) if (k !== j && liesOn(p, own.get(i), positions.get(j))) count++;
    for (const [a, b] of drawn) for (const [, p] of here) if (liesOn(p, a, b)) count++;
    return count;
  };
  const grid = [];
  const reach = Math.ceil(Math.sqrt(blocks.reduce((n, b) => n + b.positions.size, 0)) * 3) + 12;
  for (let ix = -reach; ix <= reach; ix++)
    for (let iy = -reach; iy <= reach; iy++) grid.push([ix * gx, iy * gy, Math.hypot((ix * gx) / stretch, iy * gy)]);
  grid.sort((a, b) => a[2] - b[2] || a[1] - b[1] || a[0] - b[0]);

  const links = new Map(blocks.map((b) => [b, []]));
  for (const { a, b } of edges) {
    if (blockOf.get(a) === blockOf.get(b)) continue;
    links.get(blockOf.get(a)).push([a, b]);
    links.get(blockOf.get(b)).push([b, a]);
  }
  const remaining = [...blocks];
  while (remaining.length) {
    const count = (b) => links.get(b).filter(([, j]) => positions.has(j)).length;
    const values = new Map(remaining.map((b) => [b, (b.positions.size > 3 ? 1000 * b.positions.size : 0) + 10 * count(b) + b.positions.size]));
    remaining.sort((a, b) => values.get(b) - values.get(a) || a.first - b.first);
    const block = remaining.shift();
    const anchors = links.get(block).filter(([, j]) => positions.has(j));
    const target = anchors.length
      ? { x: mean(anchors.map(([i, j]) => positions.get(j).x - block.positions.get(i).x)), y: mean(anchors.map(([i, j]) => positions.get(j).y - block.positions.get(i).y)) }
      : { x: 0, y: 0 };
    target.y = Math.round(target.y / gy) * gy;
    // People who know the same person in the same way stand together: Jan's colleagues, for example.
    const alike = block.family ? [] : [...positions.keys()].filter((i) => {
      const b = blockOf.get(i);
      return !b.family && b.group === block.group && links.get(b).some(([, j]) => anchors.some(([, k]) => k === j || k === i));
    }).map((i) => positions.get(i));
    // The whole network should fit on the screen, so it rather grows in the direction that is free.
    const ys = [...positions.values()].map((p) => p.y), xs = [...positions.values()].map((p) => p.x);
    const overshoot = (value, list) => (list.length ? Math.max(0, value - Math.max(...list), Math.min(...list) - value) : 0);
    const drawn = edges.filter((k) => positions.has(k.a) && positions.has(k.b) && blockOf.get(k.a) !== blockOf.get(k.b)).map((k) => [positions.get(k.a), positions.get(k.b)]);
    const score = (dx, dy, distance) => {
      let value = distance + 0.45 * Math.hypot(dx / stretch, dy);
      value += tall ? 1.5 * overshoot(dx, xs) + (dy < Math.min(...ys) ? 260 : 0) : 3 * overshoot(dy, ys);
      if (alike.length) value += 1.2 * Math.min(400, ...alike.map((p) => Math.hypot(p.x - dx, p.y - dy)));
      return value + 220 * grazed(block, anchors, drawn, dx, dy);
    };
    let best = null, tried = 0;
    for (const [rx, ry, distance] of grid) {
      if (best && (tried > 120 || distance > best.value)) break;
      const dx = target.x + rx, dy = target.y + ry;
      if (!isFree(block, dx, dy)) continue;
      tried++;
      const value = score(dx, dy, distance);
      if (!best || value < best.value - 0.01) best = { value, dx, dy };
    }
    // The place in the last picture, relative to someone already placed. It counts unless it is much worse.
    const reference = anchors.map(([, j]) => j).concat([...positions.keys()]).find((j) => previous(j)), self = block.first;
    if (reference !== undefined && previous(self)) {
      const dx = positions.get(reference).x + previous(self)[0] - previous(reference)[0] - block.positions.get(self).x, dy = positions.get(reference).y + previous(self)[1] - previous(reference)[1] - block.positions.get(self).y;
      if (isFree(block, dx, dy) && (!best || score(dx, dy, Math.hypot((dx - target.x) / stretch, dy - target.y)) < best.value + 250)) best = { dx, dy };
    }
    best ??= { dx: (positions.size + 1) * 2000, dy: 0 };
    for (const [i, o] of block.positions) {
      const p = { x: o.x + best.dx, y: o.y + best.dy };
      positions.set(i, p);
      const s = cellKey(p.x, p.y);
      cells.set(s, [...(cells.get(s) ?? []), i]);
    }
  }
  return positions;
}

/** A polyline with round corners. */
function polyline(points, r = 12) {
  let d = `M${rounded(points[0][0])} ${rounded(points[0][1])}`;
  for (let n = 1; n < points.length; n++) {
    const [x, y] = points[n], next = points[n + 1];
    if (!next) { d += `L${rounded(x)} ${rounded(y)}`; break; }
    const [vx, vy] = points[n - 1];
    const e = Math.min(r, Math.hypot(x - vx, y - vy) / 2, Math.hypot(next[0] - x, next[1] - y) / 2);
    const into = [x - Math.sign(x - vx) * e, y - Math.sign(y - vy) * e], outOf = [x + Math.sign(next[0] - x) * e, y + Math.sign(next[1] - y) * e];
    d += `L${into.map(rounded).join(" ")}Q${rounded(x)} ${rounded(y)} ${outOf.map(rounded).join(" ")}`;
  }
  return d;
}

export function arc(a, b, bend = 0.12) {
  const mx = (a.x + b.x) / 2 - (b.y - a.y) * bend, my = (a.y + b.y) / 2 + (b.x - a.x) * bend;
  return `M${rounded(a.x)} ${rounded(a.y)}Q${rounded(mx)} ${rounded(my)} ${rounded(b.x)} ${rounded(b.y)}`;
}

/**
 * The lines of the whole network: family trees as brackets, everything else as arcs.
 * `segments` says for every two people which part of them connects the two.
 */
function drawLines(positions, gen, edges, families, v) {
  const lines = [], segments = [], drawnPairs = new Set();
  const below = R + 30;
  const lanes = new Map();
  const brackets = [];
  for (const f of families) {
    const ps = f.parents.map((i) => ({ i, ...positions[i] })).sort((a, b) => a.x - b.x), ks = f.children.map((i) => ({ i, ...positions[i] })).sort((a, b) => a.x - b.x);
    const pair = ps.length === 2 && ps[1].x - ps[0].x < PAIR_GAP + 1;
    const roots = pair || ps.length === 1 ? [[mean(ps.map((p) => p.x)), ps[0].y + (pair ? 0 : below)]] : ps.map((p) => [p.x, p.y + below]);
    const xs = [...roots.map((w) => w[0]), ...ks.map((k) => k.x)];
    brackets.push({ roots, ks, ps, pair, l: Math.min(...xs), r: Math.max(...xs), y: ps[0].y });
    for (const e of f.parents) for (const k of f.children) drawnPairs.add(`${e}>${k}`);
  }
  brackets.sort((a, b) => a.y - b.y || a.l - b.l || a.r - b.r);
  for (const k of brackets) {
    const taken = lanes.get(k.y) ?? [];
    lanes.set(k.y, taken);
    let lane = taken.findIndex((end) => end < k.l - 14);
    if (lane < 0) lane = taken.length;
    taken[lane] = k.r;
    const yBus = k.y + below + 12 + Math.min(lane, 4) * 10;
    // If a child stands almost below the middle, the line goes straight down instead of making a small kink.
    const straight = k.roots.length === 1 && k.ks.find((child) => Math.abs(child.x - k.roots[0][0]) < (k.pair ? 12 : 24));
    const center = straight ? straight.x : k.roots[0][0];
    let d = k.pair ? polyline([[k.ps[0].x, k.y], [k.ps[1].x, k.y]]) : "";
    const sides = k.roots.map((w, n) => (n ? polyline([w, [w[0], yBus], [center, yBus]]) : ""));
    for (const child of k.ks) {
      const down = Math.abs(child.x - center) < 1 ? polyline([[center, k.roots[0][1]], [center, child.y - R]]) : polyline([[center, k.roots[0][1]], [center, yBus], [child.x, yBus], [child.x, child.y - R]]);
      d += down;
      k.ps.forEach((p, n) => {
        const fromParent = k.pair ? polyline([[p.x, k.y], [center, k.y]]) + down
          : n ? sides[n] + polyline(Math.abs(child.x - center) < 1 ? [[center, yBus], [center, child.y - R]] : [[center, yBus], [child.x, yBus], [child.x, child.y - R]]) : down;
        segments.push({ a: p.i, b: child.i, d: fromParent });
      });
    }
    d += sides.join("");
    lines.push({ d, group: 0, kind: "tree" });
  }
  for (const k of edges) {
    const a = positions[k.a], b = positions[k.b], group = groupOf(k.kind);
    if (v.isDerived(k) || drawnPairs.has(`${k.a}>${k.b}`)) continue;
    const sameRow = a.y === b.y && gen[k.a]?.[0] === gen[k.b]?.[0];
    let line;
    if (sameRow && (k.kind === "spouse" || k.kind === "partner") && Math.abs(a.x - b.x) < PAIR_GAP + 1)
      line = { d: polyline([[a.x, a.y], [b.x, b.y]]), group, kind: "pair" };
    else if (sameRow && k.kind === "sibling")
      line = { d: polyline([[a.x, a.y - R], [a.x, a.y - R - 16], [b.x, a.y - R - 16], [b.x, b.y - R]]), group, kind: "tree" };
    else {
      // If someone is in the way, the arc goes over them, upwards where there are no names.
      const blocked = a.y === b.y && positions.some((p) => p !== a && p !== b && liesOn(p, a, b));
      line = { d: blocked ? arc(a, b, (a.x > b.x ? 1 : -1) * Math.min(0.5, 100 / Math.abs(a.x - b.x))) : arc(a, b), group, kind: "thread" };
    }
    lines.push(line);
    segments.push({ a: k.a, b: k.b, d: line.d });
  }
  return { lines, segments };
}

/**
 * The whole network. `nodes` need a `slug`, `edges` need `a`, `b` (indexes) and `kind`.
 * `previous` maps slugs to their place [x, y] in the last picture, so that a new relationship doesn't upset it.
 * People without a relationship get `{x: 0, y: 0}` and belong to no group.
 */
export function arrange(nodes, edges, { tall = false, previous = {} } = {}) {
  // Calculated in the order of the slugs, so that a new name doesn't move anything.
  const order = nodes.map((_, i) => i).sort((a, b) => (nodes[a].slug < nodes[b].slug ? -1 : 1));
  const placeOf = [];
  order.forEach((i, n) => (placeOf[i] = n));
  const ks = edges.map((k) => ({ ...k, a: placeOf[k.a], b: placeOf[k.b] })).filter((k) => k.a !== k.b)
    .map((k) => (["child", "step_child", "grandchild", "niece_nephew"].includes(k.kind)
      ? { ...k, a: k.b, b: k.a, kind: { child: "parent", step_child: "step_parent", grandchild: "grandparent", niece_nephew: "aunt_uncle" }[k.kind] } : k))
    .sort((p, q) => p.a - q.a || p.b - q.b || (p.kind < q.kind ? -1 : 1));
  const n = nodes.length;
  const v = kinship(n, ks), levels = computeGenerations(n, ks), gen = levels.map(([, h]) => h);

  const involved = [...new Set(ks.flatMap((k) => [k.a, k.b]))].sort(byNumber);
  const clans = new Map();
  for (const i of involved) clans.set(levels[i][0], [...(clans.get(levels[i][0]) ?? []), i]);
  const old = (i) => previous[nodes[order[i]].slug];
  const blocks = [], families = [], row = tall ? ROW_GAP.tall : ROW_GAP.wide;
  for (const people of clans.values()) {
    const first = people[0];
    if (people.length === 1) {
      const count = [0, 0, 0, 0];
      for (const k of ks) if (k.a === first || k.b === first) count[groupOf(k.kind)]++;
      blocks.push({ positions: new Map([[first, { x: 0, y: 0 }]]), family: false, group: count.indexOf(Math.max(...count)), first });
      continue;
    }
    const tree = familyTree(people, gen, ks, v, (i) => side(nodes[order[i]].slug), (i) => old(i)?.[0]);
    const heights = people.map((i) => gen[i]), center = Math.round(Math.max(...heights) + Math.min(...heights)) / 2;
    blocks.push({ positions: new Map(people.map((i) => [i, { x: tree.x.get(i), y: (Math.ceil(center) - gen[i]) * row }])), family: true, group: 0, first });
    families.push(...tree.families);
  }
  const placed = distribute(blocks, ks, tall, row, old);
  const positions = Array.from({ length: n }, (_, i) => placed.get(i) ?? { x: 0, y: 0 });
  const xs = involved.map((i) => positions[i].x), ys = involved.map((i) => positions[i].y);
  const mx = involved.length ? (Math.min(...xs) + Math.max(...xs)) / 2 : 0, my = involved.length ? (Math.min(...ys) + Math.max(...ys)) / 2 : 0;
  for (const i of involved) positions[i] = { x: rounded(positions[i].x - mx), y: rounded(positions[i].y - my) };
  const { lines, segments } = drawLines(positions, levels, ks, families, v);
  return {
    positions: nodes.map((_, i) => positions[placeOf[i]]),
    lines,
    segments: segments.map((s) => ({ ...s, a: order[s.a], b: order[s.b] })),
    groups: blocks.map((b) => ({ group: b.group, family: b.family, people: [...b.positions.keys()].map((i) => order[i]) })),
  };
}

// --- One person and their surroundings ---

/** Who is connected to `i`: index, edge and the kind as seen from `i`. Family first. */
export function neighborsOf(i, edges) {
  const found = new Map();
  for (const k of edges) {
    if (k.a !== i && k.b !== i) continue;
    const other = k.a === i ? k.b : k.a;
    if (other === i) continue;
    const level = (FAMILY[k.kind]?.[0] ?? GODPARENTS[k.kind] ?? 0) * (k.a === i ? -1 : 1);
    const entry = found.get(other) ?? { i: other, edges: [], group: 9 };
    entry.edges.push(k);
    if (groupOf(k.kind) < entry.group) Object.assign(entry, { group: groupOf(k.kind), level, kind: k.kind });
    found.set(other, entry);
  }
  return [...found.values()];
}

/**
 * All connections of a person as a ring: older people above, younger ones below, partners on the right,
 * siblings on the left, friends and work at the sides. `aspect` is width by height of the free area.
 * The person stands at 0, 0.
 */
export function surroundings(center, edges, positions, aspect = 1) {
  const all = neighborsOf(center, edges).sort((p, q) => positions[p.i].x - positions[q.i].x || p.i - q.i);
  const family = (level) => all.filter((p) => p.group === 0 && p.level === level);
  const frame = (outer, inner) => {
    const half = Math.ceil(outer.length / 2);
    return [...outer.slice(0, half), ...inner, ...outer.slice(half)];
  };
  const plus = { i: null };
  const above = frame(family(1), family(2)), below = frame(family(-1), family(-2)).reverse();
  const isPair = (p) => p.kind === "spouse" || p.kind === "partner";
  const right = family(0).filter(isPair), left = family(0).filter((p) => !isPair(p));
  const rest = [1, 2, 3].flatMap((g) => all.filter((p) => p.group === g));
  // Make both sides equally long: friends go to the right first, work to the left.
  const total = right.length + left.length + rest.length + 1;
  let rightCount = Math.max(0, Math.min(rest.length, Math.ceil(total / 2) - right.length));
  // People who belong together stay on one side unless that makes it lopsided.
  const boundaries = rest.map((_, n) => n + 1).filter((n) => rest[n]?.group !== rest[n - 1].group).concat(0);
  const boundary = boundaries.sort((a, b) => Math.abs(a - rightCount) - Math.abs(b - rightCount))[0];
  if (Math.abs(boundary - rightCount) < 3) rightCount = boundary;
  right.push(...rest.slice(0, rightCount));
  left.unshift(...rest.slice(rightCount));
  (right.length < left.length ? right : left)[right.length < left.length ? "push" : "unshift"](plus);

  const row = [...above, ...right, ...below, ...left], n = row.length;
  const step = Math.min(360 / n, 60, 150 / Math.max(above.length, 1), 150 / Math.max(below.length, 1));
  const angles = new Map();
  above.forEach((p, i) => angles.set(p, -90 + (i - (above.length - 1) / 2) * step));
  below.forEach((p, i) => angles.set(p, 90 + (i - (below.length - 1) / 2) * step));
  // The sides are level with the person as long as there is room above and below.
  const from = -90 + (above.length * step) / 2, end = 90 - (below.length * step) / 2;
  const placeSide = (list, place) => {
    const spread = Math.min(end - from, Math.max(list.length * step, list.length > 1 ? (end - from) * 0.85 : 0));
    const start = Math.min(end - spread, Math.max(from, -spread / 2));
    list.forEach((p, i) => angles.set(p, place(start + ((i + 0.5) / list.length) * spread)));
  };
  placeSide(right, (w) => w);
  placeSide([...left].reverse(), (w) => 180 - w);

  const stretch = Math.sqrt(Math.min(1.6, Math.max(0.6, aspect)));
  const rings = n > 20 ? 2 : 1;
  for (let r = 152; ; r *= 1.03) {
    row.forEach((p, i) => {
      const w = (angles.get(p) * Math.PI) / 180, reach = r * (p.group === 0 && Math.abs(p.level) === 2 ? 1.05 : 1) + (i % rings) * 135;
      p.x = rounded(Math.cos(w) * reach * stretch);
      p.y = rounded((Math.sin(w) * reach) / stretch);
    });
    const tight = (p, q) => Math.abs(p.x - q.x) < 98 && Math.abs(p.y - q.y) < 108;
    const tooTight = row.some((p, i) => (Math.abs(p.x) < 112 && Math.abs(p.y) < 124) || row.some((q, j) => j < i && tight(p, q)));
    if (!tooTight || r > 4000) break;
  }
  return { places: row.filter((p) => p !== plus), plus: { x: plus.x, y: plus.y } };
}

/** The shortest path from one person to another, or null. */
export function findPath(edges, from, to) {
  const cameFrom = new Map([[from, null]]), queue = [from];
  while (queue.length && !cameFrom.has(to)) {
    const i = queue.shift();
    for (const { i: j } of neighborsOf(i, edges).sort((p, q) => p.group - q.group))
      if (!cameFrom.has(j)) { cameFrom.set(j, i); queue.push(j); }
  }
  if (!cameFrom.has(to)) return null;
  const path = [];
  for (let i = to; i !== null; i = cameFrom.get(i)) path.unshift(i);
  return path;
}

/** A path as a chain. Here too, older people stand higher than younger ones. */
export function chain(path, edges) {
  let y = 0;
  const positions = path.map((i, n) => {
    if (n) y += (neighborsOf(path[n - 1], edges).find((p) => p.i === i)?.level ?? 0) * -78;
    return { i, x: n * 138, y };
  });
  const mx = ((path.length - 1) * 138) / 2, my = (Math.min(...positions.map((o) => o.y)) + Math.max(...positions.map((o) => o.y))) / 2;
  return positions.map((o) => ({ i: o.i, x: o.x - mx, y: o.y - my }));
}
