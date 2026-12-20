// Zeichnet, wer zu wem gehört. Wer verbunden ist, zieht sich an, alle anderen stoßen sich ab.
const { knoten, kanten, gewaehlt } = JSON.parse(document.getElementById("netzdaten").textContent);
const flaeche = document.getElementById("netz");
const ebene = flaeche.querySelector("g");
const rand = document.getElementById("netzperson");
const NS = "http://www.w3.org/2000/svg";
const R = 27;
let auswahl = gewaehlt, suche = "", blick = { x: 0, y: 0, s: 1 };

function anordnen() {
  // Fester Anfang, damit dasselbe Netz immer gleich aussieht.
  knoten.forEach((k, i) => {
    const winkel = i * 2.4;
    k.x = Math.cos(winkel) * 45 * Math.sqrt(i + 1);
    k.y = Math.sin(winkel) * 45 * Math.sqrt(i + 1);
  });
  const grad = knoten.map((_, i) => kanten.filter((k) => k.a === i || k.b === i).length);
  const runden = 600;
  for (let n = 0; n < runden; n++) {
    const kraft = 1 - n / runden;
    for (const k of knoten) [k.vx, k.vy] = [-k.x * 0.01, -k.y * 0.017];
    for (let i = 0; i < knoten.length; i++)
      for (let j = i + 1; j < knoten.length; j++) {
        const [a, b] = [knoten[i], knoten[j]];
        const dx = a.x - b.x || 0.1, dy = a.y - b.y || 0.1, d = Math.hypot(dx, dy);
        const druck = 9000 / (d * d) + (d < 128 ? (128 - d) * 0.3 : 0);
        a.vx += (dx / d) * druck; a.vy += (dy / d) * druck;
        b.vx -= (dx / d) * druck; b.vy -= (dy / d) * druck;
      }
    for (const { a: i, b: j } of kanten) {
      const [a, b] = [knoten[i], knoten[j]];
      const dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy) || 1, zug = (d - 130 - 12 * Math.max(grad[i], grad[j])) * 0.05;
      a.vx += (dx / d) * zug; a.vy += (dy / d) * zug;
      b.vx -= (dx / d) * zug; b.vy -= (dy / d) * zug;
    }
    for (const k of knoten) {
      k.x += Math.max(-30, Math.min(30, k.vx)) * kraft;
      k.y += Math.max(-30, Math.min(30, k.vy)) * kraft;
    }
  }
}

function el(name, angaben = {}, text) {
  const e = document.createElementNS(NS, name);
  for (const [k, w] of Object.entries(angaben)) e.setAttribute(k, w);
  if (text) e.textContent = text;
  return e;
}

function zeichnen() {
  ebene.replaceChildren();
  for (const kante of kanten) {
    const [a, b] = [knoten[kante.a], knoten[kante.b]];
    kante.linie = el("line", { x1: a.x, y1: a.y, x2: b.x, y2: b.y });
    ebene.append(kante.linie);
  }
  knoten.forEach((k, i) => {
    k.el = el("a", { href: k.pfad, class: `knoten ${k.farbe}`, transform: `translate(${k.x} ${k.y})`, "aria-label": k.name });
    k.el.append(el("circle", { r: R + 5, class: "ring" }), el("circle", { r: R, class: "scheibe" }), el("text", { class: "initialen", y: 1 }, k.initialen));
    if (k.foto) k.el.append(el("image", { href: `${k.pfad}/foto`, x: -R, y: -R, width: 2 * R, height: 2 * R, preserveAspectRatio: "xMidYMid slice" }));
    k.el.append(el("text", { y: R + 19, class: "name" }, k.kurz.length > 16 ? `${k.kurz.slice(0, 15)}…` : k.kurz));
    k.el.addEventListener("click", (e) => {
      if (e.metaKey || e.ctrlKey || e.shiftKey) return;
      e.preventDefault();
      if (!gezogen) waehlen(i);
    });
    ebene.append(k.el);
  });
  kennzeichnen();
}

function kennzeichnen() {
  for (const alt of ebene.querySelectorAll(".rolle")) alt.remove();
  const nah = new Set(auswahl === null ? [] : [auswahl]);
  const rollen = new Map();
  for (const k of kanten) {
    const dabei = k.a === auswahl || k.b === auswahl;
    k.linie.classList.toggle("an", dabei && !suche);
    if (!dabei) continue;
    const andere = k.a === auswahl ? k.b : k.a;
    nah.add(andere);
    rollen.set(andere, [...(rollen.get(andere) ?? []), k.a === auswahl ? k.b_ist : k.a_ist]);
  }
  knoten.forEach((k, i) => {
    const hell = suche ? k.name.toLowerCase().includes(suche) : auswahl === null || nah.has(i);
    k.el.classList.toggle("blass", !hell);
    k.el.classList.toggle("an", i === auswahl);
  });
  if (suche || auswahl === null) return;
  for (const [i, namen] of rollen) knoten[i].el.append(el("text", { class: "rolle", y: R + 36 }, namen.join(", ")));
}

// --- Verschieben und Vergrößern ---

const stellen = () => ebene.setAttribute("transform", `translate(${blick.x} ${blick.y}) scale(${blick.s})`);

function frei() {
  // Der Platz, den die Personenansicht übrig lässt.
  const { width, height } = flaeche.getBoundingClientRect();
  if (rand.hidden) return { b: width, h: height };
  return innerWidth > 900 ? { b: width - rand.offsetWidth - 20, h: height } : { b: width, h: height * 0.5 };
}
function einpassen() {
  const xs = knoten.map((k) => k.x), ys = knoten.map((k) => k.y);
  const [l, r, o, u] = [Math.min(...xs) - 55, Math.max(...xs) + 55, Math.min(...ys) - 45, Math.max(...ys) + 78];
  const { b, h } = frei(), oben = 76;
  blick.s = Math.min(1.35, b / (r - l), (h - oben - 12) / (u - o));
  blick.x = b / 2 - ((l + r) / 2) * blick.s;
  blick.y = oben + (h - oben) / 2 - ((o + u) / 2) * blick.s;
  stellen();
}
function zoomen(faktor, x, y) {
  const s = Math.min(3, Math.max(0.25, blick.s * faktor));
  blick = { s, x: x - ((x - blick.x) * s) / blick.s, y: y - ((y - blick.y) * s) / blick.s };
  stellen();
}
flaeche.addEventListener("wheel", (e) => {
  e.preventDefault();
  zoomen(Math.exp(-e.deltaY * 0.0015), e.offsetX, e.offsetY);
}, { passive: false });

const finger = new Map();
let gezogen = false;
flaeche.addEventListener("pointerdown", (e) => {
  if (!finger.size) gezogen = false;
  finger.set(e.pointerId, { x: e.clientX, y: e.clientY });
});
addEventListener("pointermove", (e) => {
  const alt = finger.get(e.pointerId);
  if (!alt) return;
  const neu = { x: e.clientX, y: e.clientY };
  if (!gezogen && Math.hypot(neu.x - alt.x, neu.y - alt.y) < 4) return;
  gezogen = true;
  const andere = [...finger].find(([id]) => id !== e.pointerId)?.[1];
  const { left, top } = flaeche.getBoundingClientRect();
  if (andere) {
    const faktor = Math.hypot(neu.x - andere.x, neu.y - andere.y) / Math.hypot(alt.x - andere.x, alt.y - andere.y);
    zoomen(faktor, (neu.x + andere.x) / 2 - left, (neu.y + andere.y) / 2 - top);
  } else {
    blick.x += neu.x - alt.x;
    blick.y += neu.y - alt.y;
    stellen();
  }
  finger.set(e.pointerId, neu);
});
for (const art of ["pointerup", "pointercancel"]) addEventListener(art, (e) => finger.delete(e.pointerId));
flaeche.addEventListener("dragstart", (e) => e.preventDefault());

// --- Auswählen und Suchen ---

async function waehlen(i) {
  auswahl = i;
  suche = "";
  document.querySelector("#netzsuche input").value = "";
  kennzeichnen();
  history.replaceState(null, "", i === null ? "/netz" : `/netz?${new URLSearchParams({ person: knoten[i].kennung })}`);
  const warZu = rand.hidden;
  if (i === null) rand.hidden = true;
  else {
    document.getElementById("netzinhalt").innerHTML = await personHolen(knoten[i].pfad);
    if (auswahl !== i) return;
    rand.hidden = false;
    rand.scrollTo(0, 0);
  }
  if (warZu !== rand.hidden) einpassen();
}
rand.querySelector(".zu").addEventListener("click", () => waehlen(null));
rand.addEventListener("click", (e) => {
  const link = e.target.closest("a[data-person]");
  if (!link) return;
  const i = knoten.findIndex((k) => k.pfad === new URL(link.href).pathname);
  if (i >= 0) {
    e.preventDefault();
    waehlen(i);
  }
});
for (const knopf of document.querySelectorAll("[data-zoom]"))
  knopf.addEventListener("click", () => {
    const { b, h } = frei();
    if (+knopf.dataset.zoom) zoomen(+knopf.dataset.zoom, b / 2, h / 2);
    else einpassen();
  });
const formular = document.getElementById("netzsuche");
formular.addEventListener("input", () => {
  suche = formular.elements.suche.value.trim().toLowerCase();
  kennzeichnen();
});
formular.addEventListener("submit", (e) => {
  e.preventDefault();
  const i = knoten.findIndex((k) => suche && k.name.toLowerCase().includes(suche));
  if (i >= 0) waehlen(i);
});
addEventListener("keydown", (e) => e.key === "Escape" && !rand.hidden && waehlen(null));
addEventListener("resize", einpassen);

anordnen();
zeichnen();
einpassen();
