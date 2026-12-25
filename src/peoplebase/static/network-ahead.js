// Works out the picture of the network while another page is open, so that it is there when it is opened.
// Both shapes, so that a phone gets its picture from the server without computing it. Not on a small screen:
// there it costs battery.
import { picture } from "./network-picture.js";

const { account, network } = document.body.dataset;
const remembered = () => { try { return localStorage.getItem("ahead"); } catch { return network; } };

async function ahead() {
  // Signed out meanwhile: following on to the identity provider is blocked and reported as an error.
  const response = await fetch("/network", { priority: "low", redirect: "manual" });
  if (!response.ok) return;
  const page = new DOMParser().parseFromString(await response.text(), "text/html");
  const data = page.getElementById("network-data");
  let uploaded = true;
  for (const tall of data ? [false, true] : []) {
    const { layout, sharing } = await picture(JSON.parse(data.textContent), tall);
    if (!layout) return;
    uploaded = (await sharing) && uploaded;
  }
  // Nobody opens the other shape here, so a failed upload is only tried again from here.
  if (uploaded) localStorage.setItem("ahead", network);
}

// `network` changes with every change of the address book and of the code that arranges it.
if (account && !document.body.classList.contains("network-page") && !matchMedia("(max-width: 900px)").matches && remembered() !== network) {
  // Not right away: whoever only passes through should not pay for it.
  setTimeout(() => ahead().catch(() => { /* then the network computes it itself */ }), 1000);
}
