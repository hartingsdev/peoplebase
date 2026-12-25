// The picture of the network: working it out beside the page, and keeping it until something it depends on
// changes. Used by the network itself and, ahead of time, by the other pages.
import { COUPLES } from "./network-layout.js";

const storageKey = (tall) => (tall ? "layout-3-narrow" : "layout-3-wide");
function savedLayout(tall) {
  try { return JSON.parse(localStorage.getItem(storageKey(tall))) ?? {}; } catch { return {}; }
}
// A marriage that is over is drawn like any other bond, not as a couple standing side by side.
export const asDrawn = (k) => (k.ended && COUPLES.includes(k.kind) ? { ...k, kind: "ex" } : k);
/** A short fingerprint, so that no names have to be kept to see whether something changed. */
function fingerprint(value) {
  let h = 0xcbf29ce484222325n;
  for (const c of JSON.stringify(value)) h = BigInt.asUintN(64, (h ^ BigInt(c.codePointAt(0))) * 0x100000001b3n);
  return h.toString(36);
}

/** What `arrange` returns, or null if abandoned. */
function inWorker(input, signal) {
  return new Promise((resolve, reject) => {
    const worker = new Worker("/static/network-worker.js", { type: "module" });
    const done = () => worker.terminate();
    signal?.addEventListener("abort", () => { done(); resolve(null); });
    worker.onmessage = (e) => { done(); resolve(e.data); };
    worker.onerror = (e) => { done(); reject(new Error(e.message || "The network couldn’t be arranged")); };
    worker.postMessage(input);
  });
}

/** The picture another device has worked out and the server keeps, if it still fits. Otherwise null. */
async function fromServer(shape, key, count, signal) {
  try {
    const response = await fetch(`/network/picture?shape=${shape}&key=${key}`, { signal, redirect: "manual" });
    const layout = response.status === 200 ? await response.json() : null;
    return layout?.positions?.length === count ? layout : null;
  } catch { return null; } // then it is computed
}

/** Hands the picture to the server, for the other devices. Tried again next time if that fails. */
async function share(shape, drawn, key, layout) {
  const body = new FormData(); // multipart, so that the size counts as it is and not encoded
  for (const [name, value] of Object.entries({ shape, key, layout: JSON.stringify(layout) })) body.set(name, value);
  try {
    const response = await fetch("/network/picture", { method: "POST", body, redirect: "manual" });
    if (!response.ok) return false;
    localStorage.setItem(drawn, JSON.stringify({ key, layout, shared: true }));
    return true;
  } catch { return false; } // then only this browser has it
}

/**
 * The picture of `data` for a wide or a `tall` screen: the remembered one if nothing it depends on has
 * changed (who is there under which short name, their ties, the owner, the screen or the code), else the
 * one the server has from another device, otherwise a new one. It is then remembered and shared. `layout` is null if abandoned through `signal`.
 */
export async function picture(data, tall, signal) {
  const edges = data.edges.map(asDrawn), center = data.nodes.findIndex((k) => k.me);
  const key = fingerprint([data.version, tall, center, data.nodes.map((k) => [k.slug, k.short]), edges.map((k) => [k.a, k.b, k.kind, k.ended])]);
  const drawn = tall ? "drawn-narrow" : "drawn-wide";
  let kept = null;
  try { kept = JSON.parse(localStorage.getItem(drawn)); } catch { /* then it is computed */ }
  const shape = tall ? "narrow" : "wide";
  const local = kept?.key === key;
  const other = local ? null : await fromServer(shape, key, data.nodes.length, signal);
  if (signal?.aborted) return { layout: null, remembered: false };
  const remembered = local || other !== null;
  const layout = local ? kept.layout : other ?? await inWorker([data.nodes, edges, { tall, previous: savedLayout(tall), center }], signal);
  if (!layout) return { layout: null, remembered };
  const shared = local ? kept.shared === true : other !== null;
  const connected = (i) => data.nodes[i].me || data.edges.some((k) => k.a === i || k.b === i);
  const places = data.nodes.map((k, i) => [k.slug, [layout.positions[i].x, layout.positions[i].y]]).filter((_, i) => connected(i));
  try {
    localStorage.setItem(storageKey(tall), JSON.stringify(Object.fromEntries(places)));
    localStorage.setItem(drawn, JSON.stringify({ key, layout, shared }));
  } catch { /* then it isn't remembered */ }
  // Not waited for here, the picture is shown at once.
  const sharing = shared ? Promise.resolve(true) : share(shape, drawn, key, layout);
  return { layout, remembered, sharing };
}
