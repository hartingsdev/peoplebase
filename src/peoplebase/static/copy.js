// Zeigt die Tasten zum Kopieren nur dort, wo der Browser das kann.
if (navigator.clipboard) {
  for (const taste of document.querySelectorAll("[data-kopieren]")) {
    const text = taste.textContent;
    taste.hidden = false;
    taste.addEventListener("click", async () => {
      await navigator.clipboard.writeText(taste.previousElementSibling.textContent);
      taste.textContent = taste.dataset.kopiert;
      setTimeout(() => (taste.textContent = text), 2000);
    });
  }
}
