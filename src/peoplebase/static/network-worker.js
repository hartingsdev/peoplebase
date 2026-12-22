// Arranges the network beside the page: with a large address book that takes seconds, and links, the back
// button and the rest of the page have to work meanwhile. Leaving the page abandons the work.
import { arrange } from "./network-layout.js";

self.onmessage = ({ data: [nodes, edges, options] }) => self.postMessage(arrange(nodes, edges, options));
