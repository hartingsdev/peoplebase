// Das Netz: zeichnen, bewegen, auswählen, verbinden. Wo wer steht, rechnet netz-ordnung.js aus.
// Alle Texte kommen aus netz.html oder aus NETZTEXTE und SAETZE in web.py.
import { R, anordnen, bogen, gruppeVon, kette, nachbarnVon, umfeld, weg } from "./netz-ordnung.js";

const $ = (wahl, in_ = document) => in_.querySelector(wahl);
const NS = "http://www.w3.org/2000/svg";
const buehne = $("#buehne"), flaeche = $("#netz"), rand = $("#netzperson"), paarkarte = $("#netzpaar");
const eingabe = $("#netzsuche input"), treffer = $("#netztreffer");
const ruhig = matchMedia("(prefers-reduced-motion: reduce)");
const schmal = matchMedia("(max-width: 900px)");
const begrenzt = (wert, von, bis) => Math.min(bis, Math.max(von, wert));

function el(name, angaben = {}, ...kinder) {
  const e = document.createElementNS(NS, name);
  for (const [k, w] of Object.entries(angaben)) e.setAttribute(k, w);
  e.append(...kinder);
  return e;
}
const text = (vorlage, werte = {}) => vorlage.replace(/\{(\w+)\}/g, (_, name) => werte[name]);

// --- Daten ---

let daten, netz; // was der Server schickt, und wo alle im ganzen Netz stehen
let zustand = { art: "ganz" }; // ganz | person (i) | waehlen (i) | paar (i, j)
let filter = null; // { gruppe } oder { kreis }
let knoten = []; // je Person: Daten, Element und Lage (jetzt, von, nach)
let blick = { x: 0, y: 0, s: 1 };

const bezeichnung = (art, i) => {
  const { namen } = daten.arten[art];
  return namen[daten.knoten[i].geschlecht] ?? namen[""];
};
const satz = (a, art, b, name = "kurz") =>
  text(daten.arten[art].satz, { a: daten.knoten[a][name], b: daten.knoten[b][name], relationship: bezeichnung(art, a) });

// Das letzte Bild bleibt gemerkt, damit eine neue Beziehung nicht alles verschiebt.
const merkname = () => (schmal.matches ? "netz-schmal" : "netz-breit");
function gemerkt() {
  try { return JSON.parse(localStorage.getItem(merkname())) ?? {}; } catch { return {}; }
}
function ordnen() {
  netz = anordnen(daten.knoten, daten.kanten, { hoch: schmal.matches, vorher: gemerkt() });
  const lage = daten.knoten.map((k, i) => [k.kennung, [netz.orte[i].x, netz.orte[i].y]]).filter((_, i) => verbunden(i));
  try { localStorage.setItem(merkname(), JSON.stringify(Object.fromEntries(lage))); } catch { /* dann eben nicht */ }
}
const verbunden = (i) => daten.kanten.some((k) => k.a === i || k.b === i);

// --- Zeichnen ---

const ebene = el("g"), grund = el("g", { class: "grund" }), speichenebene = el("g", { class: "speichen" }), leute = el("g");
ebene.append(grund, speichenebene, leute);
flaeche.append(ebene);
let speichen = []; // Linien, die sich mit den Personen bewegen: { a, b, el, biegung }
let familiennamen = [];

const messen = document.createElement("canvas").getContext("2d");
function kuerzen(name, breite, schrift = "570 13px Inter, sans-serif") {
  messen.font = schrift;
  if (messen.measureText(name).width <= breite) return name;
  let n = name.length - 1;
  while (n > 1 && messen.measureText(`${name.slice(0, n)}…`).width > breite) n--;
  return `${name.slice(0, n).trimEnd()}…`;
}

function familienname(gruppe) {
  const zahl = new Map();
  for (const i of gruppe.leute) {
    const name = daten.knoten[i].nachname;
    if (name) zahl.set(name, (zahl.get(name) ?? 0) + 1);
  }
  const namen = [...zahl].filter(([, n]) => n > 1).sort((a, b) => b[1] - a[1]).slice(0, 2).map(([name]) => name);
  if (gruppe.leute.length < 4 || !namen.length) return "";
  return text(daten.texte.familie, { name: namen.length > 1 ? text(daten.texte.und, { a: namen[0], b: namen[1] }) : namen[0] });
}

/** Der ruhige Hintergrund des ganzen Netzes: Gebiete und Linien. */
function grundZeichnen() {
  grund.replaceChildren();
  familiennamen = [];
  const gebiete = [0, 1, 2, 3].map((g) => el("g", { class: `gebiet g${g}` }));
  for (const gruppe of netz.gruppen) {
    if (!gruppe.familie) for (const i of gruppe.leute) gebiete[gruppe.gruppe].append(el("circle", { cx: netz.orte[i].x, cy: netz.orte[i].y + 12, r: 62 }));
    const name = gruppe.familie && familienname(gruppe);
    if (!name) continue;
    const orte = gruppe.leute.map((i) => netz.orte[i]), oben = Math.min(...orte.map((o) => o.y));
    const reihe = orte.filter((o) => o.y === oben).map((o) => o.x);
    const schrift = el("text", { class: "familienname", x: (Math.min(...reihe) + Math.max(...reihe)) / 2, y: oben - 62 }, name);
    familiennamen.push(schrift);
  }
  // Wer aus Freundschaft oder Arbeit nebeneinander steht, steht auf einem gemeinsamen Gebiet.
  const einzelne = netz.gruppen.filter((g) => !g.familie).map((g) => ({ g: g.gruppe, ...netz.orte[g.leute[0]] }));
  einzelne.forEach((a, n) => {
    for (const b of einzelne.slice(0, n))
      if (a.g === b.g && Math.hypot(a.x - b.x, a.y - b.y) < 170) gebiete[a.g].append(el("path", { d: `M${a.x} ${a.y + 12}L${b.x} ${b.y + 12}` }));
  });
  grund.append(...gebiete, ...netz.linien.map((l) => el("path", { d: l.d, class: `linie ${l.art} g${l.gruppe}` })), ...familiennamen);
}

function knotenBauen() {
  const alte = new Map(knoten.map((k) => [k.kennung, k.jetzt]));
  knoten = daten.knoten.map((k, i) => {
    const schild = el("g", { class: "schild" }, el("text", { class: "name" }), el("text", { class: "rolle" }));
    const e = el("a", { href: k.pfad, class: `knoten ${k.farbe}`, tabindex: -1, draggable: "false" },
      el("title"), el("circle", { r: R + 12, class: "flaeche" }), el("circle", { r: R + 5, class: "ring" }), el("circle", { r: R, class: "scheibe" }),
      el("text", { class: "initialen", y: 1 }, k.initialen));
    if (k.foto) e.append(el("image", { href: `${k.pfad}/foto`, x: -R, y: -R, width: 2 * R, height: 2 * R, preserveAspectRatio: "xMidYMid slice" }));
    e.append(schild);
    e.addEventListener("click", (ev) => {
      if (ev.metaKey || ev.ctrlKey || ev.shiftKey) return;
      ev.preventDefault();
      if (!gezogen) antippen(i);
    });
    // Nur eine bewegte Maus zählt, nicht ein Bild, das sich unter ihr verschiebt.
    e.addEventListener("pointermove", (ev) => {
      const ort = `${ev.clientX},${ev.clientY}`, bewegt = maus !== null && maus !== ort;
      maus = ort;
      if (ev.pointerType === "mouse" && bewegt && angesehen?.i !== i) ansehen(i);
    });
    e.addEventListener("pointerleave", () => ansehen(null));
    e.addEventListener("focus", () => { if (e.matches(":focus-visible")) ansehen(i); });
    e.addEventListener("blur", () => ansehen(null));
    return { ...k, i, e, schild, jetzt: alte.get(k.kennung) ?? { ...netz.orte[i], k: 0.4, o: 0 }, rolle: "", breite: 84 };
  });
  leute.replaceChildren(...knoten.map((k) => k.e), plus);
}

const plus = el("g", { class: "plus", role: "button", tabindex: 0 },
  el("circle", { r: R + 12, class: "flaeche" }), el("circle", { r: R + 5, class: "ring" }), el("circle", { r: R, class: "scheibe" }), el("path", { d: "M-8 0H8M0 -8V8" }), el("g", { class: "schild" }, el("text", { class: "name" })));
const pluslage = { jetzt: { x: 0, y: 0, k: 0.4, o: 0 }, nach: { x: 0, y: 0, k: 1, o: 0 } };
plus.addEventListener("click", () => gezogen || waehlen(zustand.i));
plus.addEventListener("keydown", (e) => {
  if (e.key !== "Enter" && e.key !== " ") return;
  e.preventDefault();
  waehlen(zustand.i);
});

let groesse = 0;
const schriftmass = (s) => begrenzt(0.86 / s, 1, 2.3), kreismass = (s) => begrenzt(0.66 / s, 1, 1.35);
/** Beim Verkleinern schrumpfen Kreise und Schrift langsamer als das Netz, damit man sie noch lesen kann. */
function beschriften(immer = false) {
  const schrift = schriftmass(blick.s), kreis = kreismass(blick.s);
  if (!immer && Math.abs(schrift - groesse) < 0.02) return;
  groesse = schrift;
  for (const k of knoten) {
    const [name, rolle] = k.schild.children, mitte = k.gross ? 1.3 : 1;
    name.textContent = kuerzen(k.kurz, (k.breite * mitte) / schrift);
    rolle.textContent = k.rolle && kuerzen(k.rolle, (k.breite * 1.4) / schrift, "600 12px Inter, sans-serif");
    k.faktor = kreis;
    const abstand = R * kreis;
    const zeile = 16 * schrift;
    k.schild.setAttribute("transform", `translate(0 ${k.oben ? -abstand - 11 - (k.rolle ? zeile : 0) : abstand + 6 + 12.5 * schrift}) scale(${schrift / mitte})`);
    rolle.setAttribute("y", 16);
  }
  for (const f of familiennamen) f.setAttribute("font-size", 13 * schrift);
  for (const teil of plus.querySelectorAll(":scope > :not(.schild)")) teil.setAttribute("transform", `scale(${kreis})`);
  plus.lastChild.setAttribute("transform", `translate(0 ${R * kreis + 6 + 12.5 * schrift}) scale(${schrift})`);
}

function malen() {
  ebene.setAttribute("transform", `translate(${blick.x} ${blick.y}) scale(${blick.s})`);
  beschriften();
  for (const k of knoten) {
    const { x, y, k: g, o } = k.jetzt;
    const weg_ = o < 0.02;
    if (weg_ !== k.weg) k.e.classList.toggle("weg", (k.weg = weg_));
    if (weg_) continue;
    k.e.setAttribute("transform", `translate(${x} ${y}) scale(${g})`);
    k.e.setAttribute("opacity", o);
    // Nur der Kreis wächst mit, die Schrift hat ihr eigenes Maß.
    if (k.gemalt !== k.faktor) for (const teil of k.e.querySelectorAll(":scope > :not(.schild, title)")) teil.setAttribute("transform", `scale(${k.faktor})`);
    k.gemalt = k.faktor;
  }
  const p = pluslage.jetzt;
  plus.setAttribute("transform", `translate(${p.x} ${p.y}) scale(${p.k})`);
  plus.setAttribute("opacity", p.o);
  plus.classList.toggle("weg", p.o < 0.02);
  for (const s of speichen) s.el.setAttribute("d", bogen(knoten[s.a].jetzt, s.b === null ? p : knoten[s.b].jetzt, s.biegung));
}

// --- Bewegen ---

let uhr = 0;
const sanft = (t) => 1 - (1 - t) ** 3.2;
function bewegen(ziel, sofort = false) {
  cancelAnimationFrame(uhr);
  const dauer = sofort || ruhig.matches ? 0 : 460;
  const teile = [...knoten, pluslage];
  for (const k of teile) k.von = { ...k.jetzt };
  // Der Blick wird über die Mitte der Fläche geführt, sonst schwimmt das Bild beim Vergrößern.
  const f = frei(), mx = f.x + f.b / 2, my = f.y + f.h / 2;
  const mitte = (b) => ({ x: (mx - b.x) / b.s, y: (my - b.y) / b.s, s: b.s });
  const von = mitte(blick), nach = mitte(ziel);
  const beginn = performance.now();
  const schritt = (jetzt) => {
    const t = dauer ? begrenzt((jetzt - beginn) / dauer, 0, 1) : 1, w = sanft(t);
    for (const k of teile) {
      for (const m of ["x", "y", "k"]) k.jetzt[m] = k.von[m] + (k.nach[m] - k.von[m]) * w;
      // Wer geht, ist schnell weg. Wer kommt, erscheint unterwegs.
      const o = k.nach.o < k.von.o ? Math.min(1, w * 1.8) : w;
      k.jetzt.o = k.von.o + (k.nach.o - k.von.o) * o;
    }
    const s = von.s * (nach.s / von.s) ** w;
    blick = { s, x: mx - (von.x + (nach.x - von.x) * w) * s, y: my - (von.y + (nach.y - von.y) * w) * s };
    malen();
    if (t < 1) uhr = requestAnimationFrame(schritt);
    else buehne.removeAttribute("data-bewegt");
  };
  buehne.setAttribute("data-bewegt", "");
  schritt(beginn);
}

/** Der Platz auf der Bühne, den Kopfzeile, Fuß und Personenansicht übrig lassen. */
function frei() {
  const b = buehne.getBoundingClientRect();
  const kopf = $(".netzkopf").getBoundingClientRect(), fuss = $("#netzfuss").getBoundingClientRect();
  const oben = kopf.bottom - b.top + 4;
  let breite = b.width, unten = fuss.height ? b.bottom - fuss.top + 4 : 12;
  if (!rand.hidden) {
    const r = rand.getBoundingClientRect();
    if (schmal.matches) unten = Math.min(b.height * 0.62, rand.classList.contains("offen") ? KLEIN + 12 : b.bottom - r.top + 4);
    else breite = r.left - b.left;
  }
  return { x: 0, y: oben, b: breite, h: Math.max(120, b.height - oben - unten) };
}
const KLEIN = 196; // Höhe der eingeklappten Personenansicht am Handy, wie in stil.css

function einpassen(orte, hoechstens) {
  const f = frei();
  if (!orte.length) return { x: f.x + f.b / 2, y: f.y + f.h / 2, s: 1 };
  const xs = orte.map((o) => o.x), ys = orte.map((o) => o.y);
  const [l, r] = [Math.min(...xs) - 58, Math.max(...xs) + 58];
  let o, u, s = 1;
  // Die Schrift wächst beim Verkleinern mit und braucht dann oben und unten mehr Platz.
  for (let n = 0; n < 4; n++) {
    const kreis = R * kreismass(s), schrift = schriftmass(s), person = zustand.art === "person";
    o = Math.min(...ys) - (person ? kreis + 12 + 30 * schrift : 66 + 14 * schrift);
    u = Math.max(...ys) + Math.max(person ? 0 : 78, kreis + 12 + (person ? 30 : 16) * schrift);
    s = begrenzt(Math.min(f.b / (r - l), f.h / (u - o)), 0.12, hoechstens);
  }
  return { s, x: f.x + f.b / 2 - ((l + r) / 2) * s, y: f.y + f.h / 2 - ((o + u) / 2) * s };
}

// --- Was gerade zu sehen ist ---

function zeigen(sofort = false) {
  const { art, i, j } = zustand;
  const mitte = i === undefined ? null : verbunden(i) ? netz.orte[i] : { x: 0, y: 0 };
  ansicht = [];
  speichen = [];
  for (const k of knoten) {
    const da = verbunden(k.i);
    Object.assign(k, { nach: { ...netz.orte[k.i], k: da ? 1 : 0.4, o: 0 }, rolle: "", oben: false, gross: false, breite: 84 });
    if (da && (art === "ganz" || art === "waehlen")) {
      k.nach.o = 1;
      ansicht.push(k.nach);
    }
    k.e.classList.toggle("an", k.i === i || k.i === j);
    k.e.classList.remove("perle");
  }
  pluslage.nach = { ...(mitte ?? { x: 0, y: 0 }), k: 0.4, o: 0 };

  if (art === "waehlen" && !verbunden(i)) {
    // Wer noch keine Verbindung hat, steht beim Auswählen unter den anderen.
    const unten = ansicht.length ? Math.max(...ansicht.map((o) => o.y)) + 170 : 0;
    knoten[i].nach = { x: 0, y: unten, k: 1, o: 1 };
    ansicht.push(knoten[i].nach);
  }
  if (art === "person") {
    const f = frei();
    const { plaetze, plus: p } = umfeld(i, daten.kanten, netz.orte, f.b / f.h);
    Object.assign(knoten[i], { nach: { ...mitte, k: 1.3, o: 1 }, gross: true, breite: 120 });
    const gezeigt = new Set([i, ...plaetze.map((q) => q.i)]);
    for (const platz of plaetze) {
      const ort = { x: mitte.x + platz.x, y: mitte.y + platz.y, k: 1, o: 1 };
      const rolle = [...new Set(platz.kanten.map((k) => (k.a === i ? k.b_ist : k.a_ist)))].join(", ");
      Object.assign(knoten[platz.i], { nach: ort, rolle, breite: 94, oben: platz.y < -60 });
      speichen.push({ a: i, b: platz.i, biegung: 0 });
      // Wen diese Person noch kennt, hängt als kleine Perle daneben: Hier geht es weiter.
      const weitere = nachbarnVon(platz.i, daten.kanten).filter((q) => !gezeigt.has(q.i)).slice(0, 4);
      weitere.forEach((q, n) => {
        gezeigt.add(q.i);
        const w = (n - (weitere.length - 1) / 2) * 0.42, seite = platz.x < -1 ? -1 : 1;
        knoten[q.i].nach = { x: ort.x + Math.cos(w) * 43 * seite, y: ort.y + Math.sin(w) * 43, k: 0.2, o: 1 };
        knoten[q.i].e.classList.add("perle");
      });
      ansicht.push(ort);
    }
    pluslage.nach = { x: mitte.x + p.x, y: mitte.y + p.y, k: 1, o: 1 };
    speichen.push({ a: i, b: null, biegung: 0 });
    ansicht.push(knoten[i].nach, pluslage.nach);
  }
  if (art === "paar") {
    const pfad = weg(daten.kanten, i, j);
    const orte = pfad ? kette(pfad, daten.kanten) : [{ i, x: -90, y: 0 }, { i: j, x: 90, y: 0 }];
    orte.forEach((o, n) => {
      Object.assign(knoten[o.i], { nach: { x: o.x, y: o.y, k: 1, o: 1 }, breite: 124 });
      ansicht.push(knoten[o.i].nach);
      if (n && pfad) speichen.push({ a: orte[n - 1].i, b: o.i, biegung: 0 });
    });
    if (!pfad) speichen.push({ a: i, b: j, biegung: 0, offen: true });
  }
  for (const s of speichen) s.el = el("path", { class: s.b === null || s.offen ? "offen" : "" });
  speichenebene.replaceChildren(...speichen.map((s) => s.el));
  const ganz = art === "ganz" || art === "waehlen";
  grund.classList.toggle("fern", !ganz);
  speichenebene.classList.toggle("schwach", ganz);
  for (const k of knoten) k.e.setAttribute("aria-label", [k.name, k.rolle].filter(Boolean).join(", "));
  for (const k of knoten) k.e.firstChild.textContent = k.name;
  hervorheben();
  beschriften(true);
  bewegen(einpassen(ansicht, art === "person" ? 1.3 : 1.2), sofort);
  tabstopp(i ?? ersteSichtbare());
}
let ansicht = [];
const sichtbar = (k) => k.nach.o > 0 && !k.e.classList.contains("perle");
const ersteSichtbare = () => knoten.filter(sichtbar).sort((a, b) => a.nach.y - b.nach.y || a.nach.x - b.nach.x)[0]?.i;
function tabstopp(i) {
  for (const k of knoten) k.e.setAttribute("tabindex", k.i === i ? 0 : -1);
}

/** Wer hell bleibt: der Filter oder, beim Zeigen mit der Maus, eine Person und ihre Verbindungen. */
let angesehen = null, maus = null;
addEventListener("pointermove", (e) => (maus = `${e.clientX},${e.clientY}`));
function hervorheben() {
  const ganz = zustand.art === "ganz" || zustand.art === "waehlen";
  let hell = null;
  if (ganz && filter && !angesehen) hell = passende();
  if (ganz && angesehen) hell = new Set([angesehen.i, ...angesehen.nachbarn.map((n) => n.i)]);
  for (const k of knoten) k.e.classList.toggle("blass", !!hell && !hell.has(k.i));
  grund.classList.toggle("leise", ganz && (!!angesehen || filter?.kreis !== undefined));
  grund.dataset.nur = ganz && !angesehen ? (filter?.gruppe ?? "") : "";
  for (const e of document.querySelectorAll("#netzallein li a"))
    e.classList.toggle("blass", !!filter && !angesehen && !passende().has(vonPfad(e.href)));
}
const passende = () => new Set(knoten.filter((k) => (filter.kreis !== undefined
  ? k.kreise.includes(filter.kreis)
  : nachbarnVon(k.i, daten.kanten).some((n) => n.kanten.some((x) => gruppeVon(x.art) === filter.gruppe)))).map((k) => k.i));

function ansehen(i) {
  if ((zustand.art !== "ganz" && zustand.art !== "waehlen") || finger.size || (i === null && !angesehen)) return;
  for (const k of knoten) k.rolle = "";
  speichen = [];
  angesehen = i === null ? null : { i, nachbarn: nachbarnVon(i, daten.kanten) };
  for (const n of angesehen?.nachbarn ?? []) {
    knoten[n.i].rolle = [...new Set(n.kanten.map((k) => (k.a === i ? k.b_ist : k.a_ist)))].join(", ");
    speichen.push({ a: i, b: n.i, biegung: 0.1, el: el("path") });
  }
  speichenebene.replaceChildren(...speichen.map((s) => s.el));
  hervorheben();
  beschriften(true);
  malen();
}

// --- Auswählen ---

function antippen(i) {
  if (zustand.art !== "waehlen") gehe({ art: "person", i });
  else if (i !== zustand.i) gehe({ art: "paar", i: zustand.i, j: i });
}
function adresse({ art, i, j }) {
  if (art === "ganz") return "/netz";
  return `/netz?${new URLSearchParams({ person: knoten[i].kennung, ...(art === "paar" && { mit: knoten[j].kennung }) })}`;
}
let lauf = 0;
async function gehe(neu, { sofort = false, verlauf = true } = {}) {
  const nummer = ++lauf;
  ansehen(null);
  zustand = neu;
  if (neu.art === "waehlen" && filter) filtern(null);
  const { art, i } = neu;
  listeZeigen(false);
  sucheLeeren();
  if (art !== "waehlen" && verlauf) history.pushState(null, "", adresse(neu));
  document.body.classList.toggle("mit-person", art === "person" || art === "paar");
  rand.classList.remove("offen");
  griffText();
  $("#netzganz").hidden = art === "ganz" || art === "waehlen";
  $("#netzfrage").hidden = art !== "waehlen";
  $("#netzfilter").hidden = art !== "ganz";
  $("#netzleer")?.toggleAttribute("hidden", art !== "ganz");
  if (art === "waehlen") $("#netzfrage span").textContent = text(daten.texte.waehlen, { name: knoten[i].kurz });
  paarkarte.hidden = art !== "paar";
  $("#netzinhalt").hidden = art !== "person";
  rand.classList.toggle("paar", art === "paar");
  // Erst die Bewegung, der Inhalt kommt dazu, sobald er da ist.
  rand.hidden = art === "ganz" || art === "waehlen";
  if (art === "paar") paarZeigen();
  zeigen(sofort);
  if (!sofort) fokussieren();
  if (art === "person") {
    $("#netzansage").textContent = text(daten.texte.verbindungen, { name: knoten[i].name, n: nachbarnVon(i, daten.kanten).length });
    if ($("#netzinhalt #person")?.dataset.pfad !== knoten[i].pfad || neu.frisch) {
      const inhalt = await personHolen(knoten[i].pfad);
      if (nummer !== lauf) return;
      $("#netzinhalt").innerHTML = inhalt;
    }
    rand.scrollTo(0, 0);
  }
}
/** Die Tastatur landet dort, wo es weitergeht, und nie auf etwas, das gerade verschwunden ist. */
function fokussieren() {
  const { art, i } = zustand;
  if (art === "paar") $("h2", paarkarte).focus({ preventScroll: true });
  else if (art === "person") knoten[i].e.focus({ preventScroll: true });
  else if (art === "ganz") flaeche.querySelector('[tabindex="0"]:not(.plus)')?.focus({ preventScroll: true });
}
function zurueck() {
  if (zustand.art === "ganz") return filtern(null);
  const vorher = zustand.i;
  if (zustand.art !== "person") return gehe({ art: "person", i: vorher });
  gehe({ art: "ganz" });
  if (!verbunden(vorher)) return;
  tabstopp(vorher);
  fokussieren();
}
function waehlen(i) {
  gehe({ art: "waehlen", i });
  if (!schmal.matches) eingabe.focus();
}

const vonPfad = (href) => knoten.findIndex((k) => k.pfad === new URL(href, location).pathname);
buehne.addEventListener("click", (e) => {
  const link = e.target.closest("a[data-person]");
  if (!link || e.metaKey || e.ctrlKey || e.shiftKey) return;
  const i = vonPfad(link.href);
  if (i < 0) return;
  e.preventDefault();
  antippen(i);
});
rand.querySelector(".zu").addEventListener("click", zurueck);
$("#netzganz").addEventListener("click", () => gehe({ art: "ganz" }));
$("#netzfrage button").addEventListener("click", zurueck);
const griffText = () => {
  const offen = rand.classList.contains("offen");
  $("#netzgriff").setAttribute("aria-expanded", offen);
  $("#netzgriff span").textContent = offen ? daten.texte.weniger : daten.texte.mehr;
};
$("#netzgriff").addEventListener("click", () => {
  rand.classList.toggle("offen");
  if (!rand.classList.contains("offen")) rand.scrollTo(0, 0);
  griffText();
});

// --- Filter ---

function filtern(neu) {
  filter = neu;
  for (const knopf of document.querySelectorAll("#netzfilter [data-gruppe]"))
    knopf.setAttribute("aria-pressed", neu?.gruppe === +knopf.dataset.gruppe);
  const marke = $("#netzfilter [data-kreis]");
  marke.hidden = neu?.kreis === undefined;
  marke.firstElementChild.textContent = neu?.kreis ?? "";
  hervorheben();
}
$("#netzfilter").addEventListener("click", (e) => {
  const knopf = e.target.closest("button");
  if (!knopf) return;
  const an = knopf.getAttribute("aria-pressed") === "true";
  filtern(an ? null : { gruppe: +knopf.dataset.gruppe });
});

// --- Suchen ---

const einfach = (wort) => wort.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
let auswahl = -1;
function sucheLeeren() {
  eingabe.value = "";
  trefferZeigen();
}
function trefferZeigen() {
  const worte = einfach(eingabe.value).split(/\s+/).filter(Boolean);
  const passt = (name) => worte.every((w) => einfach(name).split(/[\s-]+/).some((teil) => teil.startsWith(w)));
  const gefunden = [];
  if (worte.length) {
    // Wer mit Vornamen so heißt, kommt zuerst.
    const vorn = (k) => einfach(k.name).startsWith(worte[0]);
    for (const k of knoten.filter((k) => k.i !== zustand.i && passt(k.name)).sort((a, b) => vorn(b) - vorn(a)).slice(0, 7)) gefunden.push({ name: k.name, farbe: k.farbe, bild: k.initialen, tun: () => antippen(k.i) });
    const kreise = zustand.art === "waehlen" ? [] : [...new Set(knoten.flatMap((k) => k.kreise))].filter(passt);
    for (const kreis of kreise) gefunden.push({ name: kreis, art: daten.texte.kreis, tun: async () => { if (zustand.art !== "ganz") await gehe({ art: "ganz" }); sucheLeeren(); filtern({ kreis }); } });
  }
  auswahl = gefunden.length ? 0 : -1;
  treffer.replaceChildren(...gefunden.map((t, n) => {
    const li = document.createElement("li");
    Object.assign(li, { id: `treffer${n}`, role: "option" });
    const bild = Object.assign(document.createElement("span"), { className: t.bild ? `bild s ${t.farbe}` : "bild s kreis", textContent: t.bild ?? "" });
    const name = Object.assign(document.createElement("strong"), { textContent: t.name });
    li.append(bild, name);
    if (t.art) li.append(Object.assign(document.createElement("small"), { textContent: t.art }));
    li.addEventListener("pointerdown", (e) => e.preventDefault());
    li.addEventListener("click", t.tun);
    return li;
  }));
  if (worte.length && !gefunden.length) treffer.append(Object.assign(document.createElement("li"), { className: "nichts", textContent: daten.texte.nichts_gefunden }));
  treffer.hidden = !worte.length;
  eingabe.setAttribute("aria-expanded", !!gefunden.length);
  markieren();
}
function markieren() {
  treffer.querySelectorAll("[role=option]").forEach((li, n) => li.setAttribute("aria-selected", n === auswahl));
  if (auswahl < 0) eingabe.removeAttribute("aria-activedescendant");
  else eingabe.setAttribute("aria-activedescendant", `treffer${auswahl}`);
}
eingabe.addEventListener("input", trefferZeigen);
eingabe.addEventListener("focus", trefferZeigen);
eingabe.addEventListener("blur", () => (treffer.hidden = true));
eingabe.addEventListener("keydown", (e) => {
  const zahl = treffer.querySelectorAll("[role=option]").length;
  if (["ArrowDown", "ArrowUp"].includes(e.key) && zahl) {
    e.preventDefault();
    auswahl = (auswahl + (e.key === "ArrowDown" ? 1 : zahl - 1)) % zahl;
    markieren();
  } else if (e.key === "Escape" && eingabe.value) {
    e.preventDefault();
    e.stopPropagation();
    sucheLeeren();
  } else if (e.key === "Escape") eingabe.blur();
});
$("#netzsuche").addEventListener("submit", (e) => {
  e.preventDefault();
  treffer.querySelectorAll("[role=option]")[auswahl]?.click();
});

// --- Zwei Menschen ---

function paarZeigen() {
  const { i, j } = zustand, t = daten.texte;
  const pfad = weg(daten.kanten, i, j);
  $("h2", paarkarte).textContent = text(t.und, { a: knoten[i].kurz, b: knoten[j].kurz });
  const dazwischen = (pfad ?? []).slice(1, -1).map((n) => knoten[n].kurz);
  const namen = dazwischen.length > 1 ? text(t.und, { a: dazwischen.slice(0, -1).join(", "), b: dazwischen.at(-1) }) : dazwischen[0];
  $(".wie", paarkarte).textContent = !pfad ? t.nicht_verbunden : namen ? text(t.ueber, { names: namen }) : t.direkt;
  const schritte = (pfad ?? []).slice(1).map((b, n) => {
    const a = pfad[n], { kanten } = nachbarnVon(a, daten.kanten).find((p) => p.i === b);
    const saetze = kanten.map((k) => satz(a, k.a === a ? k.art : daten.arten[k.art].gegen, b));
    return Object.assign(document.createElement("li"), { textContent: `${saetze.join(". ")}.` });
  });
  $("ol", paarkarte).replaceChildren(...schritte);
  $("ol", paarkarte).hidden = !schritte.length;

  const formular = $("form", paarkarte);
  formular.action = `${knoten[j].pfad}/beziehung`;
  formular.elements.person.value = knoten[i].uid;
  // Jede Auswahl ist ein ganzer Satz mit beiden Namen. So kann niemand die Richtung verwechseln.
  formular.elements.art.replaceChildren(formular.elements.art.options[0], ...daten.gruppen.map((g) => {
    const gruppe = Object.assign(document.createElement("optgroup"), { label: g.titel });
    gruppe.append(...g.arten.map((art) => new Option(satz(i, art, j), art)));
    return gruppe;
  }));
  formular.elements.art.value = "";
  $(".fehler", formular)?.remove();
  umgekehrt();
}
function umgekehrt() {
  const art = $("form", paarkarte).elements.art.value, gegen = art && daten.arten[art].gegen;
  const andersherum = art && gegen !== art ? satz(zustand.j, gegen, zustand.i) : "";
  $(".umgekehrt", paarkarte).textContent = andersherum && andersherum !== satz(zustand.i, art, zustand.j) ? `${andersherum}.` : "";
}
$("form", paarkarte).elements.art.addEventListener("change", umgekehrt);

// Beziehungen ändern, hier und in der Personenansicht, ohne das Netz zu verlassen.
rand.addEventListener("submit", async (e) => {
  const formular = e.target.closest('form[action*="/beziehung"]');
  if (!formular) return;
  e.preventDefault();
  const i = zustand.i, knopf = $("button:not([type=button])", formular);
  $(".fehler", formular)?.remove();
  knopf.disabled = true;
  try {
    const antwort = await fetch(formular.action, { method: "POST", body: new URLSearchParams(new FormData(formular)), headers: { "X-Teil": "person" } });
    if (new URL(antwort.url).pathname.startsWith("/anmelden")) return location.reload();
    if (!antwort.ok) throw new Error(await antwort.text());
    const kennung = knoten[i].kennung;
    await neuLaden();
    await gehe({ art: "person", i: knoten.findIndex((k) => k.kennung === kennung), frisch: true }, { verlauf: zustand.art === "paar" });
  } catch (fehler) {
    const meldung = Object.assign(document.createElement("p"), { className: "fehler", textContent: fehler instanceof TypeError ? daten.texte.keine_leitung : fehler.message });
    meldung.setAttribute("role", "alert");
    formular.append(meldung);
  } finally {
    knopf.disabled = false;
  }
});
async function neuLaden() {
  const seite = new DOMParser().parseFromString(await holen("/netz"), "text/html");
  daten = JSON.parse($("#netzdaten", seite).textContent);
  for (const teil of ["#netzliste", "#netzfilter", "#netzallein", "#netzleer"]) {
    const [alt, neu] = [$(teil), $(teil, seite)];
    if (alt && neu) alt.replaceChildren(...neu.childNodes);
    else if (alt) alt.remove();
    else if (neu) $(teil === "#netzallein" ? "#netzfuss" : "#buehne").append(neu);
  }
  filter = null;
  ordnen();
  knotenBauen();
  grundZeichnen();
}

// --- Verschieben und Vergrößern ---

function zoomen(faktor, x, y) {
  cancelAnimationFrame(uhr);
  const s = begrenzt(blick.s * faktor, 0.12, 3);
  blick = { s, x: x - ((x - blick.x) * s) / blick.s, y: y - ((y - blick.y) * s) / blick.s };
  malen();
}
flaeche.addEventListener("wheel", (e) => {
  e.preventDefault();
  const { left, top } = flaeche.getBoundingClientRect();
  zoomen(Math.exp(-e.deltaY * (e.ctrlKey ? 0.008 : 0.0015)), e.clientX - left, e.clientY - top);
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
  if (!gezogen && Math.hypot(neu.x - alt.x, neu.y - alt.y) < 5) return;
  if (!gezogen) cancelAnimationFrame(uhr);
  gezogen = true;
  const andere = [...finger].find(([id]) => id !== e.pointerId)?.[1];
  const { left, top } = flaeche.getBoundingClientRect();
  if (andere) {
    const faktor = Math.hypot(neu.x - andere.x, neu.y - andere.y) / Math.max(1, Math.hypot(alt.x - andere.x, alt.y - andere.y));
    zoomen(faktor, (neu.x + andere.x) / 2 - left, (neu.y + andere.y) / 2 - top);
  } else {
    blick = { ...blick, x: blick.x + neu.x - alt.x, y: blick.y + neu.y - alt.y };
    malen();
  }
  finger.set(e.pointerId, neu);
});
for (const art of ["pointerup", "pointercancel"]) addEventListener(art, (e) => finger.delete(e.pointerId));
flaeche.addEventListener("dragstart", (e) => e.preventDefault());

function knopfzoom(faktor) {
  const f = frei();
  if (faktor) zoomen(faktor, f.x + f.b / 2, f.y + f.h / 2);
  else bewegen(einpassen(ansicht, 1.2));
}
for (const knopf of document.querySelectorAll("[data-zoom]")) knopf.addEventListener("click", () => knopfzoom(+knopf.dataset.zoom));

// --- Tastatur und Liste ---

const RICHTUNG = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] };
flaeche.addEventListener("keydown", (e) => {
  const richtung = RICHTUNG[e.key], hier = knoten.find((k) => k.e === document.activeElement) ?? (document.activeElement === plus && pluslage);
  if (!richtung || !hier) return;
  e.preventDefault();
  let best = null;
  for (const k of [...knoten.filter(sichtbar), ...(pluslage.nach.o ? [pluslage] : [])]) {
    const dx = k.nach.x - hier.nach.x, dy = k.nach.y - hier.nach.y;
    const vor = dx * richtung[0] + dy * richtung[1], quer = Math.abs(dx * richtung[1]) + Math.abs(dy * richtung[0]);
    if (vor < 5 || quer > vor * 3) continue;
    const wert = vor + quer * 2;
    if (!best || wert < best.wert) best = { wert, k };
  }
  if (!best) return;
  (best.k.e ?? plus).focus({ preventScroll: true });
  if (best.k.e) tabstopp(best.k.i);
  // Wer außerhalb des Bildes steht, wird hereingeholt.
  const f = frei(), x = best.k.nach.x * blick.s + blick.x, y = best.k.nach.y * blick.s + blick.y;
  const dx = begrenzt(x, f.x + 50, f.x + f.b - 50) - x, dy = begrenzt(y, f.y + 40, f.y + f.h - 50) - y;
  if (dx || dy) bewegen({ ...blick, x: blick.x + dx, y: blick.y + dy });
});
document.addEventListener("keydown", (e) => {
  if (e.defaultPrevented || e.target.closest("input, textarea, select") || e.ctrlKey || e.metaKey || e.altKey) return;
  if (e.key === "Escape") buehne.classList.contains("alsliste") ? listeZeigen(false) : zurueck();
  else if (e.key === "+") knopfzoom(1.3);
  else if (e.key === "-") knopfzoom(0.77);
  else if (e.key === "0") knopfzoom(0);
});
function listeZeigen(an) {
  buehne.classList.toggle("alsliste", an);
  $("#alsliste").setAttribute("aria-pressed", an);
}
$("#alsliste").addEventListener("click", () => listeZeigen(!buehne.classList.contains("alsliste")));

// --- Los ---

let breiteVorher = innerWidth;
addEventListener("resize", () => {
  // Die Bildschirmtastatur ändert nur die Höhe. Dabei soll nichts springen.
  if (schmal.matches && innerWidth === breiteVorher) return;
  breiteVorher = innerWidth;
  zeigen(true);
});
schmal.addEventListener("change", () => {
  ordnen();
  grundZeichnen();
  zeigen(true);
});

daten = JSON.parse($("#netzdaten").textContent);
buehne.classList.add("bereit");
plus.lastChild.firstChild.textContent = daten.texte.verbinden;
plus.setAttribute("aria-label", daten.texte.verbinden);
ordnen();
knotenBauen();
grundZeichnen();
const mit = daten.knoten.findIndex((k) => k.kennung === new URLSearchParams(location.search).get("mit"));
const anfang = daten.gewaehlt === null ? { art: "ganz" } : mit >= 0 && mit !== daten.gewaehlt ? { art: "paar", i: daten.gewaehlt, j: mit } : { art: "person", i: daten.gewaehlt };
gehe(anfang, { sofort: true, verlauf: false });
document.fonts?.ready.then(() => beschriften(true));
