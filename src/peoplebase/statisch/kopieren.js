// Zeigt die Tasten „Kopieren“ nur dort, wo der Browser das kann.
if (navigator.clipboard) {
  for (const taste of document.querySelectorAll("[data-kopieren]")) {
    taste.hidden = false;
    taste.addEventListener("click", async () => {
      await navigator.clipboard.writeText(taste.previousElementSibling.textContent);
      taste.textContent = "Kopiert";
      setTimeout(() => (taste.textContent = "Kopieren"), 2000);
    });
  }
}
