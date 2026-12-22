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

/**
 * The picture of `data` for a wide or a `tall` screen: the remembered one if nothing it depends on has
 * changed (who is there under which short name, their ties, the owner, the screen or the code), otherwise
 * a new one, which is then remembered. `layout` is null if abandoned through `signal`.
 */
export async function picture(data, tall, signal) {
  const edges = data.edges.map(asDrawn), center = data.nodes.findIndex((k) => k.me);
  const key = fingerprint([data.version, tall, center, data.nodes.map((k) => [k.slug, k.short]), edges.map((k) => [k.a, k.b, k.kind, k.ended])]);
  const drawn = tall ? "drawn-narrow" : "drawn-wide";
  let kept = null;
  try { kept = JSON.parse(localStorage.getItem(drawn)); } catch { /* then it is computed */ }
  const remembered = kept?.key === key;
  const layout = remembered ? kept.layout : await inWorker([data.nodes, edges, { tall, previous: savedLayout(tall), center }], signal);
  if (!layout) return { layout: null, remembered };
  const connected = (i) => data.nodes[i].me || data.edges.some((k) => k.a === i || k.b === i);
  const places = data.nodes.map((k, i) => [k.slug, [layout.positions[i].x, layout.positions[i].y]]).filter((_, i) => connected(i));
  try {
    localStorage.setItem(storageKey(tall), JSON.stringify(Object.fromEntries(places)));
    localStorage.setItem(drawn, JSON.stringify({ key, layout }));
  } catch { /* then it isn't remembered */ }
  return { layout, remembered };
}
