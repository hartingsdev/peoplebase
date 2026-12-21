// The type of an entry is a selection like the others, with a way to type one's own. The text field
// stays in the form and holds the value. Without JavaScript it is all there is.
function selectType(input) {
  const suggestions = [...document.getElementById(input.getAttribute("list")).querySelectorAll("option")];
  const select = document.createElement("select");
  const add = (text, value = text) => select.add(new Option(text, value));
  const values = ["", ...suggestions.map((option) => option.value)];
  if (!values.includes(input.value)) values.push(input.value);
  for (const value of values) add(value);
  add(input.dataset.own);
  const own = select.options[select.options.length - 1];
  let chosen = input.value;
  select.value = chosen;
  input.before(select); // first in the label, so the label names the selection
  input.removeAttribute("list");
  input.setAttribute("aria-label", input.closest("label").querySelector(".caption").textContent);
  input.hidden = true;

  const typing = (on) => {
    select.hidden = on;
    input.hidden = !on;
  };
  // Back to the selection, with what was typed or what was chosen before.
  const finish = (value) => {
    chosen = value || chosen;
    if (![...select.options].some((option) => option !== own && option.value === chosen))
      select.add(new Option(chosen), own);
    input.value = select.value = chosen;
    typing(false);
  };
  select.addEventListener("change", () => {
    if (!own.selected) return (input.value = chosen = select.value);
    input.value = "";
    typing(true);
    input.focus();
  });
  input.addEventListener("blur", () => !input.hidden && finish(input.value.trim()));
  input.addEventListener("keydown", (e) => {
    if (e.key === "Enter") input.value ||= chosen;
    if (e.key !== "Escape") return;
    e.preventDefault();
    finish(chosen);
    select.focus();
  });
}
document.querySelectorAll("[data-type-field]").forEach(selectType);

// Rows for more numbers, emails and addresses. Without JavaScript there is one empty row of each.
document.addEventListener("click", (event) => {
  const more = event.target.closest("[data-more]");
  if (more) {
    const template = document.getElementById(`template-${more.dataset.more}`);
    const row = template.content.firstElementChild.cloneNode(true);
    document.getElementById(`rows-${more.dataset.more}`).append(row);
    selectType(row.querySelector("[data-type-field]"));
    row.querySelector(".value input, textarea").focus();
  }
  const removeButton = event.target.closest("[data-remove]");
  if (removeButton) {
    const group = removeButton.closest("fieldset, details");
    removeButton.closest("[data-row]").remove();
    group.querySelector("[data-more]").focus();
  }
});

// A new circle appears right away and is chosen. Several can be added one after the other. What is
// still in the field counts too when saving.
const circleField = document.querySelector("[name=new_circle]");
if (circleField) {
  const addButton = document.querySelector("[data-add-circle]"), selection = document.querySelector("#circles .selection");
  const add = () => {
    const name = circleField.value.trim().replace(/\s+/g, " ");
    circleField.value = "";
    circleField.focus();
    if (!name) return;
    const boxes = [...selection.querySelectorAll("input")];
    const existing = boxes.find((box) => box.value.toLowerCase() === name.toLowerCase());
    if (existing) { existing.checked = true; return; }
    const label = selection.querySelector("label").cloneNode(true);
    Object.assign(label.querySelector("input"), { value: name, checked: true });
    label.querySelector("span").textContent = name;
    selection.append(label);
  };
  addButton.hidden = false;
  addButton.addEventListener("click", add);
  circleField.addEventListener("keydown", (e) => {
    if (e.key !== "Enter" || !circleField.value.trim()) return;
    e.preventDefault();
    add();
  });
}

// A link to a part of the form opens it, even if it is folded.
const part = document.getElementById(location.hash.slice(1));
if (part?.matches("details")) {
  part.open = true;
  part.scrollIntoView();
}

// The title follows the name being typed, the way it will be saved: the full name, else the company.
const title = document.querySelector("h1[data-title]");
if (title) {
  const form = document.getElementById("contact-form");
  const value = (name) => form.elements[name].value.trim();
  form.addEventListener("input", () => {
    const name = ["first_name", "middle_name", "last_name"].map(value).filter(Boolean).join(" ") || value("company");
    title.textContent = name ? title.dataset.title.replace("{name}", name) : title.dataset.untitled;
  });
}

// Born and died belong together in one card. Its title says so once the person is deceased.
const lifeDates = document.querySelector("#birthday legend[data-deceased]");
document.querySelector("input[name=deceased]")?.addEventListener("change", (e) => {
  lifeDates.textContent = e.target.checked ? lifeDates.dataset.deceased : lifeDates.dataset.alive;
});
