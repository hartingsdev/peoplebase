// Rows for more numbers, emails and addresses. Without JavaScript there is one empty row of each.
document.addEventListener("click", (event) => {
  const more = event.target.closest("[data-more]");
  if (more) {
    const template = document.getElementById(`template-${more.dataset.more}`);
    const row = template.content.firstElementChild.cloneNode(true);
    document.getElementById(`rows-${more.dataset.more}`).append(row);
    row.querySelector("input, textarea").focus();
  }
  const removeButton = event.target.closest("[data-remove]");
  if (removeButton) {
    const group = removeButton.closest("fieldset");
    removeButton.closest("[data-row]").remove();
    group.querySelector("[data-more]").focus();
  }
});
