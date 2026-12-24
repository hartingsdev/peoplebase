// "Feedback" in the menu opens a window over the page one is on. Without JavaScript it is a page of its own.
{
  let dialog;

  const show = (html) => {
    dialog.innerHTML = html;
    dialog.querySelector("[data-close]").hidden = false;
  };

  const load = async (url, options = {}) => {
    // Signed out, the way leads to the sign-in service, which a script may not follow.
    const response = await fetch(url, { ...options, headers: { "X-Fragment": "feedback" }, redirect: "manual" });
    if (response.type === "opaqueredirect") throw new Error(dialog.querySelector("form")?.dataset.signedOut);
    const text = await response.text();
    if (!text.includes('class="feedback"')) throw new Error(text);
    show(text);
  };

  const fail = (error) => {
    dialog.querySelector(".error")?.remove();
    const message = error instanceof TypeError ? document.body.dataset.noConnection : error.message;
    const notice = Object.assign(document.createElement("p"), { className: "error", textContent: message });
    notice.setAttribute("role", "alert");
    dialog.querySelector("header")?.after(notice);
  };

  document.addEventListener("click", async (e) => {
    const link = e.target.closest?.("a[data-feedback]");
    if (!link || e.button || e.metaKey || e.ctrlKey || e.shiftKey || document.querySelector("main .feedback")) return;
    e.preventDefault();
    if (!dialog) {
      dialog = Object.assign(document.createElement("dialog"), { id: "feedback" });
      dialog.setAttribute("aria-labelledby", "feedback-title");
      document.body.append(dialog);
    }
    // What was typed and not sent yet is still there.
    if (!dialog.firstElementChild || dialog.querySelector('[data-step="done"]')) {
      try {
        await load(link.href);
      } catch {
        return location.assign(link.href);
      }
    }
    dialog.showModal();
  });

  document.addEventListener("submit", async (e) => {
    const form = e.target.closest("#feedback form");
    if (!form) return;
    e.preventDefault();
    const body = new URLSearchParams(new FormData(form, e.submitter));
    const buttons = form.querySelectorAll("button");
    buttons.forEach((button) => (button.disabled = true));
    try {
      await load(form.action, { method: "POST", body });
      dialog.scrollTop = 0;
      if (!dialog.querySelector(".error")) dialog.querySelector("#feedback-title").focus();
    } catch (error) {
      buttons.forEach((button) => (button.disabled = false));
      fail(error);
    }
  });
}
