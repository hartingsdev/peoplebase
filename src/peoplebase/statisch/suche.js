// Sucht beim Tippen. Ohne JavaScript oder bei einem Fehler bleibt die Taste „Suchen“.
const formular = document.querySelector(".suche");
const feld = formular.elements.suche;
let warten, laufend;

async function suchen() {
  const suche = feld.value.trim();
  const adresse = suche ? `/?${new URLSearchParams({ suche })}` : "/";
  laufend?.abort();
  laufend = new AbortController();
  try {
    const antwort = await fetch(adresse, { signal: laufend.signal });
    if (!antwort.ok) return;
    const neu = new DOMParser().parseFromString(await antwort.text(), "text/html");
    for (const id of ["anzahl", "ergebnis"]) {
      document.getElementById(id).replaceChildren(...neu.getElementById(id).childNodes);
    }
    document.getElementById("bald")?.toggleAttribute("hidden", suche !== "");
    history.replaceState(null, "", adresse);
  } catch {
    // Abgebrochen oder ohne Verbindung: Die alte Liste bleibt stehen.
  }
}

feld.addEventListener("input", () => {
  clearTimeout(warten);
  warten = setTimeout(suchen, 150);
});
