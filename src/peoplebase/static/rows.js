// Rows for more numbers, emails and addresses. Without JavaScript there is one empty row of each.
document.addEventListener("click", (event) => {
  const more = event.target.closest("[data-more]");
  if (more) {
    const template = document.getElementById(`template-${more.dataset.more}`);
    const row = template.content.firstElementChild.cloneNode(true);
    document.getElementById(`rows-${more.dataset.more}`).append(row);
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
