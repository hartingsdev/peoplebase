// Whether the menu at the side is folded, and the circles in it. Runs before the page is drawn, so that nothing jumps.
// Wide and narrow windows each remember their own state. Without JavaScript the menu is open.
{
  const isNarrow = matchMedia("(max-width: 1180px)");
  const storageKey = () => (isNarrow.matches ? "menu-narrow" : "menu-wide");
  const isOpen = () => {
    let saved = null;
    try { saved = localStorage.getItem(storageKey()); } catch { /* then the default applies */ }
    return saved ? saved === "open" : !isNarrow.matches;
  };
  const circlesOpen = () => {
    try { return localStorage.getItem("menu-circles") !== "folded"; } catch { return true; }
  };
  const apply = () => {
    document.documentElement.dataset.circles = circlesOpen() ? "open" : "folded";
    document.getElementById("circles-toggle")?.setAttribute("aria-expanded", circlesOpen());
    document.documentElement.dataset.menu = isOpen() ? "open" : "folded";
    const button = document.getElementById("menu-toggle");
    if (!button) return;
    button.hidden = false;
    button.setAttribute("aria-expanded", isOpen());
    button.setAttribute("aria-label", isOpen() ? button.dataset.fold : button.dataset.unfold);
    button.title = button.getAttribute("aria-label");
    for (const item of document.querySelectorAll(".sidebar .nav-item"))
      item.title = isOpen() ? "" : item.querySelector("span").textContent;
  };
  apply();
  isNarrow.addEventListener("change", apply);
  addEventListener("DOMContentLoaded", () => {
    apply();
    document.getElementById("circles-toggle")?.addEventListener("click", () => {
      try { localStorage.setItem("menu-circles", circlesOpen() ? "folded" : "open"); } catch { return; }
      apply();
    });
    document.getElementById("menu-toggle")?.addEventListener("click", () => {
      try { localStorage.setItem(storageKey(), isOpen() ? "folded" : "open"); } catch { return; }
      apply();
      dispatchEvent(new Event("resize")); // the network uses the new space
    });
  });
}
