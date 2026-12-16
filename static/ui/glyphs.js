// Transitional adapter: the pages of the dashboard still write their pictograms as characters ("▶ Play", "🗑 Empty the
// cache", "⚠") in the HTML and in the texts set from JavaScript. This module replaces each of them, wherever it appears
// and whenever it appears, by the icon of the same meaning (ui/icons.js): one family of icons everywhere, at once,
// without rewriting every page. A component that is rewritten uses <ui-icon> directly; when no character is left,
// this file goes away.
import { ICONS } from './icons.js';

const MAP = {
  '▶': 'play', '⏸': 'pause', '⏮': 'skip-back', '⏭': 'skip-forward', '◀': 'chevron-left', '↻': 'refresh-cw', '⟲': 'rotate-ccw',
  '↶': 'undo-2', '↷': 'redo-2', '＋': 'plus', '🗑': 'trash-2', '⤓': 'download', '⬇': 'download', '◧': 'panel-left',
  '⬓': 'panel-bottom', '◨': 'panel-right', '⛶': 'maximize', '⠿': 'grip-vertical', '✕': 'x', '✖': 'x', '✘': 'x', '🔍': 'search',
  '🔕': 'bell-off', '🔔': 'bell', '⌖': 'crosshair', '⚭': 'link', '★': 'star', '⇤': 'arrow-left', '⇥': 'arrow-right',
  '⇆': 'arrow-left-right', '🔊': 'speaker', '💻': 'laptop', '⛔': 'octagon-alert', '☄': 'sparkles', '⏰': 'clock',
  '⚠': 'triangle-alert', '✔': 'check', 'ℹ': 'info', '⏳': 'hourglass', '☀': 'sun', '⚙': 'settings',
};
const IN_BUTTON = {'■': 'square'};   // a plain square elsewhere is the colour chip of a class of objects
const RE = new RegExp('[' + Object.keys(MAP).concat(Object.keys(IN_BUTTON)).join('') + ']️?', 'u');
const SKIP = 'script, style, pre, textarea, select, canvas, title, ui-icon, #r_list, [data-no-icons]';

function convert(node) {   // one text node -> text and icons
  const el = node.parentElement;
  if (!el || !RE.test(node.nodeValue) || el.closest(SKIP)) return;
  const inBtn = !!el.closest('button, a.btn');
  const parts = node.nodeValue.split(new RegExp('(' + RE.source + ')', 'u'));
  if (parts.length < 2) return;
  const frag = document.createDocumentFragment();
  let changed = false;
  parts.forEach(p => {
    const ch = p.replace('️', ''), name = MAP[ch] || (inBtn && IN_BUTTON[ch]);
    if (name && ICONS[name]) { const i = document.createElement('ui-icon'); i.setAttribute('name', name); frag.appendChild(i); changed = true; }
    else if (p) frag.appendChild(document.createTextNode(p));
  });
  if (changed) node.replaceWith(frag);
}
function scan(root) {
  if (root.nodeType === Node.TEXT_NODE) return convert(root);
  if (root.nodeType !== Node.ELEMENT_NODE || root.closest(SKIP)) return;
  const w = document.createTreeWalker(root, NodeFilter.SHOW_TEXT), L = [];
  while (w.nextNode()) if (RE.test(w.currentNode.nodeValue)) L.push(w.currentNode);
  L.forEach(convert);
}
function start() {
  scan(document.body);
  new MutationObserver(ms => ms.forEach(m => {
    if (m.type === 'characterData') convert(m.target); else m.addedNodes.forEach(scan);
  })).observe(document.body, {childList: true, characterData: true, subtree: true});
}
if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
