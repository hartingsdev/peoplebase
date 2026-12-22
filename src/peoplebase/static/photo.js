// Adds cropping to the photo window: move and zoom the picture under a round opening, then upload the
// square that is visible. Without this file the chosen picture is uploaded as it is.
{
  const SAVED = 512; // the server keeps nothing bigger
  const crops = new WeakMap(); // window -> what is being cropped
  const part = (window_, selector) => window_.querySelector(selector);

  function prepare(window_) {
    part(window_, ".photo-upload").hidden = true; // choosing a picture leads on by itself
    part(window_, ".photo-choose .photo-hint").hidden = false;
  }

  function showChoice(window_) {
    part(window_, ".photo-crop").hidden = true;
    part(window_, ".photo-choose").hidden = false;
    part(window_, "[type=file]").value = "";
    crops.delete(window_);
  }

  async function load(window_, file) {
    if (!file) return;
    const input = part(window_, "[type=file]");
    let image;
    try {
      image = await createImageBitmap(file);
    } catch {
      // The server says what is wrong with it.
      const files = new DataTransfer();
      files.items.add(file);
      input.files = files.files;
      return send(input.form);
    }
    crops.set(window_, { image, zoom: 1, x: image.width / 2, y: image.height / 2 });
    part(window_, ".photo-choose").hidden = true;
    part(window_, ".photo-crop").hidden = false;
    part(window_, ".photo-zoom input").value = 1;
    draw(window_);
    part(window_, "canvas").focus();
  }

  /** The square of the picture that is visible, never beyond its edges. */
  function visible(crop) {
    const { image } = crop;
    const side = Math.min(image.width, image.height) / crop.zoom;
    crop.x = Math.min(image.width - side / 2, Math.max(side / 2, crop.x));
    crop.y = Math.min(image.height - side / 2, Math.max(side / 2, crop.y));
    return [crop.x - side / 2, crop.y - side / 2, side, side];
  }

  function paint(canvas, crop) {
    const g = canvas.getContext("2d");
    g.fillStyle = "#fff"; // behind transparent pictures
    g.fillRect(0, 0, canvas.width, canvas.height);
    g.imageSmoothingQuality = "high";
    g.drawImage(crop.image, ...visible(crop), 0, 0, canvas.width, canvas.height);
    return g;
  }

  function draw(window_) {
    const canvas = part(window_, "canvas"), middle = canvas.width / 2;
    const g = paint(canvas, crops.get(window_));
    g.fillStyle = "#0008";
    g.beginPath();
    g.rect(0, 0, canvas.width, canvas.height);
    g.moveTo(canvas.width, middle);
    g.arc(middle, middle, middle, 0, 2 * Math.PI);
    g.fill("evenodd");
  }

  /** `dx` and `dy` are pixels of the canvas, `factor` changes the zoom. */
  function change(window_, { dx = 0, dy = 0, factor = 1, zoom }) {
    const crop = crops.get(window_);
    if (!crop) return;
    const scale = visible(crop)[2] / part(window_, "canvas").width;
    crop.x += dx * scale;
    crop.y += dy * scale;
    crop.zoom = Math.min(5, Math.max(1, zoom ?? crop.zoom * factor));
    part(window_, ".photo-zoom input").value = crop.zoom;
    draw(window_);
  }

  function save(window_) {
    const canvas = Object.assign(document.createElement("canvas"), { width: SAVED, height: SAVED });
    paint(canvas, crops.get(window_));
    // Not canvas.toBlob: browsers encode that when they have nothing else to do, seconds on a busy device.
    const bytes = Uint8Array.from(atob(canvas.toDataURL("image/jpeg", 0.9).split(",")[1]), (c) => c.charCodeAt(0));
    const input = part(window_, "[type=file]"), files = new DataTransfer();
    files.items.add(new File([bytes], "photo.jpg", { type: "image/jpeg" }));
    input.files = files.files;
    send(input.form);
  }

  /** On the edit page only the picture is replaced, so that nothing typed gets lost. */
  async function send(form, submitter) {
    const fields = document.getElementById("contact-form");
    if (!fields) {
      // A button that sends the form is part of what is sent.
      return submitter ? form.requestSubmit(submitter) : form.submit();
    }
    const data = new FormData(form, submitter); // before the button is disabled, or it is left out
    (submitter ?? form.querySelector("button")).disabled = true;
    const body = form.enctype === "multipart/form-data" ? data : new URLSearchParams(data);
    const response = await fetch(form.action, { method: "POST", body });
    if (!response.ok || new URL(response.url).pathname.startsWith("/login")) return form.submit();
    const fresh = new DOMParser().parseFromString(await (await fetch(location.href)).text(), "text/html");
    form.closest("details.photo").replaceWith(fresh.querySelector("details.photo"));
    fields.elements.version.value = fresh.querySelector("#contact-form [name=version]").value;
  }

  const windowOf = (e) => e.target.closest?.("dialog.photo");
  const openWindow = () => document.querySelector("dialog.photo:modal");

  document.addEventListener("click", (e) => {
    const opener = e.target.closest(".photo-open");
    if (opener) prepare(part(opener.parentElement, "dialog"));
    const window_ = windowOf(e);
    if (!window_) return;
    if (e.target.closest("[data-save]")) save(window_);
    else if (e.target.closest("[data-other]")) showChoice(window_);
    const step = e.target.closest("[data-zoom]")?.dataset.zoom;
    if (step) change(window_, { factor: step === "in" ? 1.2 : 1 / 1.2 });
  });
  document.addEventListener("close", (e) => e.target.matches?.("dialog.photo") && showChoice(e.target), true);
  document.addEventListener("change", (e) => {
    const window_ = windowOf(e);
    if (window_ && e.target.type === "file") load(window_, e.target.files[0]);
  });
  document.addEventListener("input", (e) => {
    if (e.target.matches(".photo-zoom input")) change(windowOf(e), { zoom: Number(e.target.value) });
  });
  document.addEventListener("submit", (e) => {
    if (!windowOf(e) || !e.submitter?.matches("[name=remove]") || !document.getElementById("contact-form")) return;
    e.preventDefault();
    send(e.target, e.submitter);
  });

  // Dropping and pasting
  document.addEventListener("dragover", (e) => windowOf(e) && e.preventDefault());
  document.addEventListener("drop", (e) => {
    const window_ = windowOf(e);
    if (!window_) return;
    e.preventDefault();
    load(window_, e.dataTransfer.files[0]);
  });
  document.addEventListener("paste", (e) => openWindow() && load(openWindow(), e.clipboardData.files[0]));

  // Moving with the mouse or a finger, two fingers or the wheel zoom
  const pointers = new Map();
  const spread = () => {
    const [a, b] = [...pointers.values()];
    return Math.hypot(a.x - b.x, a.y - b.y);
  };
  document.addEventListener("pointerdown", (e) => {
    if (!e.target.matches(".photo-crop canvas")) return;
    e.target.setPointerCapture(e.pointerId);
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
  });
  document.addEventListener("pointermove", (e) => {
    const last = pointers.get(e.pointerId);
    if (!last) return;
    const before = pointers.size === 2 && spread();
    pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
    const scale = e.target.width / e.target.getBoundingClientRect().width;
    if (before) change(windowOf(e), { factor: spread() / before });
    else change(windowOf(e), { dx: (last.x - e.clientX) * scale, dy: (last.y - e.clientY) * scale });
  });
  for (const type of ["pointerup", "pointercancel"])
    document.addEventListener(type, (e) => pointers.delete(e.pointerId));
  document.addEventListener("wheel", (e) => {
    if (!e.target.matches(".photo-crop canvas")) return;
    e.preventDefault();
    change(windowOf(e), { factor: Math.exp(-e.deltaY / 500) });
  }, { passive: false });
  document.addEventListener("keydown", (e) => {
    if (!e.target.matches(".photo-crop canvas")) return;
    const moves = { ArrowLeft: [-20, 0], ArrowRight: [20, 0], ArrowUp: [0, -20], ArrowDown: [0, 20] };
    if (moves[e.key]) change(windowOf(e), { dx: moves[e.key][0], dy: moves[e.key][1] });
    else if (e.key === "+" || e.key === "=") change(windowOf(e), { factor: 1.2 });
    else if (e.key === "-") change(windowOf(e), { factor: 1 / 1.2 });
    else return;
    e.preventDefault();
  });
}
