// Macht aus den Seiten eine Anwendung: Personen ohne Seitenwechsel öffnen, suchen beim Tippen,
// Werte direkt ändern. Ohne JavaScript bleiben alle Links und Formulare benutzbar.
const $ = (wahl, in_ = document) => in_.querySelector(wahl);
const breit = () => innerWidth > 900;
// Alle Texte kommen vom Server, in der eingestellten Sprache. Ohne Verbindung wirft fetch einen TypeError.
const verstaendlich = (fehler) =>
  fehler instanceof TypeError ? document.body.dataset.keineVerbindung : fehler.message;

async function holen(adresse, kopf = {}) {
  const antwort = await fetch(adresse, { headers: kopf });
  if (antwort.redirected || !antwort.ok) {
    location.href = adresse; // abgemeldet oder nicht mehr da: die ganze Seite erklärt es
    return new Promise(() => {});
  }
  return antwort.text();
}

// --- Personen öffnen ---

const personHolen = (adresse) => holen(adresse, { "X-Teil": "person" });

async function inMenschen(link) {
  $("#detail").innerHTML = await personHolen(link.href);
  history.pushState(null, "", link.href);
  document.body.classList.add("mit-person");
  document.title = `${$("#person").ariaLabel} · Peoplebase`;
  const pfad = new URL(link.href).pathname;
  for (const eintrag of document.querySelectorAll(".eintrag")) {
    eintrag.toggleAttribute("aria-current", new URL(eintrag.href).pathname === pfad);
    if (eintrag.hasAttribute("aria-current")) eintrag.setAttribute("aria-current", "true");
  }
  $("#detail").scrollTo(0, 0);
  if (!breit()) scrollTo(0, 0);
}

let geaendert = false;
async function alsBlatt(link) {
  const blatt = $("#blatt");
  $("#blattinhalt").innerHTML = await personHolen(link.href);
  blatt.scrollTo(0, 0);
  if (!blatt.open) blatt.showModal();
}

document.addEventListener("click", async (e) => {
  if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  const person = e.target.closest("a[data-person]");
  if (person && !$("#netz")) {
    if ($("#detail")) {
      e.preventDefault();
      await inMenschen(person);
    } else if ($("#blatt") && breit()) {
      e.preventDefault();
      await alsBlatt(person);
    }
    return;
  }
  const filter = e.target.closest("a[data-ersetze]");
  if (filter) {
    e.preventDefault();
    const ziel = filter.dataset.ersetze;
    const neu = new DOMParser().parseFromString(await holen(filter.href), "text/html");
    $(ziel).replaceChildren(...$(ziel, neu).childNodes);
    history.replaceState(null, "", filter.href);
    $(`${ziel} .filter [aria-current]`)?.focus();
    return;
  }
  if (e.target.closest("#blatt .zu") || e.target.id === "blatt") $("#blatt").close();
  for (const menue of document.querySelectorAll(".menue[open]")) {
    if (!menue.contains(e.target)) menue.open = false;
  }
});
addEventListener("popstate", () => location.reload());
$("#blatt")?.addEventListener("close", () => geaendert && location.reload());

// --- Suchen ---

for (const formular of document.querySelectorAll("form[data-suche]")) {
  const ziel = $(formular.dataset.suche);
  const sonst = formular.dataset.sonst && $(formular.dataset.sonst);
  const eingabe = formular.elements.suche;
  let uhr, lauf = 0;
  const suchen = async () => {
    const nummer = ++lauf;
    const leer = !eingabe.value.trim();
    if (sonst) sonst.hidden = !leer;
    if (sonst) ziel.hidden = leer;
    if (sonst && leer) return;
    const adresse = `${formular.action}?${new URLSearchParams(new FormData(formular))}`;
    const neu = new DOMParser().parseFromString(await holen(adresse), "text/html");
    if (nummer === lauf) ziel.replaceChildren(...$("#treffer", neu).childNodes);
  };
  eingabe.addEventListener("input", () => {
    clearTimeout(uhr);
    uhr = setTimeout(suchen, 120);
  });
  // Enter öffnet den ersten Treffer, die Pfeiltasten wandern durch die Liste.
  formular.addEventListener("submit", async (e) => {
    e.preventDefault();
    clearTimeout(uhr);
    await suchen();
    $("a[data-person]", ziel)?.click();
  });
}
document.addEventListener("keydown", (e) => {
  const tippt = e.target.closest?.("input, textarea, select");
  if (e.key === "/" && !tippt && !e.ctrlKey && !e.metaKey) {
    e.preventDefault();
    $("input[type=search]")?.focus();
  }
  const liste = $("#treffer:not([hidden])");
  if (!liste || !["ArrowDown", "ArrowUp"].includes(e.key)) return;
  if (tippt && tippt.type !== "search") return;
  const eintraege = [...liste.querySelectorAll("a[data-person]")];
  const jetzt = eintraege.indexOf(document.activeElement);
  if (jetzt < 0 && !tippt) return;
  e.preventDefault();
  const naechster = jetzt + (e.key === "ArrowDown" ? 1 : -1);
  (eintraege[naechster] ?? (naechster < 0 ? $("input[type=search]") : eintraege[jetzt]))?.focus();
});

// --- Werte direkt ändern ---

function bearbeiten(knopf) {
  const { feld, nr, typ, wert } = knopf.dataset;
  const lang = "lang" in knopf.dataset;
  const person = knopf.closest("#person");
  const eingabe = document.createElement(lang ? "textarea" : "input");
  if (!lang) eingabe.type = typ;
  eingabe.value = wert;
  eingabe.className = "eingabe";
  eingabe.setAttribute("aria-label", knopf.dataset.name);
  eingabe.autocomplete = "off";
  knopf.replaceWith(eingabe);
  const anpassen = () => {
    if (!lang) return;
    eingabe.style.height = "auto";
    eingabe.style.height = `${eingabe.scrollHeight + 2}px`;
  };
  anpassen();
  eingabe.focus();
  let fertig = false;

  const zurueck = () => {
    fertig = true;
    melden();
    eingabe.replaceWith(knopf);
  };
  const melden = (text) => {
    eingabe.parentNode?.querySelector(".fehler")?.remove();
    if (!text) return;
    const hinweis = Object.assign(document.createElement("p"), { className: "fehler", textContent: text });
    hinweis.setAttribute("role", "alert");
    eingabe.after(hinweis);
  };
  const speichern = async (mitFokus) => {
    if (fertig) return;
    if (eingabe.value.trim() === wert.trim()) {
      zurueck();
      if (mitFokus) knopf.focus();
      return;
    }
    fertig = true;
    eingabe.readOnly = true;
    const angaben = new URLSearchParams({ stand: person.dataset.stand, feld, nr, wert: eingabe.value });
    try {
      const antwort = await fetch(`${person.dataset.pfad}/feld`, { method: "POST", body: angaben });
      if (antwort.redirected) return location.reload();
      const text = await antwort.text();
      if (!antwort.ok) throw new Error(text);
      geaendert = true;
      const huelle = document.createElement("div");
      huelle.innerHTML = text;
      const neu = $("#person", huelle);
      person.replaceWith(neu);
      if (mitFokus) $(`[data-feld="${feld}"][data-nr="${nr}"]`, neu)?.focus();
    } catch (fehler) {
      fertig = false;
      eingabe.readOnly = false;
      melden(verstaendlich(fehler));
    }
  };
  eingabe.addEventListener("input", anpassen);
  eingabe.addEventListener("blur", () => speichern(false));
  eingabe.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      zurueck();
      knopf.focus();
    } else if (e.key === "Enter" && (!lang || e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      speichern(true);
    }
  });
}
document.addEventListener("click", (e) => {
  const knopf = e.target.closest("button[data-feld]");
  if (knopf) bearbeiten(knopf);
});
document.addEventListener("change", (e) => {
  if (e.target.matches("[data-sofort]") && e.target.files.length) e.target.form.submit();
});

// --- Formulare in der Personenansicht, ohne Seitenwechsel ---

document.addEventListener("submit", async (e) => {
  const formular = e.target.closest("#person form[data-teil]");
  if (!formular || e.defaultPrevented) return;
  e.preventDefault();
  const person = formular.closest("#person");
  formular.querySelector(".fehler")?.remove();
  const knopf = $("button", formular);
  knopf.disabled = true;
  try {
    const antwort = await fetch(formular.action, {
      method: "POST",
      body: new URLSearchParams(new FormData(formular)),
      headers: { "X-Teil": "person" },
    });
    if (new URL(antwort.url).pathname.startsWith("/anmelden")) return location.reload();
    const text = await antwort.text();
    if (!antwort.ok) throw new Error(text);
    geaendert = true;
    const huelle = document.createElement("div");
    huelle.innerHTML = text;
    person.replaceWith($("#person", huelle));
  } catch (fehler) {
    knopf.disabled = false;
    const hinweis = Object.assign(document.createElement("p"), { className: "fehler", textContent: verstaendlich(fehler) });
    hinweis.setAttribute("role", "alert");
    knopf.before(hinweis);
  }
});
document.addEventListener("toggle", (e) => {
  if (e.target.open && e.target.matches?.(".dazu details, .eintragszeile details")) {
    e.target.querySelector("input:not([type=hidden]), textarea")?.focus();
  }
}, true);
