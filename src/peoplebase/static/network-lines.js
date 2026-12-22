// Where blocks of people stand and how the curves between them run. Pure calculation, no page:
// plain data in, plain data out, and the same data always gives the same picture.
//
// Both halves share one idea of a good line. It costs a lot to run through a person, something to
// cross or hug another line, and a little to bend. Placing looks for spots with cheap lines,
// routing then picks the cheapest shape for every line, given all the others.

const RADIUS = 27;
const CELL = 128; // Size of the squares in which people are looked up
const COST = {
  through: 1400, near: 30, role: 130, crossing: 110, tree: 130, hugging: 2.5, fan: 12, tight: 30, bend: 0.5, hook: 1.2, wiggle: 1.1, detour: 0.65,
};
const CLEAR = 7; // Air between a line and a person it has nothing to do with
const FAN = 24; // Degrees that lines leaving the same person should keep apart
const TIGHT = 15; // With less than that they look like one line

const round = (value) => Math.round(value * 10) / 10;
const mean = (values) => values.reduce((a, b) => a + b, 0) / values.length;
const radians = (degrees) => (degrees * Math.PI) / 180;

/**
 * How much room a person takes: circle, name below it, role below the name.
 * On a narrow screen the page zooms out and enlarges circles and letters, so they need more of it.
 */
function roomFor(name, tall) {
  const scale = tall ? 1.8 : 1.1, circle = tall ? 34 : 28;
  const half = Math.min(84, name ? name.length * 8.4 * scale + 8 : 84) / 2;
  const nameEnd = circle + 7 + 16 * scale + (tall ? 4 : 0); // On a phone letters grow further when zooming out.
  return { circle, half, nameEnd, roleHalf: tall ? 0 : 50, roleEnd: nameEnd + (tall ? 0 : 17) };
}

/** Everything lines have to mind: people, strokes of the family tree and the curves drawn so far. */
class Scene {
  constructor() {
    this.people = new Map();
    this.cells = new Map();
    this.strokes = []; // { x1, y1, x2, y2 }
    this.curves = new Set();
    this.curvesAt = new Map(); // id → the curves that start or end there
  }

  addCurve(curve) {
    this.curves.add(curve);
    for (const id of [curve.a, curve.b]) {
      if (!this.curvesAt.has(id)) this.curvesAt.set(id, new Set());
      this.curvesAt.get(id).add(curve);
    }
  }

  removeCurve(curve) {
    if (!this.curves.delete(curve)) return;
    this.curvesAt.get(curve.a).delete(curve);
    this.curvesAt.get(curve.b).delete(curve);
  }

  cellsOf({ x, y, room }) {
    const wide = Math.max(room.half, room.circle, room.roleHalf) + 16, keys = [];
    for (let cx = Math.floor((x - wide) / CELL); cx <= Math.floor((x + wide) / CELL); cx++)
      for (let cy = Math.floor((y - room.circle - 16) / CELL); cy <= Math.floor((y + room.roleEnd + 16) / CELL); cy++)
        keys.push(cx * 65536 + cy);
    return keys;
  }

  addPerson(id, x, y, room, directions) {
    const person = { id, x, y, room, directions };
    this.people.set(id, person);
    for (const key of this.cellsOf(person)) {
      if (!this.cells.has(key)) this.cells.set(key, []);
      this.cells.get(key).push(person);
    }
  }

  removePerson(id) {
    const person = this.people.get(id);
    for (const key of this.cellsOf(person)) this.cells.set(key, this.cells.get(key).filter((p) => p !== person));
    this.people.delete(id);
  }
}

/** A heading is in the way like a name, only without a circle. */
const addSign = (scene, id, { x, y, half, label = false }) =>
  scene.addPerson(id, x, y - 16, { circle: 0, half, nameEnd: 20, roleHalf: 0, roleEnd: 20, label }, []);

/** Polylines as single strokes { x1, y1, x2, y2 }. Overlapping pieces are merged, so that crossing them counts once. */
function strokesOf(polylines) {
  const strokes = [], merged = new Map();
  for (const line of polylines)
    for (let n = 1; n < line.length; n++) {
      const [[x1, y1], [x2, y2]] = [line[n - 1], line[n]];
      const flat = Math.abs(y1 - y2) < 0.05, steep = Math.abs(x1 - x2) < 0.05;
      if (flat && steep) continue;
      if (!flat && !steep) { strokes.push({ x1, y1, x2, y2 }); continue; }
      const key = flat ? `h${round(y1)}` : `v${round(x1)}`;
      if (!merged.has(key)) merged.set(key, { flat, at: flat ? y1 : x1, spans: [] });
      merged.get(key).spans.push(flat ? [Math.min(x1, x2), Math.max(x1, x2)] : [Math.min(y1, y2), Math.max(y1, y2)]);
    }
  for (const { flat, at, spans } of merged.values()) {
    spans.sort((a, b) => a[0] - b[0]);
    const joined = [];
    for (const [from, to] of spans) {
      if (joined.length && from <= joined.at(-1)[1] + 0.1) joined.at(-1)[1] = Math.max(joined.at(-1)[1], to);
      else joined.push([from, to]);
    }
    for (const [from, to] of joined)
      strokes.push(flat ? { x1: from, y1: at, x2: to, y2: at } : { x1: at, y1: from, x2: at, y2: to });
  }
  return strokes;
}

/** In which directions strokes leave a person standing at x, y. Curves keep away from them. */
function directionsAt(x, y, strokes) {
  const found = [], reach = RADIUS + 6;
  for (const s of strokes) {
    if (Math.max(s.x1, s.x2) < x - reach || Math.min(s.x1, s.x2) > x + reach) continue;
    if (Math.max(s.y1, s.y2) < y - reach || Math.min(s.y1, s.y2) > y + reach) continue;
    for (const [nx, ny, fx, fy] of [[s.x1, s.y1, s.x2, s.y2], [s.x2, s.y2, s.x1, s.y1]])
      if (Math.hypot(nx - x, ny - y) < reach && Math.hypot(fx - x, fy - y) > reach) found.push(Math.atan2(fy - ny, fx - nx));
  }
  return found;
}

const turnBetween = (p, q) => {
  const turn = Math.abs(p - q) % (2 * Math.PI);
  return (Math.min(turn, 2 * Math.PI - turn) * 180) / Math.PI;
};

/** A cubic curve that leaves `a` turned by `out` degrees and reaches `b` turned by `back`, seen from the straight line. */
function curveBetween(a, b, out, back, limit) {
  const length = Math.hypot(b.x - a.x, b.y - a.y) || 1, angle = Math.atan2(b.y - a.y, b.x - a.x);
  const reach = (turn) => length * (0.34 + Math.abs(turn) / 420);
  const c = [a.x + Math.cos(angle + radians(out)) * reach(out), a.y + Math.sin(angle + radians(out)) * reach(out)];
  const e = [b.x - Math.cos(angle - radians(back)) * reach(back), b.y - Math.sin(angle - radians(back)) * reach(back)];
  // A slight bow costs nothing. A straight line is fine too, an S is not what one wants.
  let shape = COST.bend * (Math.max(0, Math.abs(out) - 12) + Math.max(0, Math.abs(back) - 12));
  // Arriving from behind looks like a hook.
  shape += COST.hook * (Math.max(0, Math.abs(out) - 50) + Math.max(0, Math.abs(back) - 50));
  if (out * back < 0) shape += COST.wiggle * 2 * Math.min(Math.abs(out), Math.abs(back));
  if (!out && !back) shape += 3;
  // A curve is never shorter than the straight line, so its shape alone may already be too dear.
  if (shape >= limit) return null;
  const controls = [[a.x, a.y], c, e, [b.x, b.y]], points = cubicPoints(controls, length);
  const cost = COST.detour * (runLength(points) - length) + shape;
  return { pieces: [controls], points, cost, ...frame(points) };
}

/**
 * The way around somebody no single curve gets past: two curves that join smoothly in `via`,
 * a point at `share` of the straight line, moved sideways by `aside`.
 */
function curveAround(a, b, share, aside, tilt) {
  const length = Math.hypot(b.x - a.x, b.y - a.y) || 1, ux = (b.x - a.x) / length, uy = (b.y - a.y) / length;
  const via = [a.x + ux * share * length - uy * aside, a.y + uy * share * length + ux * aside];
  const angle = Math.atan2(uy, ux) + radians(tilt), first = Math.hypot(via[0] - a.x, via[1] - a.y), second = Math.hypot(b.x - via[0], b.y - via[1]);
  const dx = Math.cos(angle), dy = Math.sin(angle), pull = 0.4, lift = Math.sign(aside) * 0.18;
  const pieces = [
    [[a.x, a.y], [a.x + (via[0] - a.x) * pull - uy * lift * first, a.y + (via[1] - a.y) * pull + ux * lift * first], [via[0] - dx * first * pull, via[1] - dy * first * pull], via],
    [via, [via[0] + dx * second * pull, via[1] + dy * second * pull], [b.x + (via[0] - b.x) * pull - uy * lift * second, b.y + (via[1] - b.y) * pull + ux * lift * second], [b.x, b.y]],
  ];
  const points = [...cubicPoints(pieces[0], first), ...cubicPoints(pieces[1], second).slice(1)];
  return { pieces, points, cost: 40 + COST.detour * (runLength(points) - length) + COST.bend * Math.abs(tilt), ...frame(points) };
}
const WAYS_AROUND = [0.3, 0.5, 0.7].flatMap((share) => [50, -50, 85, -85, 125, -125, 175, -175, 240, -240].flatMap((aside) => [0, 25, -25].map((tilt) => [share, aside, tilt])));

function cubicPoints([p, c, e, q], length) {
  const steps = Math.min(150, Math.max(8, Math.ceil(length / 15))), points = [];
  for (let n = 0; n <= steps; n++) {
    const t = n / steps, u = 1 - t, w0 = u * u * u, w1 = 3 * u * u * t, w2 = 3 * u * t * t, w3 = t * t * t;
    points.push([w0 * p[0] + w1 * c[0] + w2 * e[0] + w3 * q[0], w0 * p[1] + w1 * c[1] + w2 * e[1] + w3 * q[1]]);
  }
  return points;
}

function runLength(points) {
  let run = 0;
  for (let n = 1; n < points.length; n++) { const dx = points[n][0] - points[n - 1][0], dy = points[n][1] - points[n - 1][1]; run += Math.sqrt(dx * dx + dy * dy); }
  return run;
}

function frame(points) {
  let left = Infinity, right = -Infinity, top = Infinity, bottom = -Infinity;
  for (const [x, y] of points) {
    if (x < left) left = x;
    if (x > right) right = x;
    if (y < top) top = y;
    if (y > bottom) bottom = y;
  }
  return { left, right, top, bottom, boxes: null };
}
/** The same for every few steps of the way, to pass over most of a long line at once. */
function boxesOf(points) {
  const boxes = [];
  for (let start = 0; start < points.length - 1; start += BOXED) {
    let l = Infinity, r = -Infinity, t = Infinity, b = -Infinity;
    for (let n = start; n <= start + BOXED && n < points.length; n++) {
      const [x, y] = points[n];
      if (x < l) l = x;
      if (x > r) r = x;
      if (y < t) t = y;
      if (y > b) b = y;
    }
    boxes.push(l, r, t, b);
  }
  return boxes;
}
const BOXED = 8;

// The shapes tried for a line, simple ones first. The short list serves while people are being placed.
const TURNS = [0, 12, 24, 36, 50, 65, 80, 100];
const effort = ([out, back]) => Math.abs(out) + Math.abs(back) + (out * back < 0 ? 4 * Math.min(Math.abs(out), Math.abs(back)) : 0);
const signed = TURNS.flatMap((t) => (t ? [t, -t] : [0]));
const ALL_SHAPES = signed.flatMap((out) => signed.map((back) => [out, back])).sort((p, q) => effort(p) - effort(q));
const FEW_SHAPES = [[0, 0], [12, 12], [-12, -12], [36, 36], [-36, -36], [60, 20], [-60, -20], [20, 60], [-20, -60], [60, 60], [-60, -60]];

const outside = (value, from, to) => Math.max(0, from - value, value - to);

const MORE_SHAPES = [...FEW_SHAPES, ...[[50, 0], [0, 50], [50, -24], [24, -50], [80, 24], [24, 80]].flatMap(([out, back]) => [[out, back], [-out, -back]])];

/** What running past people costs. */
function peopleCost(scene, curve, a, b, limit) {
  const worst = new Map();
  let cost = 0;
  for (const [x, y] of curve.points) {
    const nearby = scene.cells.get(Math.floor(x / CELL) * 65536 + Math.floor(y / CELL));
    if (nearby) for (const p of nearby) {
      const dx = Math.abs(x - p.x), dy = y - p.y, room = p.room, own = p.id === a || p.id === b;
      const toCenter = Math.sqrt(dx * dx + dy * dy);
      // Inside one's own circle nothing can be wrong.
      if (own && toCenter < room.circle) continue;
      const wide = Math.max(0, dx - room.half), high = outside(dy, room.circle, room.nameEnd), toName = wide || high ? Math.sqrt(wide * wide + high * high) : 0;
      const gap = own ? (toName ? toName + CLEAR - 2 : 0) : Math.min(toCenter - room.circle, toName);
      let here = 0;
      if (gap < CLEAR) here = COST.through * (gap < 3 ? 1 : 0.5);
      else if (gap < 2 * CLEAR && !own) here = COST.near;
      if (dx < room.roleHalf && dy > room.nameEnd && dy < room.roleEnd) here = Math.max(here, COST.role);
      if (!here) continue;
      const before = worst.get(p) ?? 0;
      if (here > before) { worst.set(p, here); cost += here - before; }
      if (here >= COST.through) cost += 12; // Straight across is worse than touching
    }
    if (cost > limit) return cost;
  }
  return cost;
}

const NARROW = 11; // Closer than this, two lines running the same way look like one

/**
 * What one stretch of another line costs `points`: `crossing` for every time they cross, more for running along it.
 * Nothing counts where `homely(x, y)` holds, close to people both lines belong to.
 */
function stretchCost(curve, from, to, x1, y1, x2, y2, crossing, homely, leaving) {
  const { points } = curve, boxes = (curve.boxes ??= boxesOf(points));
  const left = Math.min(x1, x2) - NARROW, right = Math.max(x1, x2) + NARROW, top = Math.min(y1, y2) - NARROW, bottom = Math.max(y1, y2) + NARROW;
  const lx = x2 - x1, ly = y2 - y1, square = lx * lx + ly * ly || 1, long = Math.sqrt(square);
  let cost = 0;
  for (let n = Math.max(1, from); n <= to; n++) {
    const box = ((n - 1) / BOXED | 0) * 4;
    if (boxes[box + 1] < left || boxes[box] > right || boxes[box + 3] < top || boxes[box + 2] > bottom) {
      n = (box / 4 + 1) * BOXED; // nothing in these steps comes near
      continue;
    }
    const p = points[n - 1], q = points[n], x = q[0], y = q[1];
    if ((x < left && p[0] < left) || (x > right && p[0] > right) || (y < top && p[1] < top) || (y > bottom && p[1] > bottom)) continue;
    const ax = x - p[0], ay = y - p[1], base = ax * ly - ay * lx;
    if (base) {
      const t = ((x1 - p[0]) * ly - (y1 - p[1]) * lx) / base, u = ((x1 - p[0]) * ay - (y1 - p[1]) * ax) / base;
      if (t >= 0 && t < 1 && u >= 0 && u < 1 && !homely(p[0] + t * ax, p[1] + t * ay)) cost += crossing;
    }
    const along = ((x - x1) * lx + (y - y1) * ly) / square;
    if (along < 0 || along >= 1 || Math.abs((x - x1) * ly - (y - y1) * lx) > NARROW * long) continue;
    const step = Math.hypot(ax, ay) || 1;
    // Only lines that run the same way can hide each other.
    if (Math.abs(ax * lx + ay * ly) > 0.85 * step * long && !leaving(x, y)) cost += COST.hugging * step;
  }
  return cost;
}

const within = (people, reach) => (x, y) => people.some((p) => (x - p.x) ** 2 + (y - p.y) ** 2 < reach * reach);
const isApart = (curve, left, right, top, bottom) => right < curve.left - NARROW || left > curve.right + NARROW
  || bottom < curve.top - NARROW || top > curve.bottom + NARROW;
const misses = (curve, s) => isApart(curve, Math.min(s.x1, s.x2), Math.max(s.x1, s.x2), Math.min(s.y1, s.y2), Math.max(s.y1, s.y2));

/** What crossing or hugging the family tree costs. */
function treeCost(scene, curve, a, b, limit) {
  const atHome = within([scene.people.get(a), scene.people.get(b)], RADIUS + 1), last = curve.points.length - 1;
  let cost = 0;
  for (const s of scene.strokes) {
    if (misses(curve, s)) continue;
    cost += stretchCost(curve, 1, last, s.x1, s.y1, s.x2, s.y2, COST.tree, atHome, atHome);
    if (cost > limit) break;
  }
  return cost;
}

/** What crossing or hugging one other curve costs. */
function pairCost(scene, curve, a, b, other, limit = Infinity) {
  if (isApart(curve, other.left, other.right, other.top, other.bottom)) return 0;
  const { points } = curve, shared = [a, b].filter((id) => id === other.a || id === other.b).map((id) => scene.people.get(id));
  // Two lines of the same person have no reason to cross at all.
  const crossing = COST.crossing * (shared.length ? 2 : 1), atShared = within(shared, RADIUS + 1), leaving = within(shared, 62);
  // Only the part that lies in the other line's frame can meet it.
  let from = 1, to = points.length - 1, cost = 0;
  const off = ([x, y]) => x < other.left - NARROW || x > other.right + NARROW || y < other.top - NARROW || y > other.bottom + NARROW;
  while (from < to && off(points[from - 1]) && off(points[from])) from++;
  while (to > from && off(points[to - 1]) && off(points[to])) to--;
  for (const s of other.stretches) {
    if (!misses(curve, s)) cost += stretchCost(curve, from, to, s.x1, s.y1, s.x2, s.y2, crossing, atShared, leaving);
    if (cost >= limit) break;
  }
  return cost;
}

/** A finished curve as a few straight stretches, enough to find out who comes near it. */
function stretchesOf(points) {
  const stretches = [];
  for (let n = 0; n < points.length - 1; n += 3) {
    const [x1, y1] = points[n], [x2, y2] = points[Math.min(n + 3, points.length - 1)];
    stretches.push({ x1, y1, x2, y2 });
  }
  return stretches;
}

/** The direction in which a curve leaves the circle of the person at its start or end. */
function leavingAngle(points, fromEnd) {
  const at = (n) => points[fromEnd ? points.length - 1 - n : n], [x, y] = at(0);
  let n = 1;
  while (n < points.length - 1 && Math.hypot(at(n)[0] - x, at(n)[1] - y) < RADIUS + 6) n++;
  return Math.atan2(at(n)[1] - y, at(n)[0] - x);
}

/** What it costs when lines leave a person almost in the same direction. */
function fanCost(scene, curve, a, b) {
  let cost = 0;
  for (const [id, end] of [[a, false], [b, true]]) {
    const angle = leavingAngle(curve.points, end);
    const apart = (other) => {
      const turn = turnBetween(angle, other);
      cost += COST.fan * Math.max(0, FAN - turn) + COST.tight * Math.max(0, TIGHT - turn);
    };
    scene.people.get(id).directions.forEach(apart);
    for (const other of scene.curvesAt.get(id) ?? []) if (other !== curve) {
      if (other.a === id) apart(other.leaves);
      if (other.b === id) apart(other.arrives);
    }
  }
  return cost;
}

/** Everything a curve costs. Stops counting beyond `limit`. */
function costOf(scene, curve, a, b, limit = Infinity) {
  let cost = curve.cost;
  if (cost < limit) cost += fanCost(scene, curve, a, b);
  if (cost < limit) cost += peopleCost(scene, curve, a, b, limit - cost);
  if (cost < limit) cost += treeCost(scene, curve, a, b, limit - cost);
  for (const other of scene.curves) {
    if (cost >= limit) break;
    if (other !== curve) cost += pairCost(scene, curve, a, b, other, limit - cost);
  }
  return cost;
}

/**
 * The cheapest curve from `a` to `b`, given everything in the scene.
 * `around` also tries ways around people, if every simple shape runs through somebody.
 * Without a curve cheaper than `limit` there is none: whoever only compares saves the work.
 */
function bestCurve(scene, a, b, shapes, around = false, limit = Infinity) {
  const from = scene.people.get(a), to = scene.people.get(b);
  let best = null, cheapest = limit;
  const consider = (curve) => {
    if (!curve) return;
    const cost = costOf(scene, curve, a, b, cheapest);
    if (cost < cheapest - 0.01) { best = curve; cheapest = cost; }
  };
  for (const [out, back] of shapes)
    // Bending alone may already cost more than the best so far.
    if (COST.bend * (Math.abs(out) + Math.abs(back) - 24) < cheapest) consider(curveBetween(from, to, out, back, cheapest));
  if (around && cheapest >= COST.through / 2) for (const way of WAYS_AROUND) consider(curveAround(from, to, ...way));
  if (!best) return null;
  Object.assign(best, { a, b, total: cheapest, stretches: stretchesOf(best.points), leaves: leavingAngle(best.points, false), arrives: leavingAngle(best.points, true) });
  return best;
}

const pathOf = (pieces) => `M${pieces[0][0].map(round).join(" ")}` + pieces.map((p) => `C${p.slice(1).flat().map(round).join(" ")}`).join("");

/**
 * Draws curves around people and, where possible, around other lines.
 * `points`: where people stand. `names`: their labels, which decide how much room they need.
 * `edges`: [a, b] as places in `points`. `obstacles`: polylines of the family tree. `used`: who is in the picture.
 * `signs`: headings as { x, y, half }, centred on x with their baseline at y. Returns one SVG path per edge.
 */
export function routeLines({ points, names = [], edges, obstacles = [], signs = [], used = points.map((_, i) => i), tall = false }) {
  const scene = new Scene();
  scene.strokes = strokesOf(obstacles);
  for (const i of used) {
    const { x, y } = points[i];
    scene.addPerson(i, x, y, roomFor(names[i], tall), directionsAt(x, y, scene.strokes));
  }
  signs.forEach((sign, n) => addSign(scene, `sign ${n}`, sign));
  const chord = ([a, b]) => Math.hypot(points[a].x - points[b].x, points[a].y - points[b].y);
  const order = edges.map((_, n) => n).sort((p, q) => chord(edges[p]) - chord(edges[q]) || p - q);
  const curves = [];
  // Every line gives way to the others in turn, until none of them finds a better way.
  for (let round_ = 0; round_ < 5; round_++) {
    let changed = false;
    for (const n of order) {
      const old = curves[n];
      scene.removeCurve(old);
      const curve = bestCurve(scene, ...edges[n], ALL_SHAPES, true);
      if (!old || pathOf(old.pieces) !== pathOf(curve.pieces)) changed = true;
      scene.addCurve((curves[n] = curve));
    }
    if (!changed) break;
  }
  untangle(scene, edges, curves);
  return curves.map((c) => pathOf(c.pieces));
}

/** Two curves that stay in each other's way are taken out together and drawn anew in the other order. */
function untangle(scene, edges, curves) {
  const place = (n, curve) => {
    scene.removeCurve(curves[n]);
    scene.addCurve((curves[n] = curve));
  };
  const route = (n) => place(n, bestCurve(scene, ...edges[n], ALL_SHAPES, true));
  const price = (...group) => group.reduce((sum, n) => sum + costOf(scene, curves[n], ...edges[n]), 0);
  for (let tries = 0, changed = true; changed && tries < 20;) {
    changed = false;
    for (let n = 0; n < curves.length; n++)
      for (let m = 0; m < curves.length; m++) {
        if (m === n || !pairCost(scene, curves[n], ...edges[n], curves[m]) || ++tries > 20) continue;
        const old = [curves[n], curves[m]], before = price(n, m);
        scene.removeCurve(curves[m]);
        route(n);
        route(m);
        route(n);
        if (price(n, m) < before - 1) changed = true;
        else [n, m].forEach((k, i) => place(k, old[i]));
      }
  }
}

// --- Places ---

/**
 * Puts blocks on free places, so that the lines between them can be short and clear.
 * `blocks`: { people: [{ id, x, y, name }], strokes: polylines, signs: headings, generations: { rows, left, right },
 * family, group, first }, coordinates within the block. Blocks without generations keep off the rows of the others.
 * `edges`: [id, id] of the lines between blocks. `rowHeight`: distance between two generations.
 * `previous(id)`: the place [x, y] in the last picture or undefined. Known blocks stay unless moving pays off clearly.
 * `center`: whose block comes first, so that everyone else gathers around it.
 * Returns a map from id to { x, y }.
 */
export function placeBlocks({ blocks, edges, rowHeight, tall = false, previous = () => undefined, center }) {
  const [stepX, stepY] = [51, rowHeight / 2], stretch = tall ? 0.45 : 1.5;
  const scene = new Scene(), home = new Map(), placed = new Set(), curveOf = new Map();
  const all = blocks.map((b) => {
    const strokes = strokesOf(b.strokes);
    const block = { ...b, strokes, dx: 0, dy: 0, edges: [] };
    block.people = b.people.map((p) => ({ ...p, room: roomFor(p.name, tall), directions: directionsAt(p.x, p.y, strokes) }));
    block.reach = frame(block.people.map((p) => [p.x, p.y]));
    for (const p of block.people) home.set(p.id, block);
    return block;
  });
  edges.forEach(([a, b], n) => {
    const edge = { n, a, b }, [p, q] = [home.get(a), home.get(b)];
    if (p === q) return;
    p.edges.push(edge);
    q.edges.push(edge);
  });
  const total = all.reduce((n, b) => n + b.people.length, 0), large = total > 80, shapes = large ? FEW_SHAPES : MORE_SHAPES;

  // Trees move on a grid of half rows. Everyone else may also stand a quarter higher or lower.
  const far = Math.ceil(Math.sqrt(total) * 3) + 12;
  const grid = (perRow) => {
    const offsets = [], step = (stepY * 2) / perRow, high = (far * perRow) / 2;
    for (let ix = -far; ix <= far; ix++)
      for (let iy = -high; iy <= high; iy++) offsets.push([ix * stepX, iy * step, Math.hypot((ix * stepX) / stretch, iy * step)]);
    return offsets.sort((a, b) => a[2] - b[2] || a[1] - b[1] || a[0] - b[0]);
  };
  const treeOffsets = grid(2), looseOffsets = grid(4);

  // Within the width of a tree only the middle between two rows is clear enough, beside it a quarter off will do.
  const LEVEL = { within: 0.45 * rowHeight, beside: 0.24 * rowHeight }, WITHIN = tall ? 130 : 95, BESIDE = 300;
  const isTree = (block) => !!block.generations?.rows, trees = all.filter(isTree), loose = all.filter((b) => !isTree(b));
  /** How far someone at x, y is from the middle between two generations, from 0 to 1 on a level with one. */
  function levelness(x, y) {
    let most = 0;
    for (const tree of trees) {
      if (!placed.has(tree) || outside(x - tree.dx, tree.generations.left, tree.generations.right) > BESIDE) continue;
      for (const row of tree.generations.rows) most = Math.max(most, 1 - (2 * Math.abs(row.y + tree.dy - y)) / rowHeight);
    }
    return most;
  }
  /** Would someone of `block`, moved by dx, dy, look like part of a generation of `tree`, moved by tx, ty? */
  const isLevel = (block, dx, dy, tree, tx, ty) => block.people.some((p) => {
    const x = p.x + block.dx + dx - tree.dx - tx, y = p.y + block.dy + dy - tree.dy - ty, { rows, left, right } = tree.generations;
    const away = outside(x, left, right), least = away < WITHIN ? LEVEL.within : away < BESIDE ? LEVEL.beside : 0;
    return rows.some((row) => Math.abs(row.y - y) < least);
  });
  /** Does a person stand on the name of a generation, or would they after zooming out, when letters are largest? */
  const covers = (x, y, label, lx, ly) => Math.abs(x - lx) < label.half + 50 && ly - 8 > y - 50 && ly - 8 < y + 95;

  // Two families stay clearly apart, sideways or in height. Otherwise one looks like part of the other's generations.
  const ROOM = { x: 390, y: 2 * rowHeight };
  /** What a tree covers with its people, the lines of its generations and their names. */
  const area = ({ generations: { rows, left, right, label }, dx: x, dy: y }, dx, dy) => ({
    left: x + dx + (label ? label.x - label.width : left), right: x + dx + right,
    top: y + dy + rows[0].y, bottom: y + dy + rows.at(-1).y,
  });
  const crowds = (a, b) => a.left - b.right < ROOM.x && b.left - a.right < ROOM.x && a.top - b.bottom < ROOM.y && b.top - a.bottom < ROOM.y;

  /** May everyone of `group` stand there, moved by dx, dy? */
  function isFree(group, dx, dy) {
    for (const block of group) {
      if (isTree(block)) {
        for (const other of loose) if (placed.has(other) && isLevel(other, 0, 0, block, dx, dy)) return false;
        for (const tree of trees) if (tree !== block && placed.has(tree) && crowds(area(block, dx, dy), area(tree, 0, 0))) return false;
      } else for (const tree of trees) if (placed.has(tree) && isLevel(block, dx, dy, tree, 0, 0)) return false;
      for (const sign of block.signs) {
        if (!sign.label) continue;
        const x = sign.x + block.dx + dx, y = sign.y + block.dy + dy;
        for (const p of scene.people.values()) if (home.has(p.id) && covers(p.x, p.y, sign, x, y)) return false;
      }
      for (const { x, y, id } of block.people) {
        const px = x + block.dx + dx, py = y + block.dy + dy;
        for (let cx = Math.floor((px - 150) / CELL); cx <= Math.floor((px + 150) / CELL); cx++)
          for (let cy = Math.floor((py - 195) / CELL); cy <= Math.floor((py + 195) / CELL); cy++)
            for (const p of scene.cells.get(cx * 65536 + cy) ?? []) {
              const other = home.get(p.id);
              if (p.room.label && covers(px, py, p.room, p.x, p.y + 16)) return false;
              if (!other || p.id === id) continue;
              const close = !block.family && !other.family && block.group === other.group;
              // The name of a family stands above it and needs more air.
              const air = (block.family && py > p.y) || (other.family && py < p.y) ? 195 : 155;
              if (Math.abs(px - p.x) < (close ? 100 : 150) && Math.abs(py - p.y) < (close ? 117 : air)) return false;
            }
        for (const s of scene.strokes)
          if (Math.max(s.x1, s.x2) > px - 60 && Math.min(s.x1, s.x2) < px + 60 && Math.max(s.y1, s.y2) > py - 46 && Math.min(s.y1, s.y2) < py + 74) return false;
      }
    }
    return true;
  }

  /** Puts a group down, moved by dx, dy. Takes nothing else into account. */
  function put(group, dx, dy) {
    for (const block of group) {
      block.dx += dx;
      block.dy += dy;
      for (const p of block.people) scene.addPerson(p.id, p.x + block.dx, p.y + block.dy, p.room, p.directions);
      block.laid = block.strokes.map((s) => ({ x1: s.x1 + block.dx, x2: s.x2 + block.dx, y1: s.y1 + block.dy, y2: s.y2 + block.dy }));
      if (block.laid.length) scene.strokes = scene.strokes.concat(block.laid);
      for (const sign of block.signs) addSign(scene, sign, { ...sign, x: sign.x + block.dx, y: sign.y + block.dy });
      placed.add(block);
    }
  }
  function lift(group) {
    for (const block of group) {
      for (const p of block.people) scene.removePerson(p.id);
      if (block.laid.length) scene.strokes = scene.strokes.filter((s) => !block.laid.includes(s));
      for (const sign of block.signs) scene.removePerson(sign);
      placed.delete(block);
    }
  }
  const ready = (group) => [...new Set(group.flatMap((b) => b.edges))].filter((e) => placed.has(home.get(e.a)) && placed.has(home.get(e.b)));

  /** What the lines of a group cost there, and what it does to lines that are already drawn. */
  function linesOf(group, dx, dy, limit) {
    const before = group.map((b) => [b, b.dx, b.dy]);
    put(group, dx, dy);
    let cost = 0;
    const drawn = [];
    for (const e of ready(group)) {
      if (cost > limit) break;
      const curve = bestCurve(scene, e.a, e.b, shapes, false, limit - cost + 1);
      if (!curve) { cost = Infinity; break; }
      cost += curve.total;
      scene.addCurve(curve);
      drawn.push(curve);
    }
    for (const curve of drawn) scene.removeCurve(curve);
    // Whoever steps onto a line pushes it aside.
    for (const curve of scene.curves) {
      if (cost > limit) break;
      for (const block of group) for (const p of block.people) {
        const x = p.x + block.dx, y = p.y + block.dy;
        if (curve.right < x - 50 || curve.left > x + 50 || curve.bottom < y - 40 || curve.top > y + 75) continue;
        if (curve.points.some(([cx, cy]) => Math.abs(cx - x) < p.room.half + CLEAR && cy > y - p.room.circle - CLEAR && cy < y + p.room.nameEnd)) cost += 260;
      }
    }
    lift(group);
    for (const [b, x, y] of before) Object.assign(b, { dx: x, dy: y });
    return cost;
  }

  function draw(group) {
    for (const e of ready(group)) {
      scene.removeCurve(curveOf.get(e.n));
      const curve = bestCurve(scene, e.a, e.b, shapes);
      curveOf.set(e.n, curve);
      scene.addCurve(curve);
    }
  }
  const erase = (group) => {
    for (const e of group.flatMap((b) => b.edges)) scene.removeCurve(curveOf.get(e.n));
  };

  /**
   * Whom of those present a block will be connected to, as [own id, their id]. If nobody directly,
   * then through up to two people who are still without a place: friends of two families bring them close.
   */
  function contacts(block) {
    const other = (e, b) => (home.get(e.a) === b ? e.b : e.a);
    const direct = block.edges.map((e) => [other(e, block) === e.b ? e.a : e.b, other(e, block)]);
    const found = direct.filter(([, j]) => placed.has(home.get(j)));
    if (found.length) return found;
    const seen = new Set([block]);
    let front = direct;
    for (let step = 0; step < 2 && !found.length; step++) {
      const next = [];
      for (const [i, j] of front) {
        const between = home.get(j);
        if (between.family || seen.has(between)) continue;
        seen.add(between);
        for (const e of between.edges) {
          const k = other(e, between);
          if (placed.has(home.get(k))) found.push([i, k]);
          else next.push([i, k]);
        }
      }
      front = next;
    }
    return found;
  }

  /** Looks for the best place of a group. `worth` tells what any other place would cost. */
  function search(group, tries) {
    const inside = new Set(group), lead = group[0];
    const anchors = group.flatMap(contacts).filter(([, j]) => !inside.has(home.get(j)));
    const own = new Map(group.flatMap((b) => b.people.map((p) => [p.id, { x: p.x + b.dx, y: p.y + b.dy }])));
    const at = (id) => scene.people.get(id);
    const aim = anchors.length
      ? { x: mean(anchors.map(([i, j]) => at(j).x - own.get(i).x)), y: mean(anchors.map(([i, j]) => at(j).y - own.get(i).y)) }
      : { x: -lead.dx, y: -lead.dy };
    const tree = isTree(lead), grain = tree ? stepY : stepY / 2;
    aim.y = Math.round((aim.y + lead.dy) / grain) * grain - lead.dy;
    // Who knows the same person in the same way stands together: all of Jan's colleagues.
    const alike = lead.family ? [] : [...placed].filter((b) => !b.family && b.group === lead.group && !inside.has(b)
      && b.edges.some((e) => anchors.some(([, k]) => k === e.a || k === e.b))).map((b) => ({ x: b.dx, y: b.dy }));
    const people = [...scene.people.values()];
    const { left, right, top, bottom } = frame(people.map((p) => [p.x, p.y]));
    const beyond = (value, from, to) => (people.length ? outside(value, from, to) : 0);
    const shape = tall ? 0.8 : 1.7;
    /** How large the picture gets with this block at x, y. It should fill the screen, not form a chain. */
    const sizeWith = (x, y) => Math.max(
      (Math.max(right, x + lead.reach.right) - Math.min(left, x + lead.reach.left)) / shape,
      Math.max(bottom, y + lead.reach.bottom) - Math.min(top, y + lead.reach.top),
    );
    const base = (dx, dy) => {
      const x = lead.dx + dx, y = lead.dy + dy, away = Math.hypot((dx - aim.x) / stretch, dy - aim.y);
      let cost = away + 0.45 * Math.hypot(x / stretch, y);
      // The picture should fit on the screen, so it rather grows where there is room.
      cost += tall ? (y < top ? 260 : 0) : 3 * beyond(y, top, bottom);
      if ((tall || lead.family) && people.length) cost += 2 * (sizeWith(x, y) - sizeWith(left - lead.reach.left, top - lead.reach.top));
      if (!tree) cost += 50 * levelness(x, y);
      // Several friends in a straight row would look like a generation of their own.
      if (!tree && trees.length) cost += 25 * loose.filter((b) => placed.has(b) && !inside.has(b) && Math.abs(b.dy - y) < 5 && Math.abs(b.dx - x) < BESIDE).length;
      if (lead.usual) cost += 2 * Math.hypot(x - lead.usual.dx, y - lead.usual.dy);
      if (alike.length) cost += 0.7 * Math.min(400, ...alike.map((p) => Math.hypot(p.x - x, p.y - y)));
      return cost;
    };
    const worth = (dx, dy, limit = Infinity) => {
      const cost = base(dx, dy);
      return cost > limit ? Infinity : cost + linesOf(group, dx, dy, limit - cost);
    };
    let best = null, tried = 0;
    // Whoever had a place looks around there first.
    const start = lead.usual ? { x: lead.usual.dx - lead.dx, y: lead.usual.dy - lead.dy } : aim;
    for (const [ox, oy, away] of tree ? treeOffsets : looseOffsets) {
      if (best && (tried > tries || away > best.cost)) break;
      const dx = start.x + ox, dy = start.y + oy;
      if (!isFree(group, dx, dy)) continue;
      tried++;
      const cost = worth(dx, dy, best?.cost);
      if (!best || cost < best.cost - 0.01) best = { cost, dx, dy };
    }
    return { best: best ?? { cost: 0, dx: (scene.people.size + 1) * 2000, dy: 0 }, worth };
  }

  // Blocks known from the last picture first, then the largest, then whoever knows most of those present.
  const open = [...all], known = (b) => b.people.some((p) => previous(p.id));
  const weight = (b) => (b.people.length > 3 ? 1000 * b.people.length : 0) + 10 * contacts(b).length + b.people.length + 0.1 * b.edges.length;
  while (open.length) {
    const weights = new Map(open.map((b) => [b, weight(b) + (known(b) ? 1e7 : 0) + (home.get(center) === b ? 1e9 : 0)]));
    open.sort((a, b) => weights.get(b) - weights.get(a) || a.first - b.first);
    const block = open.shift();
    let spot = null;
    const me = block.people.find((p) => previous(p.id));
    const partners = block.edges.map((e) => (home.get(e.a) === block ? e.b : e.a));
    const hold = me && [...partners, ...scene.people.keys()].find((j) => home.has(j) && scene.people.has(j) && previous(j));
    if (hold !== undefined) {
      const there = scene.people.get(hold), [ox, oy] = previous(hold), [x, y] = previous(me.id);
      block.usual = spot = { dx: there.x + x - ox - me.x, dy: there.y + y - oy - me.y };
      if (!isFree([block], spot.dx, spot.dy)) spot = null;
    }
    spot ??= search([block], large ? 50 : 280).best;
    put([block], spot.dx, spot.dy);
    draw([block]);
  }

  // Then everyone outside the families may move once more, alone or together with those who only know them.
  for (const block of all) {
    if (block.family || !block.edges.length) continue;
    const followers = [...new Set(block.edges.map((e) => home.get(home.get(e.a) === block ? e.b : e.a)))]
      .filter((b) => !b.family && b.edges.every((e) => [e.a, e.b].some((i) => home.get(i) === block)));
    for (const group of followers.length ? [[block, ...followers], [block]] : [[block]]) {
      // A group that knows nobody else gains nothing by moving as a whole.
      if (group.every((b) => b.edges.every((e) => group.includes(home.get(e.a)) && group.includes(home.get(e.b))))) continue;
      erase(group);
      lift(group);
      const { best, worth } = search(group, large ? 30 : 200);
      const now = worth(0, 0), gain = now - best.cost;
      const move = gain > (block.usual ? 250 : 8);
      put(group, move ? best.dx : 0, move ? best.dy : 0);
      draw(group);
    }
  }
  return new Map([...scene.people.values()].filter((p) => home.has(p.id)).map(({ id, x, y }) => [id, { x, y }]));
}
