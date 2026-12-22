// The network: drawing, moving, selecting, connecting. network-layout.js works out who stands where.
// All texts come from network.html or from NETWORK_TEXTS and SENTENCES in web.py.
import { R, COUPLES, arc, groupOf, chain, neighborsOf, surroundings, findPath } from "./network-layout.js";

const $ = (selector, in_ = document) => in_.querySelector(selector);
const NS = "http://www.w3.org/2000/svg";
const stage = $("#stage"), canvas = $("#network"), panel = $("#network-person"), pairCard = $("#network-pair");
const input = $("#network-search input"), results = $("#network-results");
const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
const narrow = matchMedia("(max-width: 900px)");
const clamp = (value, from, to) => Math.min(to, Math.max(from, value));

function el(name, attributes = {}, ...children) {
  const e = document.createElementNS(NS, name);
  for (const [k, w] of Object.entries(attributes)) e.setAttribute(k, w);
  e.append(...children);
  return e;
}
const text = (template, values = {}) => template.replace(/\{(\w+)\}/g, (_, name) => values[name]);

// --- Data ---

let data, layout; // what the server sends, and where everyone is in the whole network
let state = { kind: "all" }; // all | person (i) | choose (i) | pair (i, j)
let filter = null; // { circle }: who stays bright
// Lines that are switched off: the number of a group of relationships, "me" or "ended". Nobody moves for it.
const hidden = new Set();
let nodes = []; // per person: data, element and position (now, from, to)
let view = { x: 0, y: 0, s: 1 };

const labelOf = (kind, i) => {
  const { names } = data.kinds[kind];
  return names[data.nodes[i].gender] ?? names[""];
};
/** What others are to the person `i`. What is over only counts if there is nothing else. */
const roleOf = (edges, i) => {
  const current = edges.filter((k) => !k.ended);
  return [...new Set((current.length ? current : edges).map((k) => (k.a === i ? k.b_is : k.a_is)))].join(", ");
};
const sentence = (a, kind, b, custom, name = "short") =>
  text(data.kinds[kind].sentence, { a: data.nodes[a][name], b: data.nodes[b][name], relationship: custom || labelOf(kind, a) });

// The last picture is remembered so that a new relationship doesn't move everything. app.js removes it when
// somebody else signs in.
const storageKey = () => (narrow.matches ? "layout-3-narrow" : "layout-3-wide");
function savedLayout() {
  try { return JSON.parse(localStorage.getItem(storageKey())) ?? {}; } catch { return {}; }
}
// A marriage that is over is drawn like any other bond, not as a couple standing side by side.
const asDrawn = (k) => (k.ended && COUPLES.includes(k.kind) ? { ...k, kind: "ex" } : k);
/** A short fingerprint, so that no names have to be kept to see whether something changed. */
function fingerprint(value) {
  let h = 0xcbf29ce484222325n;
  for (const c of JSON.stringify(value)) h = BigInt.asUintN(64, (h ^ BigInt(c.codePointAt(0))) * 0x100000001b3n);
  return h.toString(36);
}
let wanted; // the data whose picture is being arranged
let arranging; // the promise of that picture
let abandon = () => {};

/**
 * Arranges `next` for the current screen and then takes over both, so that data and picture always fit.
 * A newer call abandons the older one, which then waits for the newer picture.
 */
function layOut(next = wanted) {
  wanted = next;
  abandon();
  return (arranging = arrangeOrRemember(next));
}

/**
 * Arranging takes seconds with a large address book, so the picture is kept until something it depends on
 * changes: who is there under which short name, their ties, the owner, the shape of the screen or the code.
 */
async function arrangeOrRemember(next) {
  const edges = next.edges.map(asDrawn), tall = narrow.matches, center = next.nodes.findIndex((k) => k.me);
  const key = fingerprint([next.version, tall, center, next.nodes.map((k) => [k.slug, k.short]), edges.map((k) => [k.a, k.b, k.kind, k.ended])]);
  const drawn = tall ? "drawn-narrow" : "drawn-wide";
  let kept = null;
  try { kept = JSON.parse(localStorage.getItem(drawn)); } catch { /* then it is computed */ }
  const remembered = kept?.key === key;
  const result = remembered ? kept.layout : await inWorker([next.nodes, edges, { tall, previous: savedLayout(), center }]);
  if (!result) return arranging; // abandoned
  [data, layout] = [next, result];
  stage.dataset.layout = remembered ? "remembered" : "computed";
  const places = data.nodes.map((k, i) => [k.slug, [layout.positions[i].x, layout.positions[i].y]]).filter((_, i) => isConnected(i));
  try {
    localStorage.setItem(storageKey(), JSON.stringify(Object.fromEntries(places)));
    localStorage.setItem(drawn, JSON.stringify({ key, layout }));
  } catch { /* then it isn't remembered */ }
}

/** What `arrange` returns, or null if abandoned. */
function inWorker(input) {
  return new Promise((resolve, reject) => {
    const worker = new Worker("/static/network-worker.js", { type: "module" });
    const done = () => { worker.terminate(); abandon = () => {}; };
    abandon = () => { done(); resolve(null); };
    worker.onmessage = (e) => { done(); resolve(e.data); };
    worker.onerror = (e) => { done(); reject(new Error(e.message || "The network couldn’t be arranged")); };
    worker.postMessage(input);
  });
}
/** The owner, who is in the picture even without any connection. */
const me = () => data.nodes.findIndex((k) => k.me);
const isConnected = (i) => data.nodes[i].me || data.edges.some((k) => k.a === i || k.b === i);

// --- What is switched off ---

/** Whether a tie between `a` and `b` is to be seen. */
const shown = ({ a, b, group, ended }) =>
  !hidden.has(String(group)) && !(ended && hidden.has("ended")) && !(hidden.has("me") && (a === me() || b === me()));
const shownEdges = () => data.edges.filter((k) => shown({ ...k, group: groupOf(asDrawn(k).kind) }));

/** The lines of the whole network. With something switched off, they are put together from single ties. */
function lines() {
  if (!hidden.size) return layout.lines;
  const ties = layout.segments.filter(shown), tree = ties.filter((s) => s.line === "tree");
  // One path for a family tree, so that the parts its lines share don't get darker.
  const trees = tree.length ? [{ d: [...new Set(tree.map((s) => s.d))].join(""), kind: "tree", group: 0 }] : [];
  return [...trees, ...ties.filter((s) => s.line !== "tree").map((s) => ({ d: s.d, kind: s.line, group: s.group }))];
}

// --- Drawing ---

const layer = el("g"), background = el("g", { class: "background" }), spokeLayer = el("g", { class: "spokes" }), people = el("g");
layer.append(background, spokeLayer, people);
canvas.append(layer);
let spokes = []; // lines that move with the people: { a, b, el, bend }
let familyNames = [], generationNames = [];

const measure = document.createElement("canvas").getContext("2d");
function shorten(name, width, font = "570 13px Inter, sans-serif") {
  measure.font = font;
  if (measure.measureText(name).width <= width) return name;
  let n = name.length - 1;
  while (n > 1 && measure.measureText(`${name.slice(0, n)}…`).width > width) n--;
  return `${name.slice(0, n).trimEnd()}…`;
}

function familyName(group) {
  const count = new Map();
  for (const i of group.people) {
    const name = data.nodes[i].last_name;
    if (name) count.set(name, (count.get(name) ?? 0) + 1);
  }
  const names = [...count].filter(([, n]) => n > 1).sort((a, b) => b[1] - a[1]).slice(0, 2).map(([name]) => name);
  if (group.people.length < 4 || !names.length) return "";
  return text(data.texts.family, { name: names.length > 1 ? text(data.texts.and, { a: names[0], b: names[1] }) : names[0] });
}

/** Every generation of a tree has a faint line. With the owner in the family it also says who stands there. */
function generationsIn({ rows, left, right, label }) {
  const lines = [];
  for (const { y, level } of rows ?? []) {
    const name = label && data.texts[`generation_${level}`];
    if (name) {
      const e = el("text", { class: "generation", x: label.x, y }, name);
      measure.font = "600 12px Inter, sans-serif";
      // At any zoom it stays within the room that the layout keeps free for it.
      generationNames.push({ e, most: label.width / measure.measureText(name).width });
    }
    lines.push(el("path", { class: "generation-line", d: `M${left - R - 14} ${y}H${right + R + 14}` }));
  }
  return lines;
}

/** The calm background of the whole network: generations, family names and lines. */
function drawBackground() {
  background.replaceChildren();
  familyNames = [];
  generationNames = [];
  const generationLines = layout.groups.flatMap(generationsIn);
  for (const group of layout.groups) {
    const name = group.family && familyName(group);
    if (!name) continue;
    const positions = group.people.map((i) => layout.positions[i]), top = Math.min(...positions.map((o) => o.y));
    const row = positions.filter((o) => o.y === top).map((o) => o.x);
    const label = el("text", { class: "family-name", x: (Math.min(...row) + Math.max(...row)) / 2, y: top - 62, tabindex: 0, role: "button" }, name);
    label.append(el("title", {}, text(data.texts.family_hint, { n: group.people.length })));
    // Pointing is enough with a mouse. A finger or the keyboard switches it on and off.
    label.addEventListener("pointermove", (e) => { if (e.pointerType === "mouse" && hovered?.group !== group) hoverFamily(group); });
    label.addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse") hover(null); });
    const toggle = () => (hovered?.group === group ? hover(null) : hoverFamily(group));
    label.addEventListener("click", (e) => { if (e.pointerType !== "mouse" && !dragged) toggle(); });
    label.addEventListener("keydown", (e) => {
      const ends = e.key === "Escape" && hovered?.group === group;
      if (!ends && e.key !== "Enter" && e.key !== " ") return;
      e.preventDefault();
      toggle();
    });
    label.addEventListener("blur", () => { if (hovered?.group === group) hover(null); });
    familyNames.push(label);
  }
  background.append(...generationLines, ...generationNames.map((g) => g.e), ...lines().map((l) => el("path", { d: l.d, class: `line ${l.kind} g${l.group}` })), ...familyNames);
}

function buildNodes() {
  const earlier = new Map(nodes.map((k) => [k.slug, k.now]));
  nodes = data.nodes.map((k, i) => {
    const caption = el("g", { class: "caption" }, el("text", { class: "name" }), el("text", { class: "role" }));
    const e = el("a", { href: k.path, class: `node ${k.color}${k.me ? " me" : ""}${k.archived ? " archived" : ""}`, tabindex: -1, draggable: "false" },
      el("circle", { r: R + 12, class: "hit-area" }), el("circle", { r: R + 5, class: "ring" }), el("circle", { r: R, class: "disc" }),
      el("text", { class: "initials", y: 1 }, k.initials));
    if (k.photo) e.append(el("image", { href: `${k.path}/photo`, x: -R, y: -R, width: 2 * R, height: 2 * R, preserveAspectRatio: "xMidYMid slice" }));
    e.append(caption);
    e.addEventListener("click", (ev) => {
      if (ev.metaKey || ev.ctrlKey || ev.shiftKey) return;
      ev.preventDefault();
      if (!dragged) pick(i);
    });
    // Only a mouse that moves counts, not a picture that shifts underneath it.
    e.addEventListener("pointermove", (ev) => {
      const position = `${ev.clientX},${ev.clientY}`, moved = mouse !== null && mouse !== position;
      mouse = position;
      if (ev.pointerType !== "mouse" || !moved) return;
      if (hovered?.i !== i) hover(i);
      if (carded !== i && !pointers.size) showCard(i);
    });
    const leave = () => { hover(null); hideCard(); };
    e.addEventListener("pointerleave", leave);
    e.addEventListener("pointerdown", hideCard);
    e.addEventListener("focus", () => { if (e.matches(":focus-visible")) { hover(i); showCard(i); } });
    e.addEventListener("blur", leave);
    return { ...k, i, e, caption, now: earlier.get(k.slug) ?? { ...layout.positions[i], k: 0.4, o: 0 }, role: "", width: 84 };
  });
  people.replaceChildren(...nodes.map((k) => k.e), plus);
}

const plus = el("g", { class: "plus", role: "button", tabindex: 0 },
  el("circle", { r: R + 12, class: "hit-area" }), el("circle", { r: R + 5, class: "ring" }), el("circle", { r: R, class: "disc" }), el("path", { d: "M-8 0H8M0 -8V8" }), el("g", { class: "caption" }, el("text", { class: "name" })));
const plusState = { now: { x: 0, y: 0, k: 0.4, o: 0 }, to: { x: 0, y: 0, k: 1, o: 0 } };
plus.addEventListener("click", () => dragged || choose(state.i));
plus.addEventListener("keydown", (e) => {
  if (e.key !== "Enter" && e.key !== " ") return;
  e.preventDefault();
  choose(state.i);
});

let size = 0;
const textScaleFor = (s) => clamp(0.86 / s, 1, 2.3), circleScaleFor = (s) => clamp(0.66 / s, 1, 1.35);
/** When zooming out, circles and text shrink more slowly than the network so that they stay readable. */
function updateLabels(force = false) {
  const textScale = textScaleFor(view.s), circle = circleScaleFor(view.s);
  if (!force && Math.abs(textScale - size) < 0.02) return;
  size = textScale;
  for (const k of nodes) {
    const [name, role] = k.caption.children, center = k.large ? 1.3 : 1;
    name.textContent = shorten(k.me ? data.texts.you : k.short, (k.width * center) / textScale);
    role.textContent = k.role && shorten(k.role, (k.width * 1.4) / textScale, "600 12px Inter, sans-serif");
    k.factor = circle;
    const gap = R * circle;
    const lineHeight = 16 * textScale;
    k.caption.setAttribute("transform", `translate(0 ${k.above ? -gap - 11 - (k.role ? lineHeight : 0) : gap + 6 + 12.5 * textScale}) scale(${textScale / center})`);
    role.setAttribute("y", 16);
  }
  for (const f of familyNames) f.setAttribute("font-size", 13 * textScale);
  for (const { e, most } of generationNames) e.setAttribute("font-size", 12 * Math.min(textScale, most));
  for (const part of plus.querySelectorAll(":scope > :not(.caption)")) part.setAttribute("transform", `scale(${circle})`);
  plus.lastChild.setAttribute("transform", `translate(0 ${R * circle + 6 + 12.5 * textScale}) scale(${textScale})`);
}

function paint() {
  layer.setAttribute("transform", `translate(${view.x} ${view.y}) scale(${view.s})`);
  updateLabels();
  for (const k of nodes) {
    const { x, y, k: g, o } = k.now;
    const gone = o < 0.02;
    if (gone !== k.gone) k.e.classList.toggle("gone", (k.gone = gone));
    if (gone) continue;
    k.e.setAttribute("transform", `translate(${x} ${y}) scale(${g})`);
    k.e.setAttribute("opacity", o);
    // Only the circle grows too, the text has its own scale.
    if (k.paintedScale !== k.factor) for (const part of k.e.querySelectorAll(":scope > :not(.caption)")) part.setAttribute("transform", `scale(${k.factor})`);
    k.paintedScale = k.factor;
  }
  const p = plusState.now;
  plus.setAttribute("transform", `translate(${p.x} ${p.y}) scale(${p.k})`);
  placeCard();
  plus.setAttribute("opacity", p.o);
  plus.classList.toggle("gone", p.o < 0.02);
  for (const s of spokes) if (s.a !== undefined) s.el.setAttribute("d", arc(nodes[s.a].now, s.b === null ? p : nodes[s.b].now, s.bend));
}

// --- Moving ---

let animation = 0;
const eased = (t) => 1 - (1 - t) ** 3.2;
function moveTo(target, instant = false) {
  cancelAnimationFrame(animation);
  const duration = instant || reducedMotion.matches ? 0 : 460;
  const parts = [...nodes, plusState];
  for (const k of parts) k.from = { ...k.now };
  // The view is guided by the middle of the area, otherwise the picture drifts while zooming.
  const f = freeArea(), mx = f.x + f.w / 2, my = f.y + f.h / 2;
  const center = (b) => ({ x: (mx - b.x) / b.s, y: (my - b.y) / b.s, s: b.s });
  const from = center(view), to = center(target);
  const start = performance.now();
  const step = (now) => {
    const t = duration ? clamp((now - start) / duration, 0, 1) : 1, w = eased(t);
    for (const k of parts) {
      for (const m of ["x", "y", "k"]) k.now[m] = k.from[m] + (k.to[m] - k.from[m]) * w;
      // People who leave are gone quickly. People who arrive appear on the way.
      const o = k.to.o < k.from.o ? Math.min(1, w * 1.8) : w;
      k.now.o = k.from.o + (k.to.o - k.from.o) * o;
    }
    const s = from.s * (to.s / from.s) ** w;
    view = { s, x: mx - (from.x + (to.x - from.x) * w) * s, y: my - (from.y + (to.y - from.y) * w) * s };
    paint();
    if (t < 1) animation = requestAnimationFrame(step);
    else stage.removeAttribute("data-moving");
  };
  stage.setAttribute("data-moving", "");
  step(start);
}

/** The room on the stage that header, footer and person view leave. */
function freeArea() {
  const b = stage.getBoundingClientRect();
  const header = $(".network-header").getBoundingClientRect(), footer = $("#network-footer").getBoundingClientRect();
  const top = header.bottom - b.top + 4;
  let width = b.width, bottom = footer.height ? b.bottom - footer.top + 4 : 12;
  if (!panel.hidden) {
    const r = panel.getBoundingClientRect();
    if (narrow.matches) bottom = Math.min(b.height * 0.62, panel.classList.contains("open") ? COLLAPSED_HEIGHT + 12 : b.bottom - r.top + 4);
    else width = r.left - b.left;
  }
  return { x: 0, y: top, w: width, h: Math.max(120, b.height - top - bottom) };
}
const COLLAPSED_HEIGHT = 196; // Height of the collapsed person view on a phone, same as in style.css

/** `even`: how far the shorter side of the owner is stretched towards the longer one, 1 puts them in the middle. */
function fitToView(positions, maxScale, even) {
  const owner = me(), whole = state.kind === "all" || state.kind === "choose";
  if (even === undefined && whole && owner >= 0) {
    // In the middle if possible, but not at the price of a tiny picture.
    const plain = fitToView(positions, maxScale, 0);
    return [1, 0.75, 0.5].map((share) => fitToView(positions, maxScale, share)).find((v) => v.s > 0.62 * plain.s) ?? plain;
  }
  const f = freeArea();
  if (!positions.length) return { x: f.x + f.w / 2, y: f.y + f.h / 2, s: 1 };
  const xs = positions.map((o) => o.x), ys = positions.map((o) => o.y);
  const labels = whole ? layout.groups.flatMap((g) => (g.label ? [g.label.x - g.label.width] : [])) : [];
  const [l, r] = balanced(Math.min(...xs.map((x) => x - 58), ...labels), Math.max(...xs) + 58, "x");
  let o, u, s = 1;
  function balanced(from, to, axis) {
    if (!even) return [from, to];
    const c = layout.positions[owner][axis], longer = Math.max(c - from, to - c) * even;
    return [Math.min(from, c - longer), Math.max(to, c + longer)];
  }
  // The text grows while zooming out and then needs more room above and below.
  for (let n = 0; n < 4; n++) {
    const circle = R * circleScaleFor(s), textScale = textScaleFor(s), person = state.kind === "person";
    o = Math.min(...ys) - (person ? circle + 12 + 30 * textScale : 66 + 14 * textScale);
    u = Math.max(...ys) + Math.max(person ? 0 : 78, circle + 12 + (person ? 30 : 16) * textScale);
    [o, u] = balanced(o, u, "y");
    s = clamp(Math.min(f.w / (r - l), f.h / (u - o)), 0.12, maxScale);
  }
  return { s, x: f.x + f.w / 2 - ((l + r) / 2) * s, y: f.y + f.h / 2 - ((o + u) / 2) * s };
}

// --- What is visible right now ---

function render(instant = false) {
  const { kind, i, j } = state;
  const center = i === undefined ? null : isConnected(i) ? layout.positions[i] : { x: 0, y: 0 };
  inView = [];
  spokes = [];
  for (const k of nodes) {
    const present = isConnected(k.i);
    Object.assign(k, { to: { ...layout.positions[k.i], k: present ? 1 : 0.4, o: 0 }, role: "", above: false, large: false, width: 84 });
    if (present && (kind === "all" || kind === "choose")) {
      k.to.o = 1;
      inView.push(k.to);
    }
    k.e.classList.toggle("active", k.i === i || k.i === j);
    k.e.classList.remove("bead");
  }
  plusState.to = { ...(center ?? { x: 0, y: 0 }), k: 0.4, o: 0 };

  if (kind === "choose" && !isConnected(i)) {
    // People without a connection stand below the others while choosing.
    const bottom = inView.length ? Math.max(...inView.map((o) => o.y)) + 170 : 0;
    nodes[i].to = { x: 0, y: bottom, k: 1, o: 1 };
    inView.push(nodes[i].to);
  }
  if (kind === "person") {
    const f = freeArea();
    const { places, plus: p } = surroundings(i, data.edges, layout.positions, f.w / f.h);
    Object.assign(nodes[i], { to: { ...center, k: 1.3, o: 1 }, large: true, width: 120 });
    const shown = new Set([i, ...places.map((q) => q.i)]);
    for (const place of places) {
      const position = { x: center.x + place.x, y: center.y + place.y, k: 1, o: 1 };
      const role = roleOf(place.edges, i);
      Object.assign(nodes[place.i], { to: position, role, width: 94, above: place.y < -60 });
      spokes.push({ a: i, b: place.i, bend: 0 });
      // Others this person knows hang next to them as small beads: this is where it goes on.
      const furtherOnes = neighborsOf(place.i, data.edges).filter((q) => !shown.has(q.i)).slice(0, 4);
      furtherOnes.forEach((q, n) => {
        shown.add(q.i);
        const w = (n - (furtherOnes.length - 1) / 2) * 0.42, side = place.x < -1 ? -1 : 1;
        nodes[q.i].to = { x: position.x + Math.cos(w) * 43 * side, y: position.y + Math.sin(w) * 43, k: 0.2, o: 1 };
        nodes[q.i].e.classList.add("bead");
      });
      inView.push(position);
    }
    plusState.to = { x: center.x + p.x, y: center.y + p.y, k: 1, o: 1 };
    spokes.push({ a: i, b: null, bend: 0 });
    inView.push(nodes[i].to, plusState.to);
  }
  if (kind === "pair") {
    const path = findPath(data.edges, i, j);
    const positions = path ? chain(path, data.edges) : [{ i, x: -90, y: 0 }, { i: j, x: 90, y: 0 }];
    positions.forEach((o, n) => {
      Object.assign(nodes[o.i], { to: { x: o.x, y: o.y, k: 1, o: 1 }, width: 124 });
      inView.push(nodes[o.i].to);
      if (n && path) spokes.push({ a: positions[n - 1].i, b: o.i, bend: 0 });
    });
    if (!path) spokes.push({ a: i, b: j, bend: 0, open: true });
  }
  for (const s of spokes) s.el = el("path", { class: s.b === null || s.open ? "open" : "" });
  spokeLayer.replaceChildren(...spokes.map((s) => s.el));
  const whole = kind === "all" || kind === "choose";
  background.classList.toggle("away", !whole);
  spokeLayer.classList.toggle("faint", whole);
  for (const k of nodes) k.e.setAttribute("aria-label", [k.name, k.role].filter(Boolean).join(", "));
  hideCard();
  highlight();
  updateLabels(true);
  moveTo(fitToView(inView, kind === "person" ? 1.3 : 1.2), instant);
  setTabStop(i ?? firstVisible());
}
let inView = [];
const isVisible = (k) => k.to.o > 0 && !k.e.classList.contains("bead");
const firstVisible = () => nodes.filter(isVisible).sort((a, b) => a.to.y - b.to.y || a.to.x - b.to.x)[0]?.i;
function setTabStop(i) {
  for (const k of nodes) k.e.setAttribute("tabindex", k.i === i ? 0 : -1);
}

/** Who stays bright: the filter or, when pointing with the mouse, one person and their connections. */
let hovered = null, mouse = null;
addEventListener("pointermove", (e) => (mouse = `${e.clientX},${e.clientY}`));
function highlight() {
  const whole = state.kind === "all" || state.kind === "choose";
  let bright = null;
  if (whole && filter && !hovered) bright = matching();
  if (whole && hovered) bright = new Set(hovered.group?.people ?? [hovered.i, ...hovered.neighbors.map((n) => n.i)]);
  for (const k of nodes) k.e.classList.toggle("dimmed", !!bright && !bright.has(k.i));
  background.classList.toggle("muted", whole && (!!hovered || !!filter));
  for (const e of document.querySelectorAll("#network-alone li a[data-person]:not([data-connect])"))
    e.classList.toggle("dimmed", !!filter && !hovered && !matching().has(nodeByPath(e.href)));
}
const matching = () => new Set(nodes.filter((k) => k.circles.includes(filter.circle)).map((k) => k.i));

const canHover = () => (state.kind === "all" || state.kind === "choose") && !pointers.size;
function hover(i) {
  if (!canHover() || (i === null && !hovered)) return;
  for (const k of nodes) k.role = "";
  spokes = [];
  hovered = i === null ? null : { i, neighbors: neighborsOf(i, shownEdges()) };
  for (const n of hovered?.neighbors ?? []) {
    nodes[n.i].role = roleOf(n.edges, i);
    // Only existing lines light up. People whose relation is only derived get their label.
    for (const s of layout.segments.filter(shown))
      if ((s.a === i && s.b === n.i) || (s.b === i && s.a === n.i)) spokes.push({ el: el("path", { d: s.d }) });
  }
  showHovered();
}
/** Everyone in a family and the lines of their tree. */
function hoverFamily(group) {
  if (!canHover()) return;
  for (const k of nodes) k.role = "";
  hovered = { group };
  const people = new Set(group.people), related = shownEdges().filter((k) => groupOf(k.kind) === 0);
  spokes = layout.segments.filter(shown)
    .filter((s) => people.has(s.a) && people.has(s.b) && related.some((k) => (k.a === s.a && k.b === s.b) || (k.a === s.b && k.b === s.a)))
    .map((s) => ({ el: el("path", { d: s.d }) }));
  showHovered();
}
function showHovered() {
  spokeLayer.replaceChildren(...spokes.map((s) => s.el));
  highlight();
  updateLabels(true);
  paint();
}

// --- The card of a person ---

const card = $("#network-card");
let carded = null; // whose card is open

const html = (tag, className, ...children) => {
  const e = Object.assign(document.createElement(tag), { className });
  e.append(...children);
  return e;
};
function showCard(i) {
  const k = nodes[i], owner = me();
  const mine = owner < 0 || owner === i ? [] : data.edges.filter((q) => (q.a === owner && q.b === i) || (q.b === owner && q.a === i));
  const relation = k.me ? data.texts.you : mine.length ? roleOf(mine, owner) : "";
  const face = html("span", `avatar l ${k.color}`, k.initials);
  face.setAttribute("aria-hidden", "true");
  if (k.photo) face.append(Object.assign(document.createElement("img"), { src: `${k.path}/photo`, alt: "" }));
  const about = html("div", "", html("strong", "", k.name));
  if (relation) about.append(html("p", "relation", relation));
  if (k.circles.length) about.append(html("ul", "", ...k.circles.map((c) => html("li", "", c))));
  card.replaceChildren(face, about);
  nodes[carded]?.e.removeAttribute("aria-describedby");
  carded = i;
  k.e.setAttribute("aria-describedby", card.id);
  card.hidden = false;
  placeCard();
}
function hideCard() {
  if (carded === null) return;
  nodes[carded]?.e.removeAttribute("aria-describedby");
  carded = null;
  card.hidden = true;
}
/** Beside the person, so that neither circle nor name is covered. Without room there, above or below. */
function placeCard() {
  if (carded === null) return;
  const frame = stage.getBoundingClientRect(), r = nodes[carded].e.getBoundingClientRect();
  // The person view covers a side of the picture, on a phone the bottom.
  const sheet = panel.hidden ? null : panel.getBoundingClientRect();
  const width = sheet && !narrow.matches ? sheet.left - frame.left : frame.width;
  const height = sheet && narrow.matches ? sheet.top - frame.top : frame.height;
  const w = card.offsetWidth, h = card.offsetHeight, gap = 10;
  const left = r.left - frame.left, right = r.right - frame.left, top = r.top - frame.top, bottom = r.bottom - frame.top;
  const within = (value, size, room) => clamp(value, 8, Math.max(8, room - size - 8));
  let x = right + gap, y = within((top + bottom - h) / 2, h, height);
  if (x + w > width - 8) x = left - gap - w;
  if (x < 8) {
    x = within((left + right - w) / 2, w, width);
    y = top - gap - h >= 8 ? top - gap - h : bottom + gap;
  }
  card.style.left = `${x}px`;
  card.style.top = `${y}px`;
}

// --- Selecting ---

function pick(i) {
  if (state.kind !== "choose") go({ kind: "person", i });
  else if (i !== state.i) go({ kind: "pair", i: state.i, j: i });
}
function urlFor({ kind, i, j }) {
  if (kind === "all") return "/network";
  return `/network?${new URLSearchParams({ person: nodes[i].slug, ...(kind === "pair" && { with: nodes[j].slug }) })}`;
}
let latestRun = 0;
async function go(next, { instant = false, pushHistory = true } = {}) {
  const thisRun = ++latestRun;
  hover(null);
  state = next;
  if (next.kind === "choose" && filter) setFilter(null);
  const { kind, i } = next;
  showList(false);
  clearSearch();
  if (kind !== "choose" && pushHistory) history.pushState(null, "", urlFor(next));
  if (kind !== "choose") rememberPerson(kind === "all" ? null : nodes[i].slug);
  document.body.classList.toggle("with-person", kind === "person" || kind === "pair");
  panel.classList.remove("open");
  updateGrip();
  $("#network-all").hidden = kind === "all" || kind === "choose";
  $("#network-question").hidden = kind !== "choose";
  $("#network-filter").hidden = kind !== "all";
  openSwitches(false);
  fitSwitches();
  $("#network-empty")?.toggleAttribute("hidden", kind !== "all");
  if (kind === "choose") $("#network-question span").textContent = text(data.texts.choose, { name: nodes[i].short });
  pairCard.hidden = kind !== "pair";
  $("#network-content").hidden = kind !== "person";
  panel.classList.toggle("pair", kind === "pair");
  // The movement comes first, the content follows as soon as it is there.
  panel.hidden = kind === "all" || kind === "choose";
  if (!panel.hidden) $("#network-alone")?.removeAttribute("open"); // it is out of sight now
  if (kind === "pair") showPair();
  render(instant);
  if (!instant) moveFocus();
  if (kind === "person") {
    $("#network-status").textContent = text(data.texts.connections, { name: nodes[i].name, n: neighborsOf(i, data.edges).length });
    if ($("#network-content #person")?.dataset.path !== nodes[i].path || next.fresh) {
      const content = await fetchPerson(nodes[i].path);
      if (thisRun !== latestRun) return;
      $("#network-content").innerHTML = content;
    }
    panel.scrollTo(0, 0);
  }
}
/** The keyboard lands where things go on, and never on something that has just disappeared. */
function moveFocus() {
  const { kind, i } = state;
  if (kind === "pair") $("h2", pairCard).focus({ preventScroll: true });
  else if (kind === "person") nodes[i].e.focus({ preventScroll: true });
  else if (kind === "all") canvas.querySelector('.node[tabindex="0"]')?.focus({ preventScroll: true });
}
function back() {
  if (!layout) return; // still loading
  if (state.kind === "all") return setFilter(null);
  const previous = state.i;
  if (state.kind !== "person") return go({ kind: "person", i: previous });
  go({ kind: "all" });
  if (!isConnected(previous)) return;
  setTabStop(previous);
  moveFocus();
}
function choose(i) {
  go({ kind: "choose", i });
  if (!narrow.matches) input.focus();
}

const nodeByPath = (href) => nodes.findIndex((k) => k.path === new URL(href, location).pathname);
stage.addEventListener("click", (e) => {
  const link = e.target.closest("a[data-person]");
  if (!link || e.metaKey || e.ctrlKey || e.shiftKey) return;
  const i = nodeByPath(link.href);
  if (i < 0) return;
  e.preventDefault();
  if ("connect" in link.dataset) connect(i);
  else pick(i);
});
/** The person with the form for a new relationship open. */
async function connect(i) {
  await go({ kind: "person", i, fresh: true });
  const details = $("#network-content .add-relationship");
  if (!details) return;
  details.open = true;
  $("select", details).focus();
}
panel.querySelector(".close").addEventListener("click", back);
$("#network-all").addEventListener("click", () => go({ kind: "all" }));
$("#network-question button").addEventListener("click", back);
const updateGrip = () => {
  const open = panel.classList.contains("open");
  $("#network-grip").setAttribute("aria-expanded", open);
  $("#network-grip span").textContent = open ? data.texts.less : data.texts.more;
};
$("#network-grip").addEventListener("click", () => {
  panel.classList.toggle("open");
  if (!panel.classList.contains("open")) panel.scrollTo(0, 0);
  updateGrip();
});

// --- Filter ---

function setFilter(next) {
  filter = next;
  const chip = $("#network-filter [data-circle]");
  chip.hidden = !next;
  chip.firstElementChild.textContent = next?.circle ?? "";
  fitSwitches();
  highlight();
}
function showSwitches() {
  const buttons = [...document.querySelectorAll("#network-filter [data-hide]")];
  for (const button of buttons) button.setAttribute("aria-pressed", !hidden.has(button.dataset.hide));
  // "Lines to me" and "Ended" only narrow down the kinds, without one they have nothing to do.
  const kinds = buttons.filter((b) => b.querySelector(".swatch"));
  const none = kinds.length > 0 && kinds.every((b) => hidden.has(b.dataset.hide));
  for (const button of buttons) button.disabled = none && !kinds.includes(button);
  $("#network-filter [data-show-all]").hidden = !none;
  const off = buttons.filter((b) => hidden.has(b.dataset.hide)).length;
  const [count, spoken] = $("#network-filter-toggle").querySelectorAll("span");
  count.textContent = off;
  count.hidden = !off;
  count.setAttribute("aria-hidden", "true");
  spoken.textContent = off ? ` ${text(data.texts.hidden, { n: off })}` : "";
}

/** The switches stand beside the search if they fit there, otherwise they are behind the button "Filter". */
function fitSwitches() {
  const filterBox = $("#network-filter"), list = $("#network-switches"), toggle = $("#network-filter-toggle");
  if (filterBox.hidden) return;
  const showAll = $("[data-show-all]", list), chip = $("[data-circle]", filterBox), wasHidden = showAll.hidden;
  filterBox.classList.remove("collapsed");
  showAll.hidden = false; // Room for it from the start, so that switching off doesn't fold the row away.
  const beside = stage.clientWidth - (narrow.matches ? 24 + 220 : 36 + $("#network-search").offsetWidth) - 10;
  const needed = list.scrollWidth + (chip.hidden ? 0 : chip.offsetWidth + 6);
  showAll.hidden = wasHidden;
  const collapsed = !!$("[data-hide]", list) && needed > beside;
  filterBox.classList.toggle("collapsed", collapsed);
  toggle.hidden = !collapsed;
  if (!collapsed) openSwitches(false);
}
function openSwitches(open) {
  $("#network-filter").classList.toggle("open", open);
  $("#network-filter-toggle").setAttribute("aria-expanded", open);
}
const switchesOpen = () => $("#network-filter").classList.contains("open");
document.addEventListener("pointerdown", (e) => {
  if (!$("#network-filter").contains(e.target)) openSwitches(false);
}, true);
$("#network-filter").addEventListener("focusout", (e) => {
  if (e.relatedTarget && !$("#network-filter").contains(e.relatedTarget)) openSwitches(false);
});
$("#network-filter").addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || !switchesOpen()) return;
  e.preventDefault();
  openSwitches(false);
  $("#network-filter-toggle").focus();
});
new ResizeObserver(() => fitSwitches()).observe(stage);
function redraw() {
  showSwitches();
  hover(null);
  drawBackground();
  updateLabels(true);
  highlight();
}
$("#network-filter").addEventListener("click", (e) => {
  const button = e.target.closest("button");
  if (!button) return;
  if (button.id === "network-filter-toggle") return openSwitches(!switchesOpen());
  const { hide, showAll } = button.dataset;
  if (showAll !== undefined) {
    hidden.clear();
    redraw();
    return $("#network-filter [data-hide]").focus(); // the button is gone
  }
  if (hide === undefined) return setFilter(null); // the circle
  if (!hidden.delete(hide)) hidden.add(hide);
  redraw();
});

// --- Searching ---

const simplified = (word) => word.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
let activeIndex = -1;
function clearSearch() {
  input.value = "";
  showResults();
}
function showResults() {
  const words = simplified(input.value).split(/\s+/).filter(Boolean);
  const matches = (name) => words.every((w) => simplified(name).split(/[\s-]+/).some((part) => part.startsWith(w)));
  const found = [];
  if (words.length) {
    // People with this first name come first.
    const isFirstName = (k) => simplified(k.name).startsWith(words[0]);
    for (const k of nodes.filter((k) => k.i !== state.i && matches(k.name)).sort((a, b) => isFirstName(b) - isFirstName(a)).slice(0, 7)) found.push({ name: k.name, color: k.color, avatar: k.initials, action: () => pick(k.i) });
    const circles = state.kind === "choose" ? [] : [...new Set(nodes.flatMap((k) => k.circles))].filter(matches);
    for (const circle of circles) found.push({ name: circle, kind: data.texts.circle, action: async () => { if (state.kind !== "all") await go({ kind: "all" }); clearSearch(); setFilter({ circle }); } });
  }
  activeIndex = found.length ? 0 : -1;
  results.replaceChildren(...found.map((t, n) => {
    const li = document.createElement("li");
    Object.assign(li, { id: `result${n}`, role: "option" });
    const avatar = Object.assign(document.createElement("span"), { className: t.avatar ? `avatar s ${t.color}` : "avatar s circle", textContent: t.avatar ?? "" });
    const name = Object.assign(document.createElement("strong"), { textContent: t.name });
    li.append(avatar, name);
    if (t.kind) li.append(Object.assign(document.createElement("small"), { textContent: t.kind }));
    li.addEventListener("pointerdown", (e) => e.preventDefault());
    li.addEventListener("click", t.action);
    return li;
  }));
  if (words.length && !found.length) results.append(Object.assign(document.createElement("li"), { className: "none", textContent: data.texts.nothing_found }));
  results.hidden = !words.length;
  input.setAttribute("aria-expanded", !!found.length);
  markActive();
}
function markActive() {
  results.querySelectorAll("[role=option]").forEach((li, n) => li.setAttribute("aria-selected", n === activeIndex));
  if (activeIndex < 0) input.removeAttribute("aria-activedescendant");
  else input.setAttribute("aria-activedescendant", `result${activeIndex}`);
}
input.addEventListener("input", showResults);
input.addEventListener("focus", showResults);
input.addEventListener("blur", () => (results.hidden = true));
input.addEventListener("keydown", (e) => {
  const count = results.querySelectorAll("[role=option]").length;
  if (["ArrowDown", "ArrowUp"].includes(e.key) && count) {
    e.preventDefault();
    activeIndex = (activeIndex + (e.key === "ArrowDown" ? 1 : count - 1)) % count;
    markActive();
  } else if (e.key === "Escape" && input.value) {
    e.preventDefault();
    e.stopPropagation();
    clearSearch();
  } else if (e.key === "Escape") input.blur();
});
$("#network-search").addEventListener("submit", (e) => {
  e.preventDefault();
  results.querySelectorAll("[role=option]")[activeIndex]?.click();
});

// --- Two people ---

function showPair() {
  const { i, j } = state, t = data.texts;
  const path = findPath(data.edges, i, j);
  $("h2", pairCard).textContent = text(t.and, { a: nodes[i].short, b: nodes[j].short });
  const between = (path ?? []).slice(1, -1).map((n) => nodes[n].short);
  const names = between.length > 1 ? text(t.and, { a: between.slice(0, -1).join(", "), b: between.at(-1) }) : between[0];
  $(".how", pairCard).textContent = !path ? t.not_connected : names ? text(t.through, { names }) : t.direct;
  const steps = (path ?? []).slice(1).map((b, n) => {
    const a = path[n], { edges } = neighborsOf(a, data.edges).find((p) => p.i === b);
    const say = (k) => {
      const words = sentence(a, k.a === a ? k.kind : data.kinds[k.kind].inverse, b, k.custom_label);
      return `${[(k.ended && !k.custom_label && data.kinds[k.kind].together) || words, k.period].filter(Boolean).join(", ")}.`; // not "is married" when it's over
    };
    const step = document.createElement("li");
    step.append(edges.filter((k) => !k.ended).map(say).join(" "));
    for (const k of edges) if (k.ended) step.append(Object.assign(document.createElement("small"), { textContent: text(t.earlier, { text: say(k) }) }));
    return step;
  });
  $("ol", pairCard).replaceChildren(...steps);
  $("ol", pairCard).hidden = !steps.length;

  const form = $("form", pairCard);
  form.action = `${nodes[j].path}/relationships`;
  form.elements.person.value = nodes[i].uid;
  // Every option is a whole sentence with both names, so nobody can mix up the direction.
  form.elements.kind.replaceChildren(form.elements.kind.options[0], ...data.groups.map((g) => {
    const group = Object.assign(document.createElement("optgroup"), { label: g.title });
    group.append(...g.kinds.map((kind) => new Option(sentence(i, kind, j), kind)));
    return group;
  }));
  for (const field of ["kind", "since", "until", "custom_label"]) form.elements[field].value = "";
  $(".error", form)?.remove();
  showInverse();
}
function showInverse() {
  const kind = $("form", pairCard).elements.kind.value, inverse = kind && data.kinds[kind].inverse;
  const inverseSentence = kind && inverse !== kind ? sentence(state.j, inverse, state.i) : "";
  $(".inverse", pairCard).textContent = inverseSentence && inverseSentence !== sentence(state.i, kind, state.j) ? `${inverseSentence}.` : "";
}
$("form", pairCard).elements.kind.addEventListener("change", showInverse);

// Change relationships, here and in the person view, without leaving the network.
panel.addEventListener("submit", async (e) => {
  const form = e.target.closest('form[action*="/relationships"], form[action$="/no-relationship"]');
  if (!form || !layout) return;
  e.preventDefault();
  const i = state.i, button = $("button:not([type=button])", form);
  $(".error", form)?.remove();
  button.disabled = true;
  try {
    const response = await fetch(form.action, { method: "POST", body: new URLSearchParams(new FormData(form, e.submitter)), headers: { "X-Fragment": "person" } });
    if (new URL(response.url).pathname.startsWith("/login")) return location.reload();
    if (!response.ok) throw new Error(await response.text());
    const slug = nodes[i].slug;
    await reload();
    await go({ kind: "person", i: nodes.findIndex((k) => k.slug === slug), fresh: true }, { pushHistory: state.kind === "pair" });
  } catch (error) {
    const message = Object.assign(document.createElement("p"), { className: "error", textContent: error instanceof TypeError ? data.texts.no_connection : error.message });
    message.setAttribute("role", "alert");
    form.append(message);
  } finally {
    button.disabled = false;
  }
});
async function reload() {
  const page = new DOMParser().parseFromString(await fetchPage("/network"), "text/html");
  await layOut(JSON.parse($("#network-data", page).textContent));
  for (const part of ["#network-list", "#network-filter", "#network-alone", "#network-empty"]) {
    const [old, next] = [$(part), $(part, page)];
    if (old && next) old.replaceChildren(...next.childNodes);
    else if (old) old.remove();
    else if (next) $(part === "#network-alone" ? "#network-footer" : "#stage").append(next);
  }
  filter = null;
  showSwitches();
  buildNodes();
  drawBackground();
}

// --- Panning and zooming ---

function zoomBy(factor, x, y) {
  cancelAnimationFrame(animation);
  const s = clamp(view.s * factor, 0.12, 3);
  view = { s, x: x - ((x - view.x) * s) / view.s, y: y - ((y - view.y) * s) / view.s };
  paint();
}
canvas.addEventListener("wheel", (e) => {
  e.preventDefault();
  const { left, top } = canvas.getBoundingClientRect();
  zoomBy(Math.exp(-e.deltaY * (e.ctrlKey ? 0.008 : 0.0015)), e.clientX - left, e.clientY - top);
}, { passive: false });

const pointers = new Map();
let dragged = false;
canvas.addEventListener("pointerdown", (e) => {
  if (!pointers.size) dragged = false;
  pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
});
addEventListener("pointermove", (e) => {
  const old = pointers.get(e.pointerId);
  if (!old) return;
  const next = { x: e.clientX, y: e.clientY };
  if (!dragged && Math.hypot(next.x - old.x, next.y - old.y) < 5) return;
  if (!dragged) cancelAnimationFrame(animation);
  dragged = true;
  const other = [...pointers].find(([id]) => id !== e.pointerId)?.[1];
  const { left, top } = canvas.getBoundingClientRect();
  if (other) {
    const factor = Math.hypot(next.x - other.x, next.y - other.y) / Math.max(1, Math.hypot(old.x - other.x, old.y - other.y));
    zoomBy(factor, (next.x + other.x) / 2 - left, (next.y + other.y) / 2 - top);
  } else {
    view = { ...view, x: view.x + next.x - old.x, y: view.y + next.y - old.y };
    paint();
  }
  pointers.set(e.pointerId, next);
});
for (const type of ["pointerup", "pointercancel"]) addEventListener(type, (e) => pointers.delete(e.pointerId));
canvas.addEventListener("dragstart", (e) => e.preventDefault());

function zoomStep(factor) {
  const f = freeArea();
  if (factor) zoomBy(factor, f.x + f.w / 2, f.y + f.h / 2);
  else moveTo(fitToView(inView, 1.2));
}
for (const button of document.querySelectorAll("[data-zoom]")) button.addEventListener("click", () => zoomStep(+button.dataset.zoom));

// --- Keyboard and list ---

const DIRECTIONS = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
canvas.addEventListener("keydown", (e) => {
  const direction = DIRECTIONS[e.key], here = nodes.find((k) => k.e === document.activeElement) ?? (document.activeElement === plus && plusState);
  if (!direction || !here) return;
  e.preventDefault();
  let best = null;
  for (const k of [...nodes.filter(isVisible), ...(plusState.to.o ? [plusState] : [])]) {
    const dx = k.to.x - here.to.x, dy = k.to.y - here.to.y;
    const ahead = dx * direction[0] + dy * direction[1], across = Math.abs(dx * direction[1]) + Math.abs(dy * direction[0]);
    if (ahead < 5 || across > ahead * 3) continue;
    const value = ahead + across * 2;
    if (!best || value < best.value) best = { value, k };
  }
  if (!best) return;
  (best.k.e ?? plus).focus({ preventScroll: true });
  if (best.k.e) setTabStop(best.k.i);
  // Someone outside the picture is brought into view.
  const f = freeArea(), x = best.k.to.x * view.s + view.x, y = best.k.to.y * view.s + view.y;
  const dx = clamp(x, f.x + 50, f.x + f.w - 50) - x, dy = clamp(y, f.y + 40, f.y + f.h - 50) - y;
  if (dx || dy) moveTo({ ...view, x: view.x + dx, y: view.y + dy });
});
document.addEventListener("keydown", (e) => {
  if (!layout || e.defaultPrevented || e.target.closest("input, textarea, select") || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === "Escape") hideCard();
  const alone = $("#network-alone[open]");
  if (e.key === "Escape" && alone) {
    alone.open = false;
    $("summary", alone).focus();
  } else if (e.key === "Escape") stage.classList.contains("as-list") ? showList(false) : back();
  else if (e.key === "+") zoomStep(1.3);
  else if (e.key === "-") zoomStep(0.77);
  else if (e.key === "0") zoomStep(0);
});
function showList(on) {
  stage.classList.toggle("as-list", on);
  $("#as-list").setAttribute("aria-pressed", on);
}
$("#as-list").addEventListener("click", () => showList(!stage.classList.contains("as-list")));

// --- Start ---

data = JSON.parse($("#network-data").textContent);
plus.lastChild.firstChild.textContent = data.texts.connect;
plus.setAttribute("aria-label", data.texts.connect);
narrow.addEventListener("change", async () => {
  await layOut();
  if (!nodes.length) return; // the first picture isn't built yet, it will be for this screen
  drawBackground();
  render(true);
});
// The spinner has to be on the screen before a remembered picture is built.
await new Promise((done) => requestAnimationFrame(() => setTimeout(done)));
try {
  await layOut(data);
} catch (error) {
  stage.classList.add("failed");
  throw error;
}
buildNodes();
drawBackground();
const otherIndex = data.nodes.findIndex((k) => k.slug === new URLSearchParams(location.search).get("with"));
const initial = data.selected === null ? { kind: "all" } : otherIndex >= 0 && otherIndex !== data.selected ? { kind: "pair", i: data.selected, j: otherIndex } : { kind: "person", i: data.selected };
go(initial, { instant: true, pushHistory: false });
stage.classList.add("ready");
fitSwitches();
document.fonts?.ready.then(() => updateLabels(true));

let previousWidth = innerWidth;
addEventListener("resize", () => {
  // The on-screen keyboard only changes the height. Nothing should jump then.
  if (narrow.matches && innerWidth === previousWidth) return;
  previousWidth = innerWidth;
  render(true);
});
