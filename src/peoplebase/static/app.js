// Turns the pages into an app: open people without changing the page, search while typing, change
// values in place. Without JavaScript all links and forms keep working.
const $ = (selector, in_ = document) => in_.querySelector(selector);
const isWide = () => innerWidth > 900;
// All texts come from the server, in the language that is set. Without a connection fetch throws a TypeError.
const readable = (error) =>
  error instanceof TypeError ? document.body.dataset.noConnection : error.message;

async function fetchPage(url, headers = {}) {
  const response = await fetch(url, { headers });
  if (response.redirected || !response.ok) {
    location.href = url; // signed out or no longer there: the full page explains it
    return new Promise(() => {});
  }
  return response.text();
}

// --- Somebody else has signed in: nothing of the last person stays ---

const { account } = document.body.dataset;
if (account) for (const which of ["localStorage", "sessionStorage"]) {
  try {
    const storage = window[which];
    if (storage.getItem("account") === account) continue;
    for (const key of ["person", "layout-3-wide", "layout-3-narrow"]) storage.removeItem(key);
    storage.setItem("account", account);
  } catch { /* nothing is remembered then */ }
}

// --- The selected person stays selected when changing tabs ---

/** Remembers who is open, for this browser tab only, and makes the tabs lead there. */
function rememberPerson(slug) {
  try { slug ? sessionStorage.setItem("person", slug) : sessionStorage.removeItem("person"); } catch { /* then not */ }
  const [people, network] = [$('.primary-nav [data-tab="people"]'), $('.primary-nav [data-tab="network"]')];
  // The tab one is in always leads back to everyone.
  if (people) people.href = slug && !document.body.classList.contains("people") ? `/contacts/${slug}` : "/people";
  if (network) network.href = slug && !document.body.classList.contains("network-page") ? `/network?person=${slug}` : "/network";
}
{
  const open = $("#person")?.dataset.path.split("/").pop();
  let saved = null;
  try { saved = sessionStorage.getItem("person"); } catch { /* nobody then */ }
  const everyone = document.body.classList.contains("message-page") || (location.pathname === "/people" && !location.search);
  rememberPerson(open ?? (everyone ? null : saved));
}

// --- Opening people ---

const fetchPerson = (url) => fetchPage(url, { "X-Fragment": "person" });

async function openInPeople(link) {
  $("#detail").innerHTML = await fetchPerson(link.href);
  history.pushState(null, "", link.href);
  rememberPerson($("#person").dataset.path.split("/").pop());
  document.body.classList.add("with-person");
  document.title = `${$("#person").ariaLabel} · Peoplebase`;
  const path = new URL(link.href).pathname;
  for (const item of document.querySelectorAll(".list-item")) {
    item.toggleAttribute("aria-current", new URL(item.href).pathname === path);
    if (item.hasAttribute("aria-current")) item.setAttribute("aria-current", "true");
  }
  $("#detail").scrollTo(0, 0);
  if (!isWide()) scrollTo(0, 0);
}

let changed = false;
async function openAsSheet(link) {
  const sheet = $("#sheet");
  $("#sheet-content").innerHTML = await fetchPerson(link.href);
  rememberPerson($("#person", sheet).dataset.path.split("/").pop());
  sheet.scrollTo(0, 0);
  if (!sheet.open) sheet.showModal();
}

document.addEventListener("click", async (e) => {
  if (e.defaultPrevented || e.button || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
  const person = e.target.closest("a[data-person]");
  if (person && !$("#network")) {
    if ($("#detail")) {
      e.preventDefault();
      await openInPeople(person);
    } else if ($("#sheet") && isWide()) {
      e.preventDefault();
      await openAsSheet(person);
    }
    return;
  }
  if (e.target.closest("#sheet .close") || e.target.id === "sheet") $("#sheet").close();
  for (const menu of document.querySelectorAll(".menu[open]")) {
    if (!menu.contains(e.target)) menu.open = false;
  }
});
addEventListener("popstate", () => location.reload());
$("#sheet")?.addEventListener("close", () => changed && location.reload());

// --- Searching ---

for (const form of document.querySelectorAll("form[data-search]")) {
  const target = $(form.dataset.search);
  const isPopup = "popup" in form.dataset; // the results appear below the field, and only while searching
  const input = form.elements.search;
  let timer, latestRun = 0;
  const runSearch = async () => {
    const thisRun = ++latestRun;
    const empty = !input.value.trim();
    if (isPopup && empty) return (target.hidden = true);
    const url = `${form.action}?${new URLSearchParams(new FormData(form))}`;
    const fresh = new DOMParser().parseFromString(await fetchPage(url), "text/html");
    if (thisRun !== latestRun) return;
    target.replaceChildren(...$("#results", fresh).childNodes);
    if (isPopup) target.hidden = false;
  };
  if (isPopup) {
    const close = () => {
      latestRun++;
      target.hidden = true;
    };
    form.addEventListener("keydown", (e) => {
      if (e.key === "Escape") close();
    });
    document.addEventListener("click", (e) => {
      if (!form.contains(e.target) || e.target.closest("a[data-person]")) close();
    });
    input.addEventListener("focus", () => input.value.trim() && runSearch());
  }
  input.addEventListener("input", () => {
    clearTimeout(timer);
    timer = setTimeout(runSearch, 120);
  });
  // Enter opens the first result, the arrow keys move through the list.
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    clearTimeout(timer);
    await runSearch();
    const first = $("a[data-person]", target);
    if (isPopup) target.hidden = true;
    first?.click();
  });
}
document.addEventListener("keydown", (e) => {
  const typing = e.target.closest?.("input, textarea, select");
  if (e.key === "/" && !typing && !e.ctrlKey && !e.metaKey) {
    e.preventDefault();
    $("input[type=search]")?.focus();
  }
  const list = $("#results:not([hidden])");
  if (!list || !["ArrowDown", "ArrowUp"].includes(e.key)) return;
  if (typing && typing.type !== "search") return;
  const items = [...list.querySelectorAll("a[data-person]")];
  const now = items.indexOf(document.activeElement);
  if (now < 0 && !typing) return;
  e.preventDefault();
  const next = now + (e.key === "ArrowDown" ? 1 : -1);
  (items[next] ?? (next < 0 ? $("input[type=search]") : items[now]))?.focus();
});

// --- Changing values in place ---

function edit(button) {
  const { field, index, type, value } = button.dataset;
  const long = "long" in button.dataset;
  const person = button.closest("#person");
  const input = document.createElement(long ? "textarea" : "input");
  // type="email" would rewrite addresses with umlauts and refuse unusual ones.
  if (type === "email") input.inputMode = "email";
  else if (!long) input.type = type;
  input.value = value;
  const before = input.value.trim(); // without line breaks, for example
  input.className = "input";
  input.setAttribute("aria-label", button.dataset.name);
  input.autocomplete = "off";
  button.replaceWith(input);
  const fitHeight = () => {
    if (!long) return;
    input.style.height = "auto";
    input.style.height = `${input.scrollHeight + 2}px`;
  };
  fitHeight();
  input.focus();
  let finished = false;

  const back = () => {
    finished = true;
    showError();
    input.replaceWith(button);
  };
  const showError = (text) => {
    input.parentNode?.querySelector(".error")?.remove();
    if (!text) return;
    const notice = Object.assign(document.createElement("p"), { className: "error", textContent: text });
    notice.setAttribute("role", "alert");
    input.after(notice);
  };
  const save = async (keepFocus) => {
    if (finished) return;
    if (input.value.trim() === before) {
      back();
      if (keepFocus) button.focus();
      return;
    }
    finished = true;
    input.readOnly = true;
    const details = new URLSearchParams({ version: person.dataset.version, field, index, value: input.value });
    try {
      const response = await fetch(`${person.dataset.path}/field`, { method: "POST", body: details });
      if (response.redirected) return location.reload();
      const text = await response.text();
      if (!response.ok) throw new Error(text);
      changed = true;
      const wrapper = document.createElement("div");
      wrapper.innerHTML = text;
      const fresh = $("#person", wrapper);
      person.replaceWith(fresh);
      if (keepFocus) $(`[data-field="${field}"][data-index="${index}"]`, fresh)?.focus();
    } catch (error) {
      finished = false;
      input.readOnly = false;
      showError(readable(error));
    }
  };
  input.addEventListener("input", fitHeight);
  input.addEventListener("blur", () => save(false));
  input.addEventListener("keydown", (e) => {
    if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      back();
      button.focus();
    } else if (e.key === "Enter" && (!long || e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      save(true);
    }
  });
}
document.addEventListener("click", (e) => {
  const button = e.target.closest("button[data-field]");
  if (button) edit(button);
});
document.addEventListener("change", (e) => {
  if (e.target.matches("[data-autosubmit]") && e.target.files.length) e.target.form.submit();
});

// --- Forms in the person view, without changing the page ---

document.addEventListener("submit", async (e) => {
  const form = e.target.closest("#person form[data-fragment]");
  if (!form || e.defaultPrevented) return;
  e.preventDefault();
  const person = form.closest("#person");
  form.querySelector(".error")?.remove();
  const button = $("button", form);
  button.disabled = true;
  try {
    const response = await fetch(form.action, {
      method: "POST",
      body: new URLSearchParams(new FormData(form)),
      headers: { "X-Fragment": "person" },
    });
    if (new URL(response.url).pathname.startsWith("/login")) return location.reload();
    const text = await response.text();
    if (!response.ok) throw new Error(text);
    changed = true;
    const wrapper = document.createElement("div");
    wrapper.innerHTML = text;
    person.replaceWith($("#person", wrapper));
  } catch (error) {
    button.disabled = false;
    const notice = Object.assign(document.createElement("p"), { className: "error", textContent: readable(error) });
    notice.setAttribute("role", "alert");
    button.before(notice);
  }
});
document.addEventListener("toggle", (e) => {
  if (e.target.open && e.target.matches?.(".add details, .entry-row details, .surroundings details, .moments > .older")) {
    for (const picker of e.target.querySelectorAll(".people-picker")) showChosen(picker);
    e.target.querySelector("input:not([type=hidden], [type=radio], [type=checkbox]), textarea")?.focus();
  }
}, true);

// --- Windows: a <details> with a <dialog> in it opens as one ---

function openWindow(details) {
  const dialog = $(":scope > dialog", details);
  details.open = true;
  dialog.removeAttribute("open"); // that is for browsers without JavaScript
  dialog.showModal();
  for (const picker of dialog.querySelectorAll(".people-picker")) showChosen(picker);
  $("input:not([type=hidden], [type=radio], [type=checkbox])", dialog)?.focus();
  dialog.addEventListener("close", () => {
    for (const picker of dialog.querySelectorAll(".people-picker.open")) showPeople(picker, false);
    details.open = false;
  }, { once: true });
}
document.addEventListener("click", (e) => {
  const details = e.target.closest("summary")?.parentElement;
  if (details?.matches(":has(> dialog)")) {
    e.preventDefault();
    openWindow(details);
  } else if (e.target.closest("[data-close]") || e.target.matches("dialog.window")) e.target.closest("dialog").close();
  else if (e.target.closest("[data-cancel]")) {
    // Without JavaScript the link loads the page again, which closes the question too.
    e.preventDefault();
    e.target.closest("details").open = false;
  }
});
for (const details of document.querySelectorAll("details[open]:has(> dialog)")) openWindow(details);

// --- Choosing people for a moment: a field with the chosen ones, and a list that can be filtered ---

const simplified = (text) => text.normalize("NFKD").replace(/\p{M}/gu, "").toLowerCase();
const pickerOf = (e) => e.target.closest?.(".people-picker");
const matches = (picker) => [...picker.querySelectorAll(".people label:not([hidden])")];
function markOption(picker, option) {
  for (const label of picker.querySelectorAll(".marked")) label.classList.remove("marked");
  option?.classList.add("marked");
  option?.scrollIntoView({ block: "nearest" });
}
function showPeople(picker, open) {
  picker.classList.toggle("open", open);
  const search = $("[type=search]", picker);
  search.setAttribute("aria-expanded", open);
  if (!open && search.value) search.value = "";
  const words = simplified(search.value).split(/\s+/);
  for (const label of picker.querySelectorAll(".people label"))
    label.hidden = !words.every((word) => simplified(label.textContent).includes(word));
  const found = matches(picker);
  $(".nobody", picker).hidden = found.length > 0;
  const list = $(".people", picker);
  if (list.matches(":popover-open") !== open) open ? list.showPopover() : list.hidePopover();
  if (open) placeList(picker);
  markOption(picker, open && search.value ? found[0] : null);
}
/** The list lies over everything else, below the field, or above it where there is more room. */
function placeList(picker) {
  const { left, width, top, bottom } = $(".picker-field", picker).getBoundingClientRect(), gap = 6, edge = 10;
  const below = innerHeight - bottom - gap - edge, above = top - gap - edge, upwards = below < 200 && above > below;
  Object.assign($(".people", picker).style, {
    left: `${left}px`,
    width: `${width}px`,
    maxHeight: `${Math.min(260, upwards ? above : below)}px`,
    top: upwards ? "auto" : `${bottom + gap}px`,
    bottom: upwards ? `${innerHeight - top + gap}px` : "auto",
  });
}
for (const type of ["scroll", "resize"])
  addEventListener(type, (e) => {
    const picker = $(".people-picker.open");
    if (picker && !e.target.closest?.(".people")) placeList(picker);
  }, true);
/** Shows who is ticked as a row of buttons in the field. */
function showChosen(picker) {
  $(".picker-field", picker).hidden = false;
  $(".people", picker).popover = "manual"; // a layer of its own, which no window cuts off
  $(".chosen", picker).replaceChildren(...[...picker.querySelectorAll(".people :checked")].map((box) => {
    const button = Object.assign(document.createElement("button"), { type: "button", textContent: box.parentElement.textContent });
    button.addEventListener("click", () => {
      box.checked = false;
      showChosen(picker);
      $("[type=search]", picker).focus();
    });
    return button;
  }));
}
function choose(picker, option) {
  if (option) $("input", option).click(); // the change event does the rest
}
// The field keeps the focus while the mouse chooses in the list.
document.addEventListener("mousedown", (e) => {
  if (e.target.closest?.(".people-picker.open .people")) e.preventDefault();
});
document.addEventListener("click", (e) => {
  if (!e.target.isConnected) return; // somebody was just taken out, that button is gone
  const picker = pickerOf(e);
  for (const other of document.querySelectorAll(".people-picker.open")) if (other !== picker) showPeople(other, false);
  if (!picker || !e.target.closest(".picker-field") || e.target.closest("button")) return;
  $("[type=search]", picker).focus();
  if (!picker.classList.contains("open")) showPeople(picker, true);
});
document.addEventListener("input", (e) => {
  if (e.target.matches(".people-picker [type=search]")) showPeople(pickerOf(e), true);
});
document.addEventListener("change", (e) => {
  if (!e.target.matches(".people-picker [type=checkbox]")) return;
  const picker = pickerOf(e), search = $("[type=search]", picker);
  showChosen(picker);
  search.value = "";
  search.focus();
  showPeople(picker, true);
});
document.addEventListener("keydown", (e) => {
  const picker = e.target.matches?.(".people-picker [type=search]") && pickerOf(e);
  if (!picker) return;
  const open = picker.classList.contains("open"), found = matches(picker), marked = found.indexOf($(".marked", picker));
  if (e.key === "Tab") showPeople(picker, false);
  else if (e.key === "Escape" && open && !picker.closest("dialog")) {
    e.stopPropagation();
    showPeople(picker, false);
  } else if (e.key === "Enter") {
    e.preventDefault(); // never sends the form
    if (open) choose(picker, found[marked]);
  } else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    if (!open) showPeople(picker, true);
    else markOption(picker, found[Math.min(found.length - 1, Math.max(0, marked + (e.key === "ArrowDown" ? 1 : -1)))]);
  } else if (e.key === "Backspace" && !e.target.value) {
    $(".chosen button:last-child", picker)?.click();
  }
});

// Escape in a window closes the open list first. The browser asks with `cancel` before it closes a window.
document.addEventListener("cancel", (e) => {
  const picker = $(".people-picker.open", e.target);
  if (!picker) return;
  e.preventDefault();
  showPeople(picker, false);
}, true);

// --- Start page: pointing at a face shows the line it belongs to, and the other way round ---

for (const [type, on] of [["mouseover", true], ["mouseout", false], ["focusin", true], ["focusout", false]])
  $("body.home main")?.addEventListener(type, (e) => {
    const key = e.target.closest?.("[data-key]")?.dataset.key;
    for (const part of document.querySelectorAll(".lit")) part.classList.remove("lit");
    if (key && on) for (const part of document.querySelectorAll(`[data-key="${CSS.escape(key)}"]`)) part.classList.add("lit");
  });
