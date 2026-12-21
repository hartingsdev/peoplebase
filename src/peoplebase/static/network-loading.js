// The spinner of the network is there until the drawing is. If a script doesn't load or fails, the list
// takes its place, so that it doesn't turn forever. Loaded before the others, to see them fail.
addEventListener("error", (e) => {
  if (e.target !== window && e.target.tagName !== "SCRIPT") return;
  const stage = document.getElementById("stage");
  if (stage && !stage.classList.contains("ready")) stage.classList.add("failed");
}, true);
