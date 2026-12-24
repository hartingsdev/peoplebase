// Turns the pages into an app: open people without changing the page, search while typing, add to
// lists in place. Without JavaScript all links and forms keep working.
const $ = (selector, in_ = document) => in_.querySelector(selector);
const isWide = () => innerWidth > 900;
// All texts come from the server, in the language that is set. Without a connection fetch throws a TypeError.
const readable = (error) =>
  error instanceof TypeError ? document.body.dataset.noConnection : error.message;

// Requests still running, so that coming back to the page doesn't replace what they are about to show.
// One of low priority shows nothing, such as the network computed ahead, and doesn't count.
let running = 0;
{
  const plainFetch = window.fetch;
  window.fetch = (...details) => {
    if (details[1]?.priority === "low") return plainFetch(...details);
    running++;
    return plainFetch(...details).finally(() => running--);
  };
}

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
    for (const key of ["person", "layout-3-wide", "layout-3-narrow", "drawn-wide", "drawn-narrow", "ahead"]) storage.removeItem(key);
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
$("#sheet")?.addEventListener("close", () => {
  $("#sheet-content").replaceChildren(); // or what was folded out in there would still count as busy()
  if (changed) location.reload();
});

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
    $(".order", form.parentElement)?.replaceWith($(".order", fresh)); // its links keep what is searched for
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

/** The button or field that was used is gone with the old view. Without this, the keyboard starts at the
    top of the page again. */
function stayAt(person, heading) {
  const section = [...person.querySelectorAll("section")].find((s) => s.querySelector("h2")?.textContent === heading);
  let target = section?.querySelector(".add-relationship > summary, details[name=add] > summary")
    ?? section?.querySelector("summary, input:not([type=hidden]), button, a[href]");
  if (!target) {
    target = section?.querySelector("h2") ?? person.querySelector("h1");
    target.tabIndex = -1;
  }
  target.focus({ preventScroll: true });
}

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
      body: new URLSearchParams(new FormData(form, e.submitter)),
      headers: { "X-Fragment": "person" },
    });
    if (new URL(response.url).pathname.startsWith("/login")) return location.reload();
    const text = await response.text();
    if (!response.ok) throw new Error(text);
    changed = true;
    const wrapper = document.createElement("div");
    wrapper.innerHTML = text;
    const fresh = $("#person", wrapper);
    const heading = form.closest("section")?.querySelector("h2")?.textContent;
    person.replaceWith(fresh);
    // Facts and interests often come several at a time.
    if (form.matches(".quick-add")) $(`.quick-add.${form.kind.value} input[name=title]`, fresh).focus();
    else stayAt(fresh, heading);
    refreshAround();
  } catch (error) {
    button.disabled = false;
    const notice = Object.assign(document.createElement("p"), { className: "error", textContent: readable(error) });
    notice.setAttribute("role", "alert");
    button.before(notice);
  }
});
document.addEventListener("toggle", (e) => {
  if (e.target.open && e.target.matches?.(".add details, .entry-row details, .surroundings details, .moments > .older, .add-relationship")) {
    for (const picker of e.target.querySelectorAll(".people-picker")) showChosen(picker);
    e.target.querySelector("[role=combobox], select[name=kind], input:not([type=hidden], [type=radio], [type=checkbox]), textarea")?.focus();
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
    cancel(e.target.closest("details"));
  }
});
// Cancel and Escape leave a question or editor as if it had never been opened.
function cancel(details) {
  details.open = false;
  for (const form of details.querySelectorAll("form")) form.reset();
  $(":scope > summary", details).focus();
}
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || e.defaultPrevented) return;
  const details = e.target.closest?.("details[open]");
  if (!details?.querySelector(":scope [data-cancel]")) return;
  e.preventDefault(); // also keeps a window around it open
  cancel(details);
});
for (const details of document.querySelectorAll("details[open]:has(> dialog)")) openWindow(details);

// --- The person of a new relationship: type to find them, or to add somebody new ---

/** Puts a field with suggestions in front of the list. The list stays and is what gets sent. */
let suggestionLists = 0;
function personPicker(form) {
  const select = $("select[name=person]", form);
  if (!select || select.hidden) return;
  const people = [...select.options].slice(1);
  const label = select.closest("label"), list = document.createElement("ul");
  const chosen = select.value ? select.selectedOptions[0].textContent : null;
  const field = Object.assign(document.createElement("input"), {
    type: "text", role: "combobox", autocomplete: "off", required: true,
    defaultValue: chosen ?? "",
    placeholder: select.options[0].textContent,
  });
  field.setAttribute("aria-label", $(".visually-hidden", label).textContent);
  field.setAttribute("aria-expanded", "false");
  Object.assign(list, { className: "suggestions", hidden: true, id: `suggestions-${++suggestionLists}` });
  field.setAttribute("aria-controls", list.id);
  list.setAttribute("role", "listbox");
  let marked = -1, added;
  const mark = (i) => {
    marked = i;
    [...list.children].forEach((item, n) => item.setAttribute("aria-selected", n === i));
    if (list.children[i]) field.setAttribute("aria-activedescendant", list.children[i].id);
    else field.removeAttribute("aria-activedescendant");
    list.children[i]?.scrollIntoView({ block: "nearest" });
  };
  const close = () => {
    list.hidden = true;
    field.setAttribute("aria-expanded", "false");
    field.removeAttribute("aria-activedescendant");
  };
  const choose = (value, name) => {
    if (value.startsWith("new:")) {
      added ??= select.appendChild(document.createElement("option"));
      Object.assign(added, { value, textContent: name });
    }
    select.value = value;
    field.value = name;
    close();
  };
  const suggest = () => {
    const typed = field.value.trim(), words = simplified(typed).split(/\s+/);
    const found = people.filter((o) => words.every((word) => simplified(o.textContent).includes(word)))
      .map((o) => [o.value, o.textContent, o.textContent]);
    if (typed && !found.some(([, name]) => simplified(name) === simplified(typed)))
      found.push([`new:${typed}`, typed, select.dataset.new + typed]);
    list.replaceChildren(...found.map(([value, name, text], n) => {
      const item = Object.assign(document.createElement("li"), { textContent: text });
      item.setAttribute("role", "option");
      item.id = `${list.id}-${n}`;
      item.addEventListener("mousedown", (e) => e.preventDefault()); // the field keeps the focus
      item.addEventListener("click", () => choose(value, name));
      return item;
    }));
    list.hidden = !found.length;
    field.setAttribute("aria-expanded", !list.hidden);
    mark(typed ? 0 : -1);
  };
  field.addEventListener("input", () => {
    select.value = "";
    suggest();
  });
  field.addEventListener("focus", () => field.select()); // so that typing replaces who is already there
  field.addEventListener("click", suggest);
  field.addEventListener("keydown", (e) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      if (list.hidden) return suggest();
      mark(Math.min(Math.max(marked + (e.key === "ArrowDown" ? 1 : -1), 0), list.children.length - 1));
    } else if (e.key === "Enter" && !list.hidden && marked >= 0) {
      e.preventDefault();
      list.children[marked].click();
    } else if (e.key === "Escape" && !list.hidden) {
      e.preventDefault();
      close();
    }
  });
  field.addEventListener("blur", () => {
    // What was typed and not picked from the list still counts.
    if (!select.value && !list.hidden && marked >= 0) list.children[marked].click();
    close();
  });
  form.addEventListener("reset", () => {
    added?.remove();
    added = undefined;
    close();
  });
  select.hidden = true;
  select.required = false;
  $(".new-person", form).hidden = true;
  label.after(field, list);
}
/** Right away, not when the form is opened: nobody should see the list turn into a field.
    A person also appears without loading the page, in the list and on the network. */
function personPickers() {
  for (const form of document.querySelectorAll(".add-relationship form")) personPicker(form);
}
personPickers();
new MutationObserver(personPickers).observe(document.body, { childList: true, subtree: true });

// --- One top heading: beside a person, the heading of the list steps back ---

function rankHeadings() {
  const list = $(".list-header .title :is(h1, h2)"), tag = $("#detail #person") ? "H2" : "H1";
  if (!list || list.tagName === tag) return;
  const other = document.createElement(tag);
  other.replaceChildren(...list.childNodes);
  list.replaceWith(other);
}
if ($("#detail")) new MutationObserver(rankHeadings).observe($("#detail"), { childList: true, subtree: true });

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

// --- Coming back: what changed on a phone meanwhile appears, without disturbing anything ---

// Pages for reading mark the parts that may be replaced with data-refresh. Others are never fetched again:
// a form being filled in, or a password that is shown only once.
const AWAY = 30_000;
let leftAt = null;

/** Whether the person is in the middle of something that a fresh page would take away. */
function busy() {
  if (running || document.hidden) return true;
  if (document.activeElement?.matches("input, textarea, select, [contenteditable]")) return true;
  if ($("dialog:modal, details[open]:not(.day), .people-picker.open")) return true;
  if (getSelection()?.type === "Range") return true;
  return [...document.querySelectorAll("form:not([data-search])")].some((form) =>
    [...form.elements].some((field) =>
      field.type === "checkbox" || field.type === "radio" ? field.checked !== field.defaultChecked
        : field.tagName === "SELECT" ? changedChoice(field)
        : "defaultValue" in field && field.type !== "hidden" && field.type !== "file" ? field.value !== field.defaultValue
        : field.type === "file" && field.files.length > 0));
}

/** Without a preselected option a list shows its first one. */
function changedChoice(select) {
  const chosen = [...select.options].map((option) => option.defaultSelected);
  if (!select.multiple && !chosen.includes(true) && chosen.length) chosen[0] = true;
  return [...select.options].some((option, i) => option.selected !== chosen[i]);
}

/** The address of this page. The search typed into the list counts, not the one it was loaded with. */
function currentUrl() {
  const url = new URL(location.href);
  const search = $("form[data-search]:not([data-popup]) [name=search]");
  if (search) search.value.trim() ? url.searchParams.set("search", search.value) : url.searchParams.delete("search");
  return url;
}

/** Replaces parts and the menu with those of a fresh page. Scrolling and focus stay where they are. */
function showFresh(fresh, parts) {
  const scrolled = [document.scrollingElement, $("main"), ...parts].map((e) => [e, e.scrollTop]);
  const focused = document.activeElement?.closest("[data-refresh]") && document.activeElement.getAttribute("href");
  for (const part of parts) part.replaceChildren(...$(`[data-refresh="${part.dataset.refresh}"]`, fresh).childNodes);
  refreshMenu(fresh);
  for (const [element, top] of scrolled) element.scrollTop = top;
  if (focused) $(`[data-refresh] [href="${CSS.escape(focused)}"]`)?.focus({ preventScroll: true });
}

/** After a change in the person view: the list beside it and the numbers in the menu follow. */
async function refreshAround() {
  const before = location.href;
  let text;
  try { text = await fetchPage(currentUrl()); } catch { return; } // saved, the next page shows it
  if (location.href !== before) return refreshAround(); // someone else is open now
  const fresh = new DOMParser().parseFromString(text, "text/html");
  showFresh(fresh, [...document.querySelectorAll('[data-refresh="list"]')]);
}

/** Whether a fresh page can be shown now. If it only has to wait, the refresh stays due. */
function mayRefresh() {
  if (running) setTimeout(refresh, 200); // what is still on its way goes first
  else if (document.hidden) leftAt = 0; // whenever the page is seen again
  else if ($("#sheet")?.open) $("#sheet").addEventListener("close", refresh, { once: true });
  else return !busy();
  return false;
}

async function refresh() {
  if (!mayRefresh()) return;
  const url = currentUrl();
  const before = location.href;
  const text = await fetchPage(url);
  if (!mayRefresh()) return; // something started meanwhile, that wins
  if (location.href !== before) return refresh(); // someone else is open now
  const fresh = new DOMParser().parseFromString(text, "text/html");
  const parts = [...document.querySelectorAll("[data-refresh]")];
  if (parts.some((part) => !$(`[data-refresh="${part.dataset.refresh}"]`, fresh))) return location.reload();

  showFresh(fresh, parts);
  const person = $("#person:not(#sheet *)");
  if (person) document.title = `${person.ariaLabel} · Peoplebase`;
}

/** The numbers and circles in the menu. The button that folds the circles stays, it remembers its state. */
function refreshMenu(fresh) {
  for (const group of document.querySelectorAll(".sidebar :is(.primary-nav, .more-nav, .bottom)")) {
    const now = $(`.sidebar .${group.classList[0]}`, fresh);
    if (!now) continue;
    const toggle = $("#circles-toggle", group);
    if (toggle) $("#circles-toggle", now)?.replaceWith(toggle);
    group.replaceChildren(...now.childNodes);
  }
  const folded = document.documentElement.dataset.menu === "folded";
  for (const item of document.querySelectorAll(".sidebar .nav-item")) item.title = folded ? $("span", item).textContent : "";
  rememberPerson($("#person:not(#sheet *)")?.dataset.path.split("/").pop() ?? (() => {
    try { return sessionStorage.getItem("person"); } catch { return null; }
  })());
}

if ($("[data-refresh]")) {
  const leave = () => (leftAt ??= Date.now());
  const comeBack = () => {
    if (document.hidden || leftAt === null) return;
    const away = Date.now() - leftAt;
    leftAt = null;
    if (away >= AWAY) refresh();
  };
  addEventListener("blur", leave);
  addEventListener("focus", comeBack);
  document.addEventListener("visibilitychange", () => (document.hidden ? leave() : comeBack()));
}

// A long group of relationships shows five; the button below it shows the rest and hides it again.
document.addEventListener("click", (event) => {
  const button = event.target.closest(".more-people");
  if (!button) return;
  const open = document.getElementById(button.getAttribute("aria-controls")).classList.toggle("open");
  button.setAttribute("aria-expanded", String(open));
  button.textContent = open ? button.dataset.fewer : button.dataset.more;
});

// --- After saving: the message gets the focus, so that it is read out and the keyboard goes on from there ---

const done = $(".success[role=status]");
if (done && document.activeElement === document.body) {
  done.tabIndex = -1;
  done.focus({ preventScroll: true });
}
