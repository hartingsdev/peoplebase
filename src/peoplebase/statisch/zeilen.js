// Zeilen für weitere Nummern, E-Mails und Adressen. Ohne JavaScript bleibt je eine leere Zeile.
document.addEventListener("click", (ereignis) => {
  const mehr = ereignis.target.closest("[data-mehr]");
  if (mehr) {
    const vorlage = document.getElementById(`vorlage-${mehr.dataset.mehr}`);
    const zeile = vorlage.content.firstElementChild.cloneNode(true);
    document.getElementById(`zeilen-${mehr.dataset.mehr}`).append(zeile);
    zeile.querySelector("input, textarea").focus();
  }
  const weg = ereignis.target.closest("[data-weg]");
  if (weg) {
    const gruppe = weg.closest("fieldset");
    weg.closest("[data-zeile]").remove();
    gruppe.querySelector("[data-mehr]").focus();
  }
});
