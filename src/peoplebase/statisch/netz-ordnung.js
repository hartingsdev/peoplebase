// Wo im Netz wer steht. Reine Rechnung ohne Seite: dieselben Daten ergeben immer dasselbe Bild.
//
// Familien werden Stammbäume: jede Generation eine Reihe, Paare nebeneinander, Geschwister beisammen.
// Alle anderen finden einen freien Platz außen herum, möglichst nah bei denen, die sie kennen.

export const R = 27; // Halbmesser eines Kreises
const PAAR = 88, GESCHWISTER = 102, FREMD = 128; // Abstände in einer Reihe
const REIHE = { breit: 156, hoch: 178 }; // Abstand der Generationen, am Handy ist nach unten mehr Platz

// `a ist art von b`: um wie viele Generationen a älter ist, und wie verlässlich das ist (klein zuerst).
const FAMILIE = {
  elternteil: [1, 0], kind: [-1, 0], verheiratet: [0, 1], partner: [0, 1], geschwister: [0, 2],
  stiefelternteil: [1, 3], stiefkind: [-1, 3], grosselternteil: [2, 4], enkelkind: [-2, 4],
  onkel_tante: [1, 5], neffe_nichte: [-1, 5], cousin: [0, 6],
};
const ARBEIT = ["kollege", "vorgesetzt", "unterstellt", "mentor", "mentee"];
const LIEBE = ["date", "liebhaber", "verliebt_in", "geliebt_von", "ex"];
const PATEN = { pate: 1, patenkind: -1 };
export const gruppeVon = (art) =>
  art in FAMILIE || art in PATEN ? 0 : ARBEIT.includes(art) ? 3 : LIEBE.includes(art) ? 2 : 1;

const mittel = (zahlen) => zahlen.reduce((a, b) => a + b, 0) / zahlen.length;
const summe = (zahlen) => zahlen.reduce((a, b) => a + b, 0);
const nachZahl = (a, b) => a - b;
const runden = (zahl) => Math.round(zahl * 10) / 10;

/** Die Seite, zu der jemand neigt, von -1 bis 1. Hängt nur an der Kennung. */
function seite(kennung) {
  let h = 7;
  for (const z of String(kennung)) h = (Math.imul(h, 31) + z.charCodeAt(0)) >>> 0;
  return ((Math.imul(h ^ (h >>> 15), 2654435761) >>> 0) / 2 ** 31) - 1;
}

/** Alles, was man über die Verwandtschaft wissen muss. `s` sind die Personen in fester Reihenfolge. */
function verwandtschaft(n, kanten) {
  const leer = () => Array.from({ length: n }, () => new Set());
  const v = { eltern: leer(), kinder: leer(), stief: leer(), partner: leer(), geschwister: leer() };
  for (const { a, b, art } of kanten) {
    if (art === "elternteil") { v.eltern[b].add(a); v.kinder[a].add(b); }
    if (art === "stiefelternteil") v.stief[b].add(a);
    if (art === "geschwister") { v.geschwister[a].add(b); v.geschwister[b].add(a); }
    if (art === "verheiratet" || art === "partner") { v.partner[a].add(b); v.partner[b].add(a); }
  }
  const teilen = (x, y) => [...x].some((e) => y.has(e));
  // Eltern auch über Geschwister: wer Jans Schwester ist, hat dieselben Großeltern wie Jan.
  const alleEltern = (i) => new Set([...v.eltern[i], ...[...v.geschwister[i]].flatMap((g) => [...v.eltern[g]])]);
  const geschwister = (a, b) => v.geschwister[a].has(b) || teilen(v.eltern[a], v.eltern[b]);
  const onkel = (a, b) =>
    [...alleEltern(b)].some((e) => e !== a && (geschwister(e, a) || [...v.partner[a]].some((p) => geschwister(e, p))));
  /** Ergibt sich diese Beziehung schon aus dem Stammbaum? Dann braucht sie keine eigene Linie. */
  v.abgeleitet = ({ a, b, art }) => {
    if (art === "geschwister") return teilen(v.eltern[a], v.eltern[b]);
    if (art === "grosselternteil") return [...alleEltern(b)].some((e) => v.eltern[e].has(a));
    if (art === "onkel_tante") return onkel(a, b);
    if (art === "cousin") return [...alleEltern(a)].some((e) => onkel(e, b));
    if (art === "stiefelternteil") return teilen(v.eltern[b], v.partner[a]);
    return false;
  };
  return v;
}

/** Generationen. Widersprechen sich Angaben, gilt die verlässlichere, die andere bleibt unbeachtet. */
function generationen(n, kanten) {
  const oben = Array.from({ length: n }, (_, i) => i), hoehe = Array(n).fill(0);
  const finden = (i) => {
    let h = 0;
    while (oben[i] !== i) { h += hoehe[i]; i = oben[i]; }
    return [i, h];
  };
  const sortiert = kanten.filter((k) => k.art in FAMILIE)
    .sort((p, q) => FAMILIE[p.art][1] - FAMILIE[q.art][1] || p.a - q.a || p.b - q.b);
  for (const { a, b, art } of sortiert) {
    const [wa, ha] = finden(a), [wb, hb] = finden(b);
    if (wa === wb) continue;
    const [weg, ziel, h] = wa > wb ? [wa, wb, hb + FAMILIE[art][0] - ha] : [wb, wa, ha - FAMILIE[art][0] - hb];
    oben[weg] = ziel;
    hoehe[weg] = h;
  }
  return Array.from({ length: n }, (_, i) => finden(i));
}

/** Hält die Reihenfolge und die Mindestabstände ein und bleibt so nah wie möglich an den Wünschen. */
function aufreihen(wuensche, gewichte, abstaende) {
  const stapel = [];
  let versatz = 0;
  const versaetze = wuensche.map((w, i) => {
    if (i) versatz += abstaende[i - 1];
    let block = { summe: (w - versatz) * gewichte[i], gewicht: gewichte[i], zahl: 1 };
    while (stapel.length && stapel.at(-1).summe / stapel.at(-1).gewicht > block.summe / block.gewicht) {
      const v = stapel.pop();
      block = { summe: v.summe + block.summe, gewicht: v.gewicht + block.gewicht, zahl: v.zahl + block.zahl };
    }
    stapel.push(block);
    return versatz;
  });
  const werte = stapel.flatMap((b) => Array(b.zahl).fill(b.summe / b.gewicht));
  return werte.map((w, i) => w + versaetze[i]);
}

/** Ein Stammbaum. Ergebnis: x je Person, dazu die Familien (Eltern und ihre gemeinsamen Kinder). */
function stammbaum(leute, gen, kanten, v, neigung, vorher) {
  const drin = new Set(leute);
  const bande = new Map(leute.map((i) => [i, []]));
  const verbinden = (a, b, gewicht) => { bande.get(a).push([b, gewicht]); bande.get(b).push([a, gewicht]); };

  const familien = new Map();
  for (const kind of leute) {
    const eltern = [...v.eltern[kind]].filter((e) => gen[e] === gen[kind] + 1).sort(nachZahl);
    if (!eltern.length) continue;
    const name = eltern.join();
    if (!familien.has(name)) familien.set(name, { eltern, kinder: [] });
    familien.get(name).kinder.push(kind);
  }
  for (const k of kanten)
    if (drin.has(k.a) && drin.has(k.b) && k.art in FAMILIE && k.art !== "elternteil" && !v.abgeleitet(k))
      verbinden(k.a, k.b, k.art === "geschwister" ? 0.8 : 0.3);

  // Paare und gemeinsame Eltern stehen als feste Einheit nebeneinander.
  const daneben = new Map(leute.map((i) => [i, new Set([...v.partner[i]].filter((p) => gen[p] === gen[i]))]));
  for (const { eltern } of familien.values())
    for (const e of eltern) for (const p of eltern) if (e !== p) daneben.get(e).add(p);
  const einheiten = [], wo = new Map();
  for (const start of [...leute].sort((a, b) => daneben.get(a).size - daneben.get(b).size || a - b)) {
    if (wo.has(start)) continue;
    const einheit = { leute: [], gen: gen[start] };
    const gehen = (i) => {
      if (wo.has(i)) return;
      wo.set(i, einheit);
      einheit.leute.push(i);
      for (const p of [...daneben.get(i)].sort(nachZahl)) gehen(p);
    };
    gehen(start);
    einheiten.push(einheit);
  }
  const familie = [...familien.values()];
  const alsKind = new Map(leute.map((i) => [i, familie.filter((f) => f.kinder.includes(i))]));
  const alsEltern = new Map(leute.map((i) => [i, familie.filter((f) => f.eltern.includes(i))]));
  const verwandt = (e, f) => e.leute.some((a) => f.leute.some((b) =>
    alsKind.get(a).some((x) => alsKind.get(b).includes(x)) || bande.get(a).some(([c]) => c === b)));
  const abstand = new Map();
  const zwischen = (e, f) => {
    if (!abstand.has(e)) abstand.set(e, new Map());
    const zeile = abstand.get(e);
    if (!zeile.has(f)) zeile.set(f, (verwandt(e, f) ? GESCHWISTER : FREMD) + ((e.leute.length + f.leute.length - 2) * PAAR) / 2);
    return zeile.get(f);
  };

  const x = new Map();
  const setzen = (e, mitte) => e.leute.forEach((i, n) => x.set(i, mitte + (n - (e.leute.length - 1) / 2) * PAAR));
  const da = (i) => x.has(i);
  function ausrichten(reihen, runden_, frisch = true) {
    if (frisch) {
      x.clear();
      for (const reihe of reihen) {
        const ab = reihe.slice(1).map((e, i) => zwischen(reihe[i], e));
        let ort = -summe(ab) / 2;
        reihe.forEach((e, i) => { setzen(e, ort); ort += ab[i] ?? 0; });
      }
    }
    for (let r = 0; r < runden_; r++)
      for (let z = 0; z < reihen.length; z++) {
        const reihe = reihen[r % 2 ? reihen.length - 1 - z : z];
        const wuensche = [], gewichte = [];
        for (const e of reihe) {
          let s = 0, g = 0;
          e.leute.forEach((i, n) => {
            const eigen = (n - (e.leute.length - 1) / 2) * PAAR;
            const zu = (ziel, gewicht) => { s += (ziel - eigen) * gewicht; g += gewicht; };
            for (const f of alsKind.get(i)) {
              const eltern = f.eltern.filter(da);
              if (eltern.length) zu(mittel(eltern.map((p) => x.get(p))), 1);
            }
            for (const f of alsEltern.get(i)) {
              const kinder = f.kinder.filter(da);
              // Die Mitte der Eltern soll über der Mitte der Kinder stehen.
              if (kinder.length) zu(mittel(kinder.map((k) => x.get(k))) + x.get(i) - mittel(f.eltern.filter(da).map((p) => x.get(p))), 1);
            }
            for (const [b, gewicht] of bande.get(i)) if (da(b) && !e.leute.includes(b)) zu(x.get(b), gewicht * 0.3);
          });
          const jetzt = mittel(e.leute.map((i) => x.get(i)));
          wuensche.push(g ? s / g : jetzt);
          gewichte.push(g || 0.05);
        }
        const orte = aufreihen(wuensche, gewichte, reihe.slice(1).map((e, i) => zwischen(reihe[i], e)));
        reihe.forEach((e, i) => setzen(e, orte[i]));
      }
  }
  let kreuzungen = 0;
  function kosten(reihen) {
    ausrichten(reihen, 5);
    let summe_ = 0;
    kreuzungen = 0;
    const striche = new Map();
    for (const f of familie) {
      const eltern = f.eltern.filter(da), kinder = f.kinder.filter(da);
      if (!eltern.length || !kinder.length) continue;
      const oben = mittel(eltern.map((p) => x.get(p)));
      const hoehe = gen[f.kinder[0]];
      if (!striche.has(hoehe)) striche.set(hoehe, []);
      for (const k of kinder) {
        summe_ += Math.abs(x.get(k) - oben);
        striche.get(hoehe).push([oben, x.get(k)]);
      }
    }
    for (const liste of striche.values())
      for (let i = 0; i < liste.length; i++)
        for (let j = 0; j < i; j++)
          if ((liste[i][0] - liste[j][0]) * (liste[i][1] - liste[j][1]) < -1) kreuzungen++;
    for (const [a, liste] of bande) if (da(a)) for (const [b, gewicht] of liste) if (da(b) && a < b) summe_ += Math.abs(x.get(a) - x.get(b)) * gewicht;
    // Spiegelbilder wären gleich gut. Jede Person zieht es ein wenig auf ihre Seite, damit nichts kippt.
    for (const [i, ort] of x) summe_ += ort * neigung(i) * 0.06;
    return summe_ + 1500 * kreuzungen;
  }

  // Einheiten nacheinander einfügen, jede an der Stelle, an der sie am wenigsten stört.
  const nachbarn = new Map(einheiten.map((e) => [e, new Set()]));
  for (const e of einheiten)
    for (const i of e.leute) {
      const andere = [...alsKind.get(i).flatMap((f) => [...f.eltern, ...f.kinder]), ...alsEltern.get(i).flatMap((f) => f.kinder), ...bande.get(i).map(([b]) => b)];
      for (const b of andere) if (wo.get(b) !== e) nachbarn.get(e).add(wo.get(b));
    }
  const hoehen = [...new Set(leute.map((i) => gen[i]))].sort((a, b) => b - a);
  const reihen = hoehen.map(() => []);
  const rang = new Map(einheiten.map((e) => [e, Math.min(...e.leute)]));
  const gross = leute.length > 60;
  function einfuegen(e) {
    const reihe = reihen[hoehen.indexOf(e.gen)];
    let best = null, stellen = reihe.length + 1, ab = 0;
    if (gross && reihe.length > 6) {
      // Bei sehr vielen Leuten nur dort probieren, wo die Verwandten stehen.
      const orte = [...nachbarn.get(e)].filter((b) => da(b.leute[0])).map((b) => x.get(b.leute[0]));
      const ziel = orte.length ? mittel(orte) : 0;
      ab = Math.max(0, reihe.filter((u) => x.get(u.leute[0]) < ziel).length - 2);
      stellen = Math.min(reihe.length + 1, ab + 5);
    }
    const vorwaerts = e.leute, rueckwaerts = [...e.leute].reverse();
    for (const seite of e.leute.length > 1 ? [vorwaerts, rueckwaerts] : [vorwaerts])
      for (let stelle = ab; stelle < stellen; stelle++) {
        e.leute = seite;
        reihe.splice(stelle, 0, e);
        const wert = kosten(reihen);
        reihe.splice(stelle, 1);
        if (!best || wert < best.wert - 0.5) best = { wert, stelle, seite };
      }
    e.leute = [...best.seite];
    reihe.splice(best.stelle, 0, e);
    return best.wert;
  }
  function aufbauen(erste) {
    for (const reihe of reihen) reihe.length = 0;
    x.clear();
    const offen = new Set(einheiten);
    const zahlDa = (e) => [...nachbarn.get(e)].filter((b) => !offen.has(b)).length;
    for (let e = erste; e; e = [...offen].sort((a, b) => zahlDa(b) - zahlDa(a) || rang.get(a) - rang.get(b))[0]) {
      offen.delete(e);
      einfuegen(e);
    }
  }
  // Ein Zweig ist, was abfällt, wenn man eine Einheit herausnimmt. Ganze Zweige lassen sich spiegeln.
  const zweige = [new Set(einheiten)];
  for (const weg_ of gross ? [] : einheiten) {
    const gesehen = new Set([weg_]);
    for (const start of nachbarn.get(weg_)) {
      if (gesehen.has(start)) continue;
      const zweig = new Set([start]);
      for (const e of zweig) for (const f of nachbarn.get(e)) if (f !== weg_) zweig.add(f);
      for (const e of zweig) gesehen.add(e);
      zweige.push(zweig);
    }
  }
  const spiegeln = (zweig) => {
    for (const reihe of reihen) {
      const rueck = reihe.filter((e) => zweig.has(e)).reverse();
      reihe.forEach((e, i) => { if (zweig.has(e)) reihe[i] = rueck.shift(); });
    }
    for (const e of zweig) e.leute.reverse();
  };
  // Nachbessern: jede Einheit noch einmal herausnehmen und neu einfügen, jeden Zweig einmal spiegeln.
  const merken = () => reihen.map((r) => r.map((e) => [e, [...e.leute]]));
  const zurueck = (stand) => stand.forEach((reihe, z) => { reihen[z] = reihe.map(([e, folge]) => Object.assign(e, { leute: folge })); });
  function nachbessern() {
    let bisher = kosten(reihen);
    for (let runde = 0; runde < (gross ? 0 : 8); runde++) {
      let wert = bisher;
      for (const e of einheiten) {
        const reihe = reihen[hoehen.indexOf(e.gen)];
        reihe.splice(reihe.indexOf(e), 1);
        wert = einfuegen(e);
      }
      for (const zweig of zweige) {
        spiegeln(zweig);
        const neu = kosten(reihen);
        if (neu < wert - 0.01) wert = neu;
        else spiegeln(zweig);
      }
      // Kreuzt sich noch etwas, kleine Zweige ganz herausnehmen und als Ganzes neu einsetzen.
      kosten(reihen);
      for (const zweig of kreuzungen ? zweige.filter((z) => z.size > 1 && z.size < 7) : []) {
        const stand = merken();
        for (const reihe of reihen) reihe.splice(0, Infinity, ...reihe.filter((e) => !zweig.has(e)));
        let neu = wert;
        for (const e of zweig) neu = einfuegen(e);
        if (neu < wert - 0.01) wert = neu;
        else zurueck(stand);
      }
      if (wert > bisher - 0.5) break;
      bisher = wert;
    }
    return bisher;
  }
  let bestes = null;
  // Gab es schon ein Bild, bleibt die Reihenfolge, und Neue kommen dazu. Nur wenn sich dadurch Linien
  // kreuzen, die es nicht müssten, wird neu geordnet.
  const bekannt = (e) => e.leute.filter((i) => vorher(i) !== undefined);
  if (einheiten.some((e) => bekannt(e).length)) {
    for (const reihe of reihen) reihe.length = 0;
    x.clear();
    const ort = new Map(einheiten.map((e) => [e, bekannt(e).length ? mittel(bekannt(e).map(vorher)) : null]));
    for (const e of einheiten.filter((e) => ort.get(e) !== null).sort((a, b) => ort.get(a) - ort.get(b))) {
      const [links, rechts] = [e.leute[0], e.leute.at(-1)].map(vorher);
      if (links > rechts) e.leute = [...e.leute].reverse();
      reihen[hoehen.indexOf(e.gen)].push(e);
    }
    for (const e of einheiten.filter((e) => ort.get(e) === null)) einfuegen(e);
    const wert = kosten(reihen);
    // Der Vorsprung wiegt eine Kreuzung fast auf.
    bestes = { wert: wert - 1200, kreuzungen, alt: true, reihen: merken() };
  }
  // Sonst von mehreren Anfängen aus suchen und das beste Ergebnis nehmen. Das kostet Zeit, deshalb
  // geht es nur so lange weiter, wie sich noch Linien kreuzen.
  const anfaenge = [...einheiten].sort((a, b) => nachbarn.get(b).size - nachbarn.get(a).size || rang.get(a) - rang.get(b)).slice(0, gross ? 1 : 24);
  for (const [n, anfang] of anfaenge.entries()) {
    if (bestes?.kreuzungen === 0 && (n > 4 || bestes.alt)) break;
    aufbauen(anfang);
    const wert = nachbessern();
    kosten(reihen);
    if (!bestes || wert < bestes.wert - 0.01) bestes = { wert, kreuzungen, reihen: merken() };
  }
  zurueck(bestes.reihen);
  ausrichten(reihen, 80);
  const mitte = (Math.min(...x.values()) + Math.max(...x.values())) / 2;
  for (const i of leute) x.set(i, x.get(i) - mitte);
  return { x, familien: familie };
}

/** Steht jemand bei `p` auf der geraden Linie von `a` nach `b`? */
function liegtAuf(p, a, b) {
  const lx = b.x - a.x, ly = b.y - a.y, t = ((p.x - a.x) * lx + (p.y - a.y) * ly) / (lx * lx + ly * ly || 1);
  return t > 0 && t < 1 && Math.hypot(a.x + t * lx - p.x, a.y + t * ly - p.y) < R + 8;
}

/** Stellt Blöcke nacheinander auf freie Plätze, so nah wie möglich bei denen, die sie kennen. */
function verteilen(bloecke, kanten, hoch, reihe, vorher) {
  const [gx, gy] = [51, reihe / 2];
  const streckung = hoch ? 0.45 : 1.5;
  const orte = new Map(), blockVon = new Map();
  for (const b of bloecke) for (const i of b.orte.keys()) blockVon.set(i, b);
  const feld = new Map();
  const schluessel = (x, y) => `${Math.floor(x / 200)},${Math.floor(y / 200)}`;
  const frei = (block, dx, dy) => {
    for (const [i, o] of block.orte) {
      const px = o.x + dx, py = o.y + dy;
      for (let ix = -1; ix <= 1; ix++)
        for (let iy = -1; iy <= 1; iy++)
          for (const j of feld.get(schluessel(px + ix * 200, py + iy * 200)) ?? []) {
            const anderer = blockVon.get(j), p = orte.get(j);
            const eng = !block.familie && !anderer.familie && block.gruppe === anderer.gruppe;
            // Über einer Familie steht ihr Name, dort braucht es mehr Luft.
            const luft = (block.familie && py > p.y) || (anderer.familie && py < p.y) ? 195 : 155;
            if (Math.abs(px - p.x) < (eng ? 100 : 150) && Math.abs(py - p.y) < (eng ? 117 : luft)) return false;
          }
    }
    return true;
  };
  /** Wie oft an dieser Stelle eine Linie durch Unbeteiligte ginge: die eigenen und die schon gezogenen. */
  const gestreift = (block, anker, gezogen, dx, dy) => {
    const hier = [...block.orte].map(([i, o]) => [i, { x: o.x + dx, y: o.y + dy }]), eigene = new Map(hier);
    let zahl = 0;
    for (const [i, j] of anker) for (const [k, p] of orte) if (k !== j && liegtAuf(p, eigene.get(i), orte.get(j))) zahl++;
    for (const [a, b] of gezogen) for (const [, p] of hier) if (liegtAuf(p, a, b)) zahl++;
    return zahl;
  };
  const raster = [];
  const weit = Math.ceil(Math.sqrt(bloecke.reduce((n, b) => n + b.orte.size, 0)) * 3) + 12;
  for (let ix = -weit; ix <= weit; ix++)
    for (let iy = -weit; iy <= weit; iy++) raster.push([ix * gx, iy * gy, Math.hypot((ix * gx) / streckung, iy * gy)]);
  raster.sort((a, b) => a[2] - b[2] || a[1] - b[1] || a[0] - b[0]);

  const bekannte = new Map(bloecke.map((b) => [b, []]));
  for (const { a, b } of kanten) {
    if (blockVon.get(a) === blockVon.get(b)) continue;
    bekannte.get(blockVon.get(a)).push([a, b]);
    bekannte.get(blockVon.get(b)).push([b, a]);
  }
  const offen = [...bloecke];
  while (offen.length) {
    const zahl = (b) => bekannte.get(b).filter(([, j]) => orte.has(j)).length;
    const werte = new Map(offen.map((b) => [b, (b.orte.size > 3 ? 1000 * b.orte.size : 0) + 10 * zahl(b) + b.orte.size]));
    offen.sort((a, b) => werte.get(b) - werte.get(a) || a.erste - b.erste);
    const block = offen.shift();
    const anker = bekannte.get(block).filter(([, j]) => orte.has(j));
    const ziel = anker.length
      ? { x: mittel(anker.map(([i, j]) => orte.get(j).x - block.orte.get(i).x)), y: mittel(anker.map(([i, j]) => orte.get(j).y - block.orte.get(i).y)) }
      : { x: 0, y: 0 };
    ziel.y = Math.round(ziel.y / gy) * gy;
    // Wer dieselbe Person auf dieselbe Weise kennt, steht beieinander: Jans Kolleginnen und Kollegen.
    const gleiche = block.familie ? [] : [...orte.keys()].filter((i) => {
      const b = blockVon.get(i);
      return !b.familie && b.gruppe === block.gruppe && bekannte.get(b).some(([, j]) => anker.some(([, k]) => k === j || k === i));
    }).map((i) => orte.get(i));
    // Das ganze Netz soll auf den Bildschirm passen, also eher in die freie Richtung wachsen.
    const ys = [...orte.values()].map((p) => p.y), xs = [...orte.values()].map((p) => p.x);
    const ueber = (wert, liste) => (liste.length ? Math.max(0, wert - Math.max(...liste), Math.min(...liste) - wert) : 0);
    const gezogen = kanten.filter((k) => orte.has(k.a) && orte.has(k.b) && blockVon.get(k.a) !== blockVon.get(k.b)).map((k) => [orte.get(k.a), orte.get(k.b)]);
    const bewerten = (dx, dy, weite) => {
      let wert = weite + 0.45 * Math.hypot(dx / streckung, dy);
      wert += hoch ? 1.5 * ueber(dx, xs) + (dy < Math.min(...ys) ? 260 : 0) : 3 * ueber(dy, ys);
      if (gleiche.length) wert += 1.2 * Math.min(400, ...gleiche.map((p) => Math.hypot(p.x - dx, p.y - dy)));
      return wert + 220 * gestreift(block, anker, gezogen, dx, dy);
    };
    let best = null, geprueft = 0;
    for (const [rx, ry, weite] of raster) {
      if (best && (geprueft > 120 || weite > best.wert)) break;
      const dx = ziel.x + rx, dy = ziel.y + ry;
      if (!frei(block, dx, dy)) continue;
      geprueft++;
      const wert = bewerten(dx, dy, weite);
      if (!best || wert < best.wert - 0.01) best = { wert, dx, dy };
    }
    // Der Platz aus dem letzten Bild, gemessen an jemandem, der schon steht. Er gilt, solange er nicht viel schlechter ist.
    const halt = anker.map(([, j]) => j).concat([...orte.keys()]).find((j) => vorher(j)), ich = block.erste;
    if (halt !== undefined && vorher(ich)) {
      const dx = orte.get(halt).x + vorher(ich)[0] - vorher(halt)[0] - block.orte.get(ich).x, dy = orte.get(halt).y + vorher(ich)[1] - vorher(halt)[1] - block.orte.get(ich).y;
      if (frei(block, dx, dy) && (!best || bewerten(dx, dy, Math.hypot((dx - ziel.x) / streckung, dy - ziel.y)) < best.wert + 250)) best = { dx, dy };
    }
    best ??= { dx: (orte.size + 1) * 2000, dy: 0 };
    for (const [i, o] of block.orte) {
      const p = { x: o.x + best.dx, y: o.y + best.dy };
      orte.set(i, p);
      const s = schluessel(p.x, p.y);
      feld.set(s, [...(feld.get(s) ?? []), i]);
    }
  }
  return orte;
}

/** Ein Streckenzug mit runden Ecken. */
function zug(punkte, r = 12) {
  let d = `M${runden(punkte[0][0])} ${runden(punkte[0][1])}`;
  for (let n = 1; n < punkte.length; n++) {
    const [x, y] = punkte[n], nach = punkte[n + 1];
    if (!nach) { d += `L${runden(x)} ${runden(y)}`; break; }
    const [vx, vy] = punkte[n - 1];
    const e = Math.min(r, Math.hypot(x - vx, y - vy) / 2, Math.hypot(nach[0] - x, nach[1] - y) / 2);
    const ein = [x - Math.sign(x - vx) * e, y - Math.sign(y - vy) * e], aus = [x + Math.sign(nach[0] - x) * e, y + Math.sign(nach[1] - y) * e];
    d += `L${ein.map(runden).join(" ")}Q${runden(x)} ${runden(y)} ${aus.map(runden).join(" ")}`;
  }
  return d;
}

export function bogen(a, b, biegung = 0.12) {
  const mx = (a.x + b.x) / 2 - (b.y - a.y) * biegung, my = (a.y + b.y) / 2 + (b.x - a.x) * biegung;
  return `M${runden(a.x)} ${runden(a.y)}Q${runden(mx)} ${runden(my)} ${runden(b.x)} ${runden(b.y)}`;
}

/**
 * Die Linien des ganzen Netzes: Stammbäume als Klammern, alles andere als Bögen.
 * `strecken` sagt zu je zwei Personen, welcher Teil davon sie verbindet.
 */
function linienziehen(orte, gen, kanten, familien, v) {
  const linien = [], strecken = [], gezeichnet = new Set();
  const unten = R + 30;
  const spuren = new Map();
  const klammern = [];
  for (const f of familien) {
    const ps = f.eltern.map((i) => ({ i, ...orte[i] })).sort((a, b) => a.x - b.x), ks = f.kinder.map((i) => ({ i, ...orte[i] })).sort((a, b) => a.x - b.x);
    const paar = ps.length === 2 && ps[1].x - ps[0].x < PAAR + 1;
    const wurzeln = paar || ps.length === 1 ? [[mittel(ps.map((p) => p.x)), ps[0].y + (paar ? 0 : unten)]] : ps.map((p) => [p.x, p.y + unten]);
    const xs = [...wurzeln.map((w) => w[0]), ...ks.map((k) => k.x)];
    klammern.push({ wurzeln, ks, ps, paar, l: Math.min(...xs), r: Math.max(...xs), y: ps[0].y });
    for (const e of f.eltern) for (const k of f.kinder) gezeichnet.add(`${e}>${k}`);
  }
  klammern.sort((a, b) => a.y - b.y || a.l - b.l || a.r - b.r);
  for (const k of klammern) {
    const belegt = spuren.get(k.y) ?? [];
    spuren.set(k.y, belegt);
    let spur = belegt.findIndex((bis) => bis < k.l - 14);
    if (spur < 0) spur = belegt.length;
    belegt[spur] = k.r;
    const yBus = k.y + unten + 12 + Math.min(spur, 4) * 10;
    // Steht ein Kind fast unter der Mitte, geht die Linie gerade zu ihm, statt einen kleinen Knick zu machen.
    const gerade = k.wurzeln.length === 1 && k.ks.find((kind) => Math.abs(kind.x - k.wurzeln[0][0]) < (k.paar ? 12 : 24));
    const mitte = gerade ? gerade.x : k.wurzeln[0][0];
    let d = k.paar ? zug([[k.ps[0].x, k.y], [k.ps[1].x, k.y]]) : "";
    const seiten = k.wurzeln.map((w, n) => (n ? zug([w, [w[0], yBus], [mitte, yBus]]) : ""));
    for (const kind of k.ks) {
      const hinab = Math.abs(kind.x - mitte) < 1 ? zug([[mitte, k.wurzeln[0][1]], [mitte, kind.y - R]]) : zug([[mitte, k.wurzeln[0][1]], [mitte, yBus], [kind.x, yBus], [kind.x, kind.y - R]]);
      d += hinab;
      k.ps.forEach((p, n) => {
        const vomElternteil = k.paar ? zug([[p.x, k.y], [mitte, k.y]]) + hinab
          : n ? seiten[n] + zug(Math.abs(kind.x - mitte) < 1 ? [[mitte, yBus], [mitte, kind.y - R]] : [[mitte, yBus], [kind.x, yBus], [kind.x, kind.y - R]]) : hinab;
        strecken.push({ a: p.i, b: kind.i, d: vomElternteil });
      });
    }
    d += seiten.join("");
    linien.push({ d, gruppe: 0, art: "stamm" });
  }
  for (const k of kanten) {
    const a = orte[k.a], b = orte[k.b], gruppe = gruppeVon(k.art);
    if (v.abgeleitet(k) || gezeichnet.has(`${k.a}>${k.b}`)) continue;
    const gleich = a.y === b.y && gen[k.a]?.[0] === gen[k.b]?.[0];
    let linie;
    if (gleich && (k.art === "verheiratet" || k.art === "partner") && Math.abs(a.x - b.x) < PAAR + 1)
      linie = { d: zug([[a.x, a.y], [b.x, b.y]]), gruppe, art: "paar" };
    else if (gleich && k.art === "geschwister")
      linie = { d: zug([[a.x, a.y - R], [a.x, a.y - R - 16], [b.x, a.y - R - 16], [b.x, b.y - R]]), gruppe, art: "stamm" };
    else {
      // Steht jemand im Weg, geht der Bogen darüber hinweg, nach oben, wo keine Namen stehen.
      const imWeg = a.y === b.y && orte.some((p) => p !== a && p !== b && liegtAuf(p, a, b));
      linie = { d: imWeg ? bogen(a, b, (a.x > b.x ? 1 : -1) * Math.min(0.5, 100 / Math.abs(a.x - b.x))) : bogen(a, b), gruppe, art: "faden" };
    }
    linien.push(linie);
    strecken.push({ a: k.a, b: k.b, d: linie.d });
  }
  return { linien, strecken };
}

/**
 * Das ganze Netz. `knoten` braucht `kennung`, `kanten` braucht `a`, `b` (Plätze) und `art`.
 * `vorher` nennt zu Kennungen den Platz [x, y] im letzten Bild, damit eine neue Beziehung es nicht umwirft.
 * Wer keine Beziehung hat, bekommt `{x: 0, y: 0}` und gehört zu keiner Gruppe.
 */
export function anordnen(knoten, kanten, { hoch = false, vorher = {} } = {}) {
  // Gerechnet wird in der Reihenfolge der Kennungen, damit ein neuer Name nichts verschiebt.
  const folge = knoten.map((_, i) => i).sort((a, b) => (knoten[a].kennung < knoten[b].kennung ? -1 : 1));
  const platz = [];
  folge.forEach((i, n) => (platz[i] = n));
  const ks = kanten.map((k) => ({ ...k, a: platz[k.a], b: platz[k.b] })).filter((k) => k.a !== k.b)
    .map((k) => (["kind", "stiefkind", "enkelkind", "neffe_nichte"].includes(k.art)
      ? { ...k, a: k.b, b: k.a, art: { kind: "elternteil", stiefkind: "stiefelternteil", enkelkind: "grosselternteil", neffe_nichte: "onkel_tante" }[k.art] } : k))
    .sort((p, q) => p.a - q.a || p.b - q.b || (p.art < q.art ? -1 : 1));
  const n = knoten.length;
  const v = verwandtschaft(n, ks), stufen = generationen(n, ks), gen = stufen.map(([, h]) => h);

  const dabei = [...new Set(ks.flatMap((k) => [k.a, k.b]))].sort(nachZahl);
  const sippen = new Map();
  for (const i of dabei) sippen.set(stufen[i][0], [...(sippen.get(stufen[i][0]) ?? []), i]);
  const alt = (i) => vorher[knoten[folge[i]].kennung];
  const bloecke = [], familien = [], reihe = hoch ? REIHE.hoch : REIHE.breit;
  for (const leute of sippen.values()) {
    const erste = leute[0];
    if (leute.length === 1) {
      const zahl = [0, 0, 0, 0];
      for (const k of ks) if (k.a === erste || k.b === erste) zahl[gruppeVon(k.art)]++;
      bloecke.push({ orte: new Map([[erste, { x: 0, y: 0 }]]), familie: false, gruppe: zahl.indexOf(Math.max(...zahl)), erste });
      continue;
    }
    const baum = stammbaum(leute, gen, ks, v, (i) => seite(knoten[folge[i]].kennung), (i) => alt(i)?.[0]);
    const hoehen = leute.map((i) => gen[i]), mitte = Math.round(Math.max(...hoehen) + Math.min(...hoehen)) / 2;
    bloecke.push({ orte: new Map(leute.map((i) => [i, { x: baum.x.get(i), y: (Math.ceil(mitte) - gen[i]) * reihe }])), familie: true, gruppe: 0, erste });
    familien.push(...baum.familien);
  }
  const gestellt = verteilen(bloecke, ks, hoch, reihe, alt);
  const orte = Array.from({ length: n }, (_, i) => gestellt.get(i) ?? { x: 0, y: 0 });
  const xs = dabei.map((i) => orte[i].x), ys = dabei.map((i) => orte[i].y);
  const mx = dabei.length ? (Math.min(...xs) + Math.max(...xs)) / 2 : 0, my = dabei.length ? (Math.min(...ys) + Math.max(...ys)) / 2 : 0;
  for (const i of dabei) orte[i] = { x: runden(orte[i].x - mx), y: runden(orte[i].y - my) };
  const { linien, strecken } = linienziehen(orte, stufen, ks, familien, v);
  return {
    orte: knoten.map((_, i) => orte[platz[i]]),
    linien,
    strecken: strecken.map((s) => ({ ...s, a: folge[s.a], b: folge[s.b] })),
    gruppen: bloecke.map((b) => ({ gruppe: b.gruppe, familie: b.familie, leute: [...b.orte.keys()].map((i) => folge[i]) })),
  };
}

// --- Eine Person und ihr Umfeld ---

/** Wer mit `i` verbunden ist: Platz, Kante und die Art aus Sicht von `i`. Familie zuerst. */
export function nachbarnVon(i, kanten) {
  const gefunden = new Map();
  for (const k of kanten) {
    if (k.a !== i && k.b !== i) continue;
    const anderer = k.a === i ? k.b : k.a;
    if (anderer === i) continue;
    const stufe = (FAMILIE[k.art]?.[0] ?? PATEN[k.art] ?? 0) * (k.a === i ? -1 : 1);
    const eintrag = gefunden.get(anderer) ?? { i: anderer, kanten: [], gruppe: 9 };
    eintrag.kanten.push(k);
    if (gruppeVon(k.art) < eintrag.gruppe) Object.assign(eintrag, { gruppe: gruppeVon(k.art), stufe, art: k.art });
    gefunden.set(anderer, eintrag);
  }
  return [...gefunden.values()];
}

/**
 * Alle Verbindungen einer Person als Kranz: Ältere oben, Jüngere unten, Partner rechts, Geschwister links,
 * Freunde und Arbeit an den Seiten. `form` ist Breite durch Höhe der freien Fläche. Die Person steht bei 0, 0.
 */
export function umfeld(mitte, kanten, orte, form = 1) {
  const alle = nachbarnVon(mitte, kanten).sort((p, q) => orte[p.i].x - orte[q.i].x || p.i - q.i);
  const familie = (stufe) => alle.filter((p) => p.gruppe === 0 && p.stufe === stufe);
  const rahmen = (aussen, innen) => {
    const halb = Math.ceil(aussen.length / 2);
    return [...aussen.slice(0, halb), ...innen, ...aussen.slice(halb)];
  };
  const plus = { i: null };
  const oben = rahmen(familie(1), familie(2)), unten = rahmen(familie(-1), familie(-2)).reverse();
  const istPaar = (p) => p.art === "verheiratet" || p.art === "partner";
  const rechts = familie(0).filter(istPaar), links = familie(0).filter((p) => !istPaar(p));
  const rest = [1, 2, 3].flatMap((g) => alle.filter((p) => p.gruppe === g));
  // Die Seiten gleich lang machen: Freundschaft zuerst nach rechts, Arbeit nach links.
  const insgesamt = rechts.length + links.length + rest.length + 1;
  let passt = Math.max(0, Math.min(rest.length, Math.ceil(insgesamt / 2) - rechts.length));
  // Wer zusammengehört, bleibt auf einer Seite, wenn es dadurch nicht schief wird.
  const grenzen = rest.map((_, n) => n + 1).filter((n) => rest[n]?.gruppe !== rest[n - 1].gruppe).concat(0);
  const grenze = grenzen.sort((a, b) => Math.abs(a - passt) - Math.abs(b - passt))[0];
  if (Math.abs(grenze - passt) < 3) passt = grenze;
  rechts.push(...rest.slice(0, passt));
  links.unshift(...rest.slice(passt));
  (rechts.length < links.length ? rechts : links)[rechts.length < links.length ? "push" : "unshift"](plus);

  const reihe = [...oben, ...rechts, ...unten, ...links], n = reihe.length;
  const schritt = Math.min(360 / n, 60, 150 / Math.max(oben.length, 1), 150 / Math.max(unten.length, 1));
  const winkel = new Map();
  oben.forEach((p, i) => winkel.set(p, -90 + (i - (oben.length - 1) / 2) * schritt));
  unten.forEach((p, i) => winkel.set(p, 90 + (i - (unten.length - 1) / 2) * schritt));
  // Die Seiten stehen auf gleicher Höhe wie die Person, solange oben und unten dafür Platz ist.
  const von = -90 + (oben.length * schritt) / 2, bis = 90 - (unten.length * schritt) / 2;
  const seitlich = (liste, setzen) => {
    const weite = Math.min(bis - von, Math.max(liste.length * schritt, liste.length > 1 ? (bis - von) * 0.85 : 0));
    const ab = Math.min(bis - weite, Math.max(von, -weite / 2));
    liste.forEach((p, i) => winkel.set(p, setzen(ab + ((i + 0.5) / liste.length) * weite)));
  };
  seitlich(rechts, (w) => w);
  seitlich([...links].reverse(), (w) => 180 - w);

  const streckung = Math.sqrt(Math.min(1.6, Math.max(0.6, form)));
  const kraenze = n > 20 ? 2 : 1;
  for (let r = 152; ; r *= 1.03) {
    reihe.forEach((p, i) => {
      const w = (winkel.get(p) * Math.PI) / 180, weit = r * (p.gruppe === 0 && Math.abs(p.stufe) === 2 ? 1.05 : 1) + (i % kraenze) * 135;
      p.x = runden(Math.cos(w) * weit * streckung);
      p.y = runden((Math.sin(w) * weit) / streckung);
    });
    const eng = (p, q) => Math.abs(p.x - q.x) < 98 && Math.abs(p.y - q.y) < 108;
    const zuEng = reihe.some((p, i) => (Math.abs(p.x) < 112 && Math.abs(p.y) < 124) || reihe.some((q, j) => j < i && eng(p, q)));
    if (!zuEng || r > 4000) break;
  }
  return { plaetze: reihe.filter((p) => p !== plus), plus: { x: plus.x, y: plus.y } };
}

/** Der kürzeste Weg von einer Person zur anderen, oder null. */
export function weg(kanten, von, nach) {
  const her = new Map([[von, null]]), reihe = [von];
  while (reihe.length && !her.has(nach)) {
    const i = reihe.shift();
    for (const { i: j } of nachbarnVon(i, kanten).sort((p, q) => p.gruppe - q.gruppe))
      if (!her.has(j)) { her.set(j, i); reihe.push(j); }
  }
  if (!her.has(nach)) return null;
  const pfad = [];
  for (let i = nach; i !== null; i = her.get(i)) pfad.unshift(i);
  return pfad;
}

/** Ein Weg als Kette. Auch hier stehen Ältere höher als Jüngere. */
export function kette(pfad, kanten) {
  let y = 0;
  const orte = pfad.map((i, n) => {
    if (n) y += (nachbarnVon(pfad[n - 1], kanten).find((p) => p.i === i)?.stufe ?? 0) * -78;
    return { i, x: n * 138, y };
  });
  const mx = ((pfad.length - 1) * 138) / 2, my = (Math.min(...orte.map((o) => o.y)) + Math.max(...orte.map((o) => o.y))) / 2;
  return orte.map((o) => ({ i: o.i, x: o.x - mx, y: o.y - my }));
}
