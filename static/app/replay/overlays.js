import {$, ask, esc, fmtDur, NET, notify, OV, placePop, setNet, sleep} from '../base/core.js';
import {levelMark, std} from '../base/level.js';
import {FKC, GTC, PAL, store} from '../base/theme.js';
import {rDrawImage, rDrawTimeline} from './draw.js';
import {gtEntries, gtMoved, gtName, gtOf, rActions} from './groundtruth.js';
import {rMeteorNav} from './navigate.js';
import {R, rDetected, rExpected, rFps, rGone, rHolesIn, rQuery, rReadOnly, rSecs, rSpan, rTotal, utcStr} from './source.js';

// what is drawn over the image: kept from one visit to the next
export function ovHide(v) { OV.hide = v; const b = $('#r_ovhide'); b.firstChild.textContent = v ? 'Show' : 'Hide'; /* (its key is in a span of its own: not shown on a phone) */ b.classList.toggle('primary', v); rDrawImage(); }
export function rFitCanvas() {   // the image fills its frame, whatever the size of the frame, and keeps its proportions
  const b = $('#r_imgBox'), c = $('#r_img'), ar = c.width / c.height; if (!b.clientWidth || !ar) return;
  const w = Math.floor(Math.min(b.clientWidth, b.clientHeight * ar));
  c.style.maxWidth = c.style.maxHeight = 'none'; c.style.width = w + 'px'; c.style.height = Math.floor(w / ar) + 'px';
  SHOWN = 0;
}
// The width the image has on the screen, in CSS pixels. Measured once and kept until the canvas changes size: asking
// the browser at every frame made it lay the page out on the spot, 4 ms with the list of a night under the image.
let SHOWN = 0, WATCH = null;
export function rShownW(c) {
  if (!WATCH && window.ResizeObserver) { WATCH = new ResizeObserver(() => { SHOWN = 0; }); WATCH.observe(c); }
  if (!SHOWN || !WATCH) SHOWN = c.getBoundingClientRect().width || c.clientWidth || 0;
  return SHOWN;
}
// The shortcuts of the tab on one sheet (button next to the source, or the ? key). One list, KEYS, for the sheet:
// a shortcut added to the keydown handler below gets its line here. A line: [keys, what it does, device], device
// 'm' = a gesture of the mouse, 'km' = a key or the mouse, none = keyboard; each gets its icon(s) in front. Keys are split on spaces (\u00a0 inside a name);
// between them, + = pressed together, / = one or the other, … = a range.
const KEYS = [
  ['Playback', [['Space', 'play / pause'], ['← / →', 'one step back / forward (1 frame at ×1, 2 at ×2…)'], ['Shift + ← / →', '25 steps'],
    ['n / p', 'next / previous meteor'], ['b', 'begin: back to the first frame'], ['l', 'back to live (recorded night: last frame)']]],
  ['Timeline', [['Shift + ↑ / ↓', 'zoom in / out, from everywhere'], ['↑ / ↓', 'zoom in / out, after a click in the Timeline block (after a click in the list: row above / below)'],
    ['d / double-click', 'the whole timeline', 'km'], ['wheel', 'zoom at the pointer, unless “Wheel zoom” is off', 'm'],
    ['left\u00a0click', 'go to this frame; on a marker: select the object', 'm'], ['left\u00a0click + drag', 'hold the button and move: travel along the night', 'm'],
    ['i / o', 'start / end of the passage to download = this frame (drag their flags to move them)', 'km'],
    ['drag\u00a0the\u00a0strip', 'under a zoomed timeline: move the part shown along the night', 'm']]],
  ['Objects and ground truth', [['u', 'next FMDT meteor to review (without a verdict)'], ['Shift + u', 'previous one to review'], ['1 … 6', 'class of the selected object (meteor, false positive, plane, satellite, star, other)'], ['a', 'add an object at this frame'],
    ['left\u00a0click', 'on an object of the image: select it; while aiming (s, e, k): place the point or pick the track', 'm'],
    ['[ / ]', 'first / last frame of the selected label = this frame'], ['s / e', 'place the start / end point in the image'],
    ['k', 'link FMDT tracks to the selected label'], ['Del', 'delete the selected label'], ['q / Esc', 'unselect, or leave the aim (Esc leaves the full screen first)'],
    ['Ctrl + Z', 'undo'], ['Ctrl + Shift + Z', 'redo']]],
  ['Display', [['h', 'hide / show what is drawn over the image'], ['?', 'this sheet']]]];
export function keysHelp() {
  const kb = k => k.split(' ').map(x => '+/…'.includes(x) ? `<span class="sep">${x}</span>` : `<kbd>${esc(x)}</kbd>`).join(' ');
  const DEV = {k: ['keyboard', 'Keyboard'], m: ['mouse', 'Mouse']};
  const dv = d => [...(d || 'k')].map(c => `<ui-icon name="${DEV[c][0]}" size="sm" title="${DEV[c][1]}"></ui-icon>`).join('');
  // a ground truth read only (MeteorLink Catalog): no key that changes it
  const keys = !rReadOnly() ? KEYS : KEYS.map(([g, L]) => g !== 'Objects and ground truth' ? [g, L] : ['Objects', [['u', 'next FMDT meteor without a label'],
    ['left\u00a0click', 'on an object of the image: select it (what it is: the ground truth panel)', 'm'], ['q / Esc', 'unselect (Esc leaves the full screen first)']]]);
  return ask({title: 'Shortcuts · Viewer', yes: 'Close', no: '', html: '<div class="keys">' + keys.map(([g, L]) =>
    `<section><h3>${g}</h3><table>${L.map(([k, t, d]) => `<tr><td class="dev">${dv(d)}</td><td>${kb(k)}</td><td>${esc(t)}</td></tr>`).join('')}</table></section>`).join('') + '</div>' +
    '<p class="keysnote">On a Mac, <kbd>Ctrl</kbd> is the <kbd>⌘</kbd> Command key (Ctrl works too).</p>'});
}
// opacity of the drawings: a global slider + one per type of object (the colours of the image / timeline / list)
const OVT = [['fmdt_meteor', 'FMDT meteor, not reviewed', () => FKC.meteor], ['meteor', 'meteor (label)', () => GTC.meteor],
  ['false positive', 'false positive', () => GTC['false positive']], ['plane', 'plane', () => GTC.plane],
  ['satellite', 'satellite', () => GTC.satellite], ['star', 'star', () => FKC.star],
  ['other', 'other', () => GTC.other], ['noise', 'noise', () => FKC.noise],
  ['selected', 'selected object', () => PAL.select]];   // the object being labelled: its own level (5-100 %, 80 % by default)
const OV_SEL_DEF = 80;
let OVTV;   // set in init()
const ovGlobal = () => +$('#r_ovalpha').value || 45;
export const ovTxtSize = () => +$('#r_ovtxtsz').value || 16;   // names on the image, in pixels of the screen (draw.js: whatever the image)
const ovMixed = () => OVT.some(([k]) => k !== 'selected' && OVTV[k] != null && OVTV[k] !== ovGlobal());
export const ovSelAlpha = () => (OVTV.selected != null ? OVTV.selected : OV_SEL_DEF) / 100;
export function ovTypeOf(o, isLabel) {   // the opacity key of an object: what it really is when labelled, else what FMDT says
  const e = isLabel ? o : gtOf(o);
  if (e) return OVT.some(([k]) => k === e.class) ? e.class : 'other';
  return o.type === 'meteor' ? 'fmdt_meteor' : o.type === 'star' ? 'star' : 'noise';
}
export const ovAlphaOf = k => (OVTV[k] != null ? OVTV[k] : ovGlobal()) / 100;
const ovAlphaLbl = () => {
  const m = ovMixed(), l = $('#r_ovalphaV');
  l.textContent = m ? ' ⚠ mixed' : $('#r_ovalpha').value + ' %';
  l.className = m ? 'mono lvl warn' : 'mono';
  l.title = m ? 'The opacity of each type is set below: this global value is not the one used. Moving the slider sets every type to it' : '';
  $('#r_drawBtn').textContent = 'Draw ▾' + (m ? ' ⚠' : '');
};
export function ovRows() {
  $('#r_ovRows').innerHTML = OVT.map(([k, lbl, col]) => { const sel = k === 'selected', v = OVTV[k] != null ? OVTV[k] : (sel ? OV_SEL_DEF : ovGlobal());
    return (sel ? '<span class="rule"></span>' : '') +
      `<span class="dot${sel ? ' ring' : ''}" style="--c:${col()}"></span><span title="${sel ? 'the object selected for labelling, whatever its type: never hidden (5 % at least); not changed by the global slider' : ''}">${esc(lbl)}</span>` +
      `<input type="range" min="0" max="100" step="5" value="${v}" data-ovt="${esc(k)}"><span class="v" data-ovv="${esc(k)}">${v} %</span>`; }).join('');
  $('#r_ovTypes').toggleAttribute('data-changed', Object.keys(OVTV).length > 0);
  $('#r_ovRows').querySelectorAll('[data-ovt]').forEach(r => r.addEventListener('input', () => {
    const k = r.dataset.ovt;
    if (k === 'selected' && +r.value < 5) r.value = 5;   // same scale as the other sliders, but never under 5 %
    OVTV[k] = +r.value; store('ov_types', JSON.stringify(OVTV));
    $('#r_ovRows').querySelector(`[data-ovv="${CSS.escape(k)}"]`).textContent = r.value + ' %'; ovAlphaLbl(); rDrawImage(); }));
}
function ovAllGlobal() {   // every type to the global value; the selected object keeps its own level
  OVTV = OVTV.selected != null ? {selected: OVTV.selected} : {}; store('ov_types', JSON.stringify(OVTV)); ovRows(); ovAlphaLbl(); rDrawImage();
}
const DRAW = {pos: null, size: null};   // where the Draw panel was moved / resized by hand (this browser)
function placeDraw() {
  const p = $('#r_drawPop'); if (p.hidden) return;
  if (DRAW.size) { p.style.width = DRAW.size[0] + 'px'; p.style.height = DRAW.size[1] + 'px'; } else { p.style.width = ''; p.style.height = ''; }
  if (!DRAW.pos) return placePop(p, $('#r_drawBtn'));
  const VW = document.documentElement.clientWidth, VH = document.documentElement.clientHeight, M = 8;
  Object.assign(p.style, {position: 'fixed', right: 'auto', maxHeight: (VH - 2 * M) + 'px'});
  p.style.left = Math.max(M, Math.min(DRAW.pos[0], VW - p.offsetWidth - M)) + 'px';   // always entirely on the screen
  p.style.top = Math.max(M, Math.min(DRAW.pos[1], VH - p.offsetHeight - M)) + 'px';
}
function imgPop(open) { const p = $('#r_imgPop'); p.hidden = !open; $('#r_imgSetBtn').classList.toggle('primary', open); if (open) placePop(p, $('#r_imgSetBtn')); }
function drawPop(open) { const p = $('#r_drawPop'); p.hidden = !open; $('#r_drawBtn').classList.toggle('primary', open); if (open) { ovRows(); ovAlphaLbl(); placeDraw(); } }
// The compact form of a frame (meteorlink/recording/frames.py planes_of), asked when "Transfer compress" is not none: the
// browser inflates it (DecompressionStream, native; zstd: fzstd in JavaScript or zstd.wasm, app/vendor, loaded the first time), puts the bit
// planes back into the values, then the values through the LUT into grey pixels. The same image as the PNG, smaller
// on the Wi-Fi of a field machine. Image > Transfer compress: none (PNG), deflate, zstd (js) or zstd (wasm), remembered by this browser.
export const packSel = () => $('#r_pack') ? $('#r_pack').value : '';   // '', deflate, zstd (decoded in JavaScript), zstd-wasm
export const pack = () => { const v = packSel(); return v === 'deflate' && typeof DecompressionStream !== 'function' ? '' : v === 'zstd-wasm' ? 'zstd' : v; };   // asked to the server
let ZSTD = null, ZWASM = null;   // fzstd (app/vendor/fzstd.js), the decoder of app/vendor/zstd.wasm (dev/zstd_wasm): loaded once
// zstd.wasm cannot be used in this browser (no WebAssembly, the file did not come, it was refused): said once it has
// failed to load, and the frames asked as "zstd (wasm)" are then unpacked in JavaScript, as "zstd (js)" does
let WASM_OFF = typeof WebAssembly !== 'object';
export const wasmUsed = () => packSel() === 'zstd-wasm' && !WASM_OFF;
const unzstd = async buf => (await (ZSTD || (ZSTD = import('../vendor/fzstd.js')))).decompress(new Uint8Array(buf));
// The module, loaded once (null: it cannot be). Its file is asked without the cache of the browser deciding alone: a
// page of a newer version must not keep the module of an older one.
function wasm() {
  if (!ZWASM) ZWASM = (async () => {
    const r = await fetch(new URL('../vendor/zstd.wasm', import.meta.url), {cache: 'no-cache'});
    if (!r.ok) throw new Error('zstd.wasm: ' + r.status);
    return (await WebAssembly.instantiate(await r.arrayBuffer())).instance.exports;
  })().catch(e => { console.warn('zstd.wasm cannot be used, the frames are unpacked in JavaScript:', e); WASM_OFF = true; return null; });
  return ZWASM;
}
// A zstd frame through the module. zd_in: where the frame goes, zd_run: its size once decoded (< 0: an error), zd_out:
// where it is, zd_image: its grey pixels when it is the compact form of w x h pixels (0: it is not).
// Returns the ImageData (tm.unzip, tm.build so far), null when the module cannot be used. Nothing is awaited between
// zd_in and the copy out of the memory of the module: another frame cannot come in between.
async function wasmImage(buf, w, h, tm) {
  const x = await wasm();
  if (!x) return null;
  const t0 = performance.now(), src = new Uint8Array(buf), p = x.zd_in(src.length);
  if (!p) throw new Error('zstd: no memory');
  new Uint8Array(x.memory.buffer, p, src.length).set(src);
  const n = x.zd_run(src.length);
  if (n < 0) throw new Error('zstd error ' + n);
  const t1 = performance.now();
  if (tm) tm.unzip = t1 - t0;
  if (!x.zd_image) return planesImage(new Uint8Array(x.memory.buffer, x.zd_out(), n), w, h);   // a module of before zd_image
  const q = x.zd_image(w * h);
  if (!q) throw new Error('bad compact frame');
  const img = new ImageData(w, h);
  img.data.set(new Uint8Array(x.memory.buffer, q, 4 * w * h));   // a copy: the next frame reuses the memory
  return img;
}
let SPREAD = null;   // the 8 bits of a byte of a plane -> 8 bytes of 0 / 1, as two little endian words (made once)
function spread() {
  if (SPREAD) return SPREAD;
  const lo = new Uint32Array(256), hi = new Uint32Array(256);
  for (let v = 0; v < 256; v++) for (let k = 0; k < 8; k++) if (v & (0x80 >> k)) { if (k < 4) lo[v] |= 1 << (8 * k); else hi[v] |= 1 << (8 * (k - 4)); }
  return (SPREAD = [lo, hi]);
}
// The grey pixels (an ImageData of w x h) of a compact form once inflated: its bit planes back into the values, the
// values through its table of levels. In JavaScript; zd_image of zstd.wasm does the same.
function planesImage(d, w, h) {
  const n = w * h, size = (n + 7) >> 3, used = d[256], [lo, hi] = spread();
  const vals = new Uint8Array(size * 8), v32 = new Uint32Array(vals.buffer);
  let k = 257;
  for (let b = 0; b < 8; b++) {
    if (!(used & (0x80 >> b))) continue;
    const bit = 0x80 >> b, plane = d.subarray(k, k + size); k += size;
    for (let q = 0; q < size; q++) { const x = plane[q]; if (x) { v32[2 * q] |= lo[x] * bit; v32[2 * q + 1] |= hi[x] * bit; } }
  }
  if (k !== d.length) throw new Error('bad compact frame');
  const lut = new Uint32Array(256);
  for (let v = 0; v < 256; v++) lut[v] = (0xFF000000 | (d[v] << 16) | (d[v] << 8) | d[v]) >>> 0;
  const img = new ImageData(w, h), o32 = new Uint32Array(img.data.buffer);
  for (let i = 0; i < n; i++) o32[i] = lut[vals[i]];
  return img;
}
// A compact form unpacked: its ImageData, which rPaint puts on the canvas when the frame is shown. No ImageBitmap is made of
// it: for 1920 x 1200 that copy by the browser took 4 ms, about as long as everything this page does to the frame.
export async function rUnpack(buf, w, h, how, tm) {   // tm: receives the ms of its two steps (unzip, build)
  const t0 = performance.now();
  let img = how === 'zstd' && wasmUsed() ? await wasmImage(buf, w, h, tm) : null, t1 = t0 + (tm && tm.unzip || 0);
  if (!img) {   // deflate, zstd (js), or a browser where the module cannot be used
    const d = how === 'zstd' ? await unzstd(buf)
      : new Uint8Array(await new Response(new Blob([buf]).stream().pipeThrough(new DecompressionStream('deflate'))).arrayBuffer());
    t1 = performance.now();
    img = planesImage(d, w, h);
  }
  if (tm) { tm.unzip = t1 - t0; tm.build = performance.now() - t1; }
  return img;
}
// The frame shown painted on the canvas of the context x, w x h pixels of the image (x carries the scale of the canvas).
// The pixels of a compact form go straight to a canvas of their size (the camera at full resolution: one copy, no
// scaling); to enlarge them they pass by a canvas kept for that, which holds the last frame enlarged (STAGED).
let STAGE = null, STAGED = null;
export function rPaint(x, img, w, h) {
  if (!(img instanceof ImageData)) return x.drawImage(img, 0, 0, w, h);   // an ImageBitmap (PNG)
  const c = x.canvas;
  if (c.width === img.width && c.height === img.height) return x.putImageData(img, 0, 0);
  if (!STAGE) STAGE = document.createElement('canvas');
  if (STAGED !== img) {
    if (STAGE.width !== img.width || STAGE.height !== img.height) { STAGE.width = img.width; STAGE.height = img.height; }
    STAGE.getContext('2d').putImageData(img, 0, 0); STAGED = img;
  }
  x.drawImage(STAGE, 0, 0, w, h);
}
// The image of an answer: a compact form (unpacked here, pixels for rPaint) or a PNG (decoded by the browser); tm receives the ms it took
export async function rBitmap(buf, meta, tm) {
  if (meta.pack === 'deflate' || meta.pack === 'zstd') return rUnpack(buf, meta.dw, meta.dh, meta.pack, tm);
  const t = performance.now(), bmp = await createImageBitmap(new Blob([buf], {type: 'image/png'}));
  tm.png = performance.now() - t;
  return bmp;
}
export const packName = meta => meta.pack ? (meta.pack === 'zstd' ? (wasmUsed() ? 'zstd wasm' : 'zstd js') : meta.pack) : 'png';
// What the browser says of each request of an image once it is over (Resource Timing): when the request really left,
// when the first byte came back, the connection it had to open. The page only sees the time between its fetch and the
// answer: a request the browser kept waiting (no connection free yet) would be counted as the network. netAsk gives
// the object the timing is written in when it comes ({ms: request out to first byte back, with the connection opened
// for it}, null until then, and for ever in a browser that does not say it).
const NET_ASKED = [];
function netAsk(url, t0) {
  const net = {ms: null};
  NET_ASKED.push({url: new URL(url, location.href).href, t0, net});
  while (NET_ASKED.length > 64 || (NET_ASKED.length && t0 - NET_ASKED[0].t0 > 30000)) NET_ASKED.shift();   // aborted, never told
  return net;
}
function netWatch() {
  if (typeof PerformanceObserver === 'undefined') return;
  try {
    new PerformanceObserver(list => {
      for (const e of list.getEntries()) {
        if (!e.name.includes('/api/replay/frame.png') || !e.requestStart || !e.responseStart) continue;   // no detail: not ours, or cut short
        let k = -1;
        NET_ASKED.forEach((a, i) => { if (a.url === e.name && Math.abs(a.t0 - e.startTime) < 20 && (k < 0 || Math.abs(a.t0 - e.startTime) < Math.abs(NET_ASKED[k].t0 - e.startTime))) k = i; });
        if (k < 0) continue;
        NET_ASKED.splice(k, 1)[0].net.ms = Math.max(0, e.responseStart - e.requestStart) + Math.max(0, e.connectEnd - e.connectStart);
      }
    }).observe({type: 'resource'});
  } catch (e) { /* a browser without it: the bubble counts the whole wait as the network, as it says */ }
}
// one frame asked to the server: {bmp, meta, ms, kb}, or {net: true} (no answer), {aborted: true} (no longer
// needed), {error}
// The request names the state of the night the page reads its numbers in (I.gen); the answer is not taken when the
// frames changed their numbers meanwhile (R.era), and the night is read again when the server says they did (moved).
async function rLoad(g, signal, play) {
  const I = R.info, era = R.era || 0, gen = I.gen;
  g = g < 0 ? -1 : Math.max(0, Math.min(I.total - 1, Math.round(g)));   // -1: newest frame (live follow)
  if (g >= 0 && rGone(g)) return {gone: true, g};   // its images were not kept (the timeline says so): nothing to ask
  const q = new URLSearchParams({g, scale: $('#r_scale').value, gain: $('#r_gain').value, stretch: $('#r_stretch').value, auto: $('#r_auto').checked ? '1' : '0'});
  if (pack()) q.set('pack', pack());
  if (gen) q.set('gen', gen);
  if (play) q.set('play', '1');   // a playback: the server makes the frames that follow ready (those of a video)
  const url = `/api/replay/frame.png?${rQuery()}&` + q, t0 = performance.now(), net = netAsk(url, t0);
  let r;
  try { r = await fetch(url, {signal}); } catch (e) { return e.name === 'AbortError' ? {aborted: true} : {net: true}; }
  if ((R.era || 0) !== era) return {aborted: true};
  if (!r.ok) { const j = await r.json().catch(() => ({})); return j.not_kept && g >= 0 ? {gone: true, g} : {error: j.error || r.status}; }
  const meta = JSON.parse(r.headers.get('X-Frame-Meta') || '{}'), t1 = performance.now();
  if (meta.moved) { gtMoved(); return {aborted: true}; }
  try {
    const buf = await r.arrayBuffer(), t2 = performance.now(), tm = {wait: t1 - t0, down: t2 - t1, net};   // where the time went (the bubble of the refresh, rRateDetail)
    const bmp = await rBitmap(buf, meta, tm);
    return {bmp, meta, ms: performance.now() - t0, kb: buf.byteLength / 1000, tm, era, gen};
  } catch (e) { return e.name === 'AbortError' ? {aborted: true} : {error: 'the image cannot be read'}; }
}
// The frames asked, ready to be drawn: the AROUND frames on each side of the one shown are asked as soon as it is
// shown (a step is then at once), and those of the playback. What is no longer needed when the page moves elsewhere
// (or the settings change) and has not come yet is cancelled: its request stops.
const CACHE = new Map(), AROUND = 5, CACHE_MAX = 24;
const rKey = () => [rQuery(), $('#r_scale').value, $('#r_gain').value, $('#r_stretch').value, $('#r_auto').checked, packSel()].join('|');
function rGet(g, play) {
  const set = rKey(), k = set + '#' + g;
  let e = CACHE.get(k);
  if (e) { CACHE.delete(k); CACHE.set(k, e); return e.p; }   // the most recently used last
  const ctl = new AbortController();
  e = {g, set, ctl, done: false};
  e.p = rLoad(g, ctl.signal, play).then(f => { e.done = true; if (!f.bmp && CACHE.get(k) === e) CACHE.delete(k); return f; });
  CACHE.set(k, e);
  for (const [k2, e2] of CACHE) { if (CACHE.size <= CACHE_MAX) break; if (e2.done) CACHE.delete(k2); }   // the oldest ones that came
  return e.p;
}
// The frames kept are forgotten, those asked are no longer awaited: the same number may name another frame now
// (the frames of the night changed their numbers, groundtruth.js gtRenumbered).
export function rForget() { for (const e of CACHE.values()) if (!e.done) e.ctl.abort(); CACHE.clear(); }
function rCancel(keep) {
  const set = rKey();
  for (const [k, e] of CACHE) if (!e.done && !(e.set === set && keep(e.g))) { e.ctl.abort(); CACHE.delete(k); }
}
function rAround(g) {
  const last = rTotal() - 1;
  for (let d = 1; d <= AROUND; d++) for (const x of [g + d, g - d]) if (x >= 0 && x <= last) rGet(x);
}
// A moment said over the image for a few seconds (a hole crossed by the playback or by a step).
export function rNote(text) {
  let n = $('#r_note');
  if (!n) { n = document.createElement('div'); n.id = 'r_note'; n.setAttribute('role', 'status'); $('#r_imgBox').appendChild(n); }
  n.textContent = text; n.hidden = false;
  clearTimeout(rNote.t); rNote.t = setTimeout(() => { n.hidden = true; }, 4000);
}
// The frame shown goes from a to b by the playback or by a step (not by a jump elsewhere in the night): the holes
// between the two are said, since the timeline gives them no room.
const NEAR = 2000;
function rCrossed(a, b) {
  if (a == null || a === b || Math.abs(b - a) > NEAR) return;
  rSayHoles(rHolesIn(Math.min(a, b), Math.max(a, b)), b > a);
}
function rSayHoles(H, before) {   // before: they are before the frame shown, else after it
  if (!H.length) return;
  const s = H.reduce((t, h) => t + Math.max(0, h[1]), 0), launch = H.some(h => h[2]);
  rNote((s >= 0.05 ? `nothing recorded for ${rSpan(s)}` : 'no time missing') + (launch ? ' · the recording was started again' : '') + (before ? ' (before this frame)' : ' (after this frame)'));
}
// a frame that did not come: said, and the playback stops. playing: a frame that was not kept, reached by a playback,
// which goes on over it
function rFailed(f, playing) {
  rStale(false);
  if (f.gone) {   // its images were not kept: a picture of its own in place of the image, no error
    const [a, b] = rGone(f.g) || [f.g, f.g];
    R.img = null; R.meta = null; R.gone = f.g; R.g = f.g; R.shownG = null; rMeteorNav();
    if ($('#r_note')) $('#r_note').hidden = true;
    if (R.cut && R.cut[0] === f.g) rSayHoles([R.cut], true);
    R.cut = null;
    rDrawImage(); rDrawTimeline();
    $('#r_info').classList.remove('err');
    $('#r_info').setAttribute('data-changed', '');   // (Standard shows it: why there is no image)
    $('#r_info').textContent = `global ${f.g + 1}/${R.info.total} · not kept: only the frames around the meteors of this night were (frames ${a + 1} to ${b + 1} are not on the disk)`;
    return playing ? undefined : rPause();
  }
  $('#r_info').classList.add('err');   // (shown even where the details of the timeline are hidden)
  if (f.net) { setNet(true); $('#r_info').textContent = 'no answer from ' + NET.server; } else $('#r_info').textContent = 'error: ' + f.error;
  rPause();
}
// one more image shown that is not the one before (the same frame asked twice is no new image): counted for rRate
export function rNew(meta) { const id = [meta.segment, meta.frame_in_segment, meta.frame, meta.g].join('#'); if (id !== R.shownId) { R.shownId = id; R.nnew = (R.nnew || 0) + 1; } }
// The image and its details are of the frame before while another one comes: greyed, with a mark on the image, when
// that lasts (ui/replay.css waits 0.15 s: a step that comes at once does not blink).
function rStale(on) { $('#r_info').classList.toggle('stale', on); $('#r_imgBox').classList.toggle('stale', on); }
// What a playback from the frame shown needs first is made ready while the page stands on it (the frames of a video
// are decoded by blocks, most of a second each), and the button Play says how far it is: a bar at its foot, gone
// when all is ready. Asked PREP_WAIT after the last move, until it is ready or PREP_MAX has passed.
const PREP = {n: 0, timer: 0}, PREP_WAIT = 150, PREP_MAX = 8000, PLAY_MAX = 4000, PLAY_STILL = 2000;
function rBar(frac) {
  const b = $('#r_play'), on = frac < 1;
  b.style.setProperty('--ready', on ? frac : 1);
  b.classList.toggle('preparing', on); on ? b.setAttribute('aria-busy', 'true') : b.removeAttribute('aria-busy');
}
// on(): whether the answer still matters; most: ms it is waited for; still: ms without any progress after which it is
// not waited for any more (another page plays: the memory of the blocks is taken)
async function rReady(g, on, most, still) {
  const t0 = performance.now(); let was = -1, moved = t0;
  const url = `/api/replay/ready?${rQuery()}&g=${g}`;
  while (on()) {
    const ac = new AbortController(), timer = setTimeout(() => ac.abort(), Math.max(1, t0 + most - performance.now()));   // (a link that drops everything)
    let frac = 1;   // (no answer: nothing to wait for, the frames say what is wrong)
    try { const r = await fetch(url, {signal: ac.signal}); if (r.ok) frac = +(await r.json()).ready; } catch (e) { /* as said */ }
    clearTimeout(timer);
    if (!on()) return;
    const now = performance.now();
    if (frac !== was) { was = frac; moved = now; }
    if (!(frac < 1) || now - t0 > most || now - moved > still) return;
    rBar(frac);
    await sleep(120);
  }
}
function rPrepStop() { PREP.n++; clearTimeout(PREP.timer); rBar(1); }
function rPrepare(g) {
  rPrepStop();
  const n = PREP.n, src = rQuery();
  const on = () => PREP.n === n && !R.playing && !document.hidden && rQuery() === src && $('#tab-replay').classList.contains('active');
  PREP.timer = setTimeout(() => rReady(g, on, PREP_MAX, PREP_MAX).then(() => { if (PREP.n === n) rBar(1); }), PREP_WAIT);
}
function rShow(f) {   // a frame that came: drawn, with its facts
  const I = R.info, meta = f.meta, t0 = performance.now();
  if ((f.era || 0) !== (R.era || 0)) return;   // asked before the frames changed their numbers: its number may name another frame now
  if (R.cut && R.cut[0] === meta.g) rSayHoles([R.cut], true); else rCrossed(R.shownG, meta.g);
  R.cut = null;
  rStale(false);
  R.img = f.bmp; R.meta = meta; R.g = meta.g; R.gone = null; R.shownG = meta.g; rNew(meta); rMeteorNav();
  // More frames than the timeline knows: the page takes the state this frame was read in, which the server checked
  // to hold the one the request named. Only when that one is still the state of the page: two states that both
  // hold a third may number their new frames differently.
  if (meta.total && meta.total > I.total && (!meta.gen || f.gen === I.gen)) {
    const was = I.total;
    I.total = meta.total; if (meta.gen) I.gen = meta.gen;
    if (R.v1 >= was - 1) R.v1 = Math.max(R.v1, I.total);   // (as load.js: a part shown that reached the end follows it, one moved elsewhere stays)
  }
  rDrawImage(); rDrawTimeline();
  const here = [...rDetected(), ...rExpected()].filter(t => R.g >= t.gbeg && R.g <= t.gend).map(t => { const e = gtOf(t); return e ? `${e.class} ${gtName(e)} (FMDT ${t.type} #${t.tid})` : `${t.type} #${t.tid}`; })
    .concat(gtEntries().filter(e => R.g >= e.gbeg && R.g <= e.gend).map(e => 'truth: ' + e.class));
  $('#r_info').classList.remove('err');
  $('#r_info').removeAttribute('data-changed');
  $('#r_info').textContent = `${utcStr(meta.utc)} · ${meta.video || (meta.event ? meta.event + ' (event)' : meta.segment)}${meta.encoded ? ` · ${meta.bits || 8} bits (${meta.encoded})` : meta.fmt ? ' · ' + meta.fmt : ''} · frame ${meta.frame + 1}/${meta.frames} · global ${meta.g + 1}/${I.total}` +
    (I.live ? (R.follow ? ' · LIVE' : ` · ${fmtDur(rSecs(meta.g, I.total - 1))} behind live`) : '') +
    ` · levels ${meta.black}-${meta.white}` + (here.length ? ' · ' + here.join(', ') : '') +
    ` · ${f.kb < 10 ? f.kb.toFixed(1) : Math.round(f.kb)} kB ${packName(meta)} · ${Math.round(f.ms)} ms`;
  if (f.tm) R.tm = {...f.tm, draw: performance.now() - t0, kb: f.kb, srv: meta.srv, pack: packName(meta)};
}
// The newest frame of the running night, for the live image: asked at the pace of the refresh whether the one before
// has come or not (LIVE_PIPE on their way at most: the machine makes one while another travels, the link is not idle
// while the page decodes), and shown in the order asked: one that comes after a newer one was shown is dropped.
export const LIVE_PIPE = 3;
const LIVE = {seq: 0, shown: 0};
export async function rLive() {
  const I = R.info; if (!I || !I.total) return;
  const seq = ++LIVE.seq, req = R.req, set = rKey();
  const f = await rLoad(-1);
  if (f.aborted || seq < LIVE.shown || req !== R.req || set !== rKey() || !R.follow || R.playing || R.info !== I) return;   // overtaken: a newer one shown, another frame asked, other settings, another night
  LIVE.shown = seq;
  if (!f.bmp) return rFailed(f);
  rShow(f);
}
export async function rFetch(g) {
  const I = R.info; if (!I || !I.total) { $('#r_info').classList.remove('err'); $('#r_info').setAttribute('data-changed', ''); $('#r_info').textContent = 'no frame yet'; return; }
  const live = g < 0;
  if (!live) g = Math.max(0, Math.min(I.total - 1, Math.round(g)));
  if (R.cut && R.cut[0] !== g) R.cut = null;
  const id = ++R.req; R.loading = true;
  if (!live) { rPrepStop(); rStale(true); }
  try {
    if (!live) rCancel(x => Math.abs(x - g) <= AROUND);
    const f = live ? await rLoad(-1) : await rGet(g);
    if (f.aborted || id !== R.req || R.info !== I) return;   // (another frame asked, or another source chosen meanwhile)
    if (!f.bmp) return rFailed(f, R.playing && f.gone);   // (a playback goes on over the frames that were not kept)
    rShow(f);
    if (!R.playing && !live) { rAround(f.meta.g); rPrepare(f.meta.g); }
  } finally { if (id === R.req) { R.loading = false; rStale(false); } }
}
export function rSeek(g) {
  rPause(); R.follow = false; $('#r_live').className = 'btn';
  R.g = Math.max(0, Math.min(rTotal() - 1, g));
  rMeteorNav();   // at once (the timeline is redrawn at the next screen refresh only)
  if (R.g < R.v0 || R.g > R.v1) { const s = R.v1 - R.v0; R.v0 = Math.max(0, R.g - s / 2); R.v1 = R.v0 + s; }
  rDrawTimeline(); rFetch(R.g);
}
// A cut of the timeline was clicked: the first frame after it, and what was missing is said with it, however far one comes from
export function rSeekCut(h) { R.cut = h; rSeek(h[0]); }
export function rPause() { R.playing = false; $('#r_play').textContent = '▶ Play'; $('#r_play').className = 'btn primary rnav'; }
// Playback: the frames are asked ahead, PIPE at a time, each for the moment it will be shown (the server makes
// several at once, the network brings the next ones while one is drawn), and shown in order at their time. The clock
// starts once the first frames are ready (rReady): what follows the frame shown is played, not skipped. A frame
// that comes late is shown at once, and the next ones asked further on: the playback keeps the speed of the night.
const PIPE = 4, HELD = 10;   // the frames on their way at most, and those on their way or waiting for their moment
const SPARE = 200, LATE = 150;   // ms: asked this much earlier than needed (one that is slow is not seen); shown late up to this before any is skipped
async function rPlayLoop(going) {   // going: the playback runs already, nothing is waited for
  const run = R.playRun = (R.playRun || 0) + 1, on = () => R.playing && R.playRun === run && $('#tab-replay').classList.contains('active');
  const rate = () => rFps() * parseFloat($('#r_speed').value) / 1000;                                    // frames per ms
  const due = g => R.t0 + (g - R.g0) / rate(), at = t => R.g0 + (t - R.t0) * rate();
  const step = () => Math.max(1, Math.round(rPeriod() * rate()));   // "refresh": frames from one image shown to the next (1: every frame)
  const ahead = [];   // {g, p, t, took}: the frames asked, in the order they are shown; took: ms, once it came
  rPrepStop();
  if (!going && step() <= 25 && !rGone(Math.round(R.g0))) { await rReady(Math.round(R.g0), on, PLAY_MAX, PLAY_STILL); if (R.playRun === run) rBar(1); }
  if (R.playRun !== run) return;   // (another playback started meanwhile)
  R.t0 = performance.now();
  let lat = 150, next = Math.round(R.g0), end = false, warmed = 0, zFrom = 0, zEnd = -1;   // warmed: when the end of a part not kept was last prepared   // lat: how long a frame takes to come (ms), measured
  if (on()) rCancel(x => x >= next);   // the frames asked behind are no longer needed (stopped meanwhile: the one asked since is)
  while (on()) {
    const now = performance.now(), last = rTotal() - 1;
    if (at(now) >= last && !ahead.length) { end = true; break; }
    // asked one refresh earlier than its own delay: this loop only asks when it has shown an image, once per refresh,
    // so a frame whose turn comes in between would be asked a refresh too late, and every image would come late
    const lead = lat + step() / rate() + 10 + SPARE;
    while (ahead.length < HELD && ahead.filter(a => a.took == null).length < PIPE && next <= last && due(next) - lead <= now) {
      const a = {g: next, p: rGet(next, step() <= 25), t: now, took: null};   // (further than a block of a video at each image: what follows is never shown)
      a.p.then(() => { a.took = performance.now() - a.t; });
      ahead.push(a);
      next = Math.max(next + step(), Math.round(at(now + lat - LATE)));   // skipped only when it would come later than that
    }
    if (!ahead.length) { await sleep(Math.max(1, Math.min(40, due(Math.min(next, last)) - lead - now))); continue; }
    const a = ahead[0], f = await a.p; ahead.shift();
    if (!on()) break;
    if (f.aborted) continue;   // cancelled meanwhile (other settings): the next ones
    if (f.gone) {   // not kept: the night goes on over them at its speed, the picture that says so counting its frames
      await sleep(Math.max(0, due(f.g) - performance.now()));   // (always a pause: Pause and the page stay alive on a slow machine)
      if (!on()) break;
      // two seconds before the images come back, the server is told to get them ready, a few times (a video is laid out
      // at the first call, decoded from the next): nothing was asked of it meanwhile. zEnd: the last frame not kept in
      // a row, over the ends of the segments, found once per part
      if (!(f.g <= zEnd && f.g >= zFrom)) { zFrom = f.g; zEnd = f.g; for (let z = rGone(zEnd); z; z = rGone(zEnd + 1)) zEnd = z[1]; }
      const t = performance.now();
      if (zEnd < last && (zEnd - f.g) / rate() < 2000 && t - warmed > 400) { warmed = t; fetch(`/api/replay/ready?${rQuery()}&g=${zEnd + 1}`).catch(() => {}); }
      R.req++; rFailed(f, true); R.shownId = null; R.nnew = (R.nnew || 0) + 1;
      rRate(true, true, step() / rate(), true);
      continue;
    }
    if (!f.bmp) { rFailed(f); break; }
    // (what THIS playback waited: a frame the page already had took its time before, often that of a whole block of a
    // video; counted, it made the playback believe itself late and skip frames)
    if (a.took > 2) lat = 0.8 * lat + 0.2 * a.took;
    const wait = due(f.meta.g) - performance.now();
    if (wait > 1) await sleep(wait);
    if (!on()) break;
    R.req++; rShow(f);   // a frame asked before the playback (rFetch) is not drawn over it
    rRate(true, true, step() / rate(), true);   // what is really shown per second, against what this speed and refresh ask
  }
  const I = R.info;   // null: another source chosen while this playback waited for a frame (rOpen), nothing left to do for it
  if (end && R.playRun === run && I && I.live) { R.follow = true; $('#r_live').className = 'btn danger'; }
  if (R.playRun === run) { rPause(); rRate(false); if (!end && I && !I.live) { rAround(R.g); rPrepare(R.g); } }
}

// ---- the refresh of the image: what is asked, what the page really shows ----
// How often a new image is shown: the newest frame of a running night followed or of a camera preview (live), a frame
// of the night played (playback: the speed stays that of Speed, the frames in between are skipped). "native" is the
// frame rate of the camera, "half native" one frame out of two. The choice is remembered apart for the two: live is a
// load for the machine that records (1 s until asked otherwise), a playback shows every frame until asked otherwise.
const PER = {mode: '', live: '1', play: 'native'};
const perMode = () => (R.src && R.src.kind === 'preview') || (R.info && R.info.live && R.follow && !R.playing) ? 'live' : 'play';
export function rPeriod() {   // ms between two images, for what is going on now (the select shows that choice)
  const m = perMode(); if (m !== PER.mode) { PER.mode = m; $('#r_period').value = PER[m]; $('#r_period').dataset.def = m === 'live' ? '1' : 'native'; levelMark($('#r_periodL')); }
  rPeriodNames();
  const v = $('#r_period').value, fps = rFps();
  return 1000 * Math.max(0.005, v === 'native' ? 1 / fps : v === 'half' ? 2 / fps : parseFloat(v) || 1);
}
const fpsTxt = v => (v >= 100 ? Math.round(v) : v >= 1 ? +v.toFixed(1) : +v.toFixed(2)) + ' fps';
function rPeriodNames() {   // the two native rates say what they are for this camera
  const fps = rFps(), o = $('#r_period').options, t = [`native (${fpsTxt(fps)})`, `half native (${fpsTxt(fps / 2)})`];
  [0, 1].forEach(i => { if (o[i].textContent !== t[i]) o[i].textContent = t[i]; });
}
// RATE: the last refreshes (c: when each one ended) and the last new images (d: when each one was shown), over a window
// of 3 s or 6 refreshes. The number shown is the rate of the new images; the refresh is "not held" when the refreshes
// themselves come slower than asked (an image takes longer to come than the period), said once per choice.
const RATE = {key: '', c: [], d: [], t: [], n: 0, drawn: 0, told: '', txt: null, tm: null, want: 0, shown: 0};
const tmTotal = t => t.wait + t.down + (t.unzip || 0) + (t.build || 0) + (t.png || 0) + (t.draw || 0);   // ms of one image, the request to the drawing
const mean = a => a.length < 2 ? 0 : 1000 * (a.length - 1) / (a[a.length - 1] - a[0]);   // events per second
export function rRate(on, asked, period, play) {   // play: a playback (period: ms between two frames shown at this speed)
  const el = $('#r_fps'), now = performance.now();
  const key = [period, play ? 'play' : 'live', R.src && R.src.kind, ($('#c_cam') || {}).value, $('#r_scale').value, packSel()].join('|');   // #c_cam: the camera of a preview (Campaign only: the Catalog has none)
  if (!on || document.hidden || key !== RATE.key) { RATE.key = key; RATE.late = 0; RATE.c = []; RATE.d = []; RATE.t = []; RATE.n = R.nnew || 0; RATE.drawn = 0; if (!on) { rRateDraw(el, '', '', ''); rRatePop(false); } if (!on || document.hidden) return; }
  if (!asked) return;
  const win = Math.max(3000, 6 * period);
  RATE.c.push(now); for (const n = R.nnew || 0; RATE.n < n; RATE.n++) RATE.d.push(now);   // the new images shown since the last look (rNew)
  if (R.tm && R.tm !== RATE.tm) { RATE.tm = R.tm; RATE.t.push(R.tm); if (RATE.t.length > Math.max(6, RATE.c.length)) RATE.t.shift(); }   // the steps of the same refreshes
  for (const a of [RATE.c, RATE.d]) while (a.length && now - a[0] > win) a.shift();
  if (now - RATE.drawn < 500) return;
  RATE.drawn = now; RATE.play = !!play;
  const d = RATE.d, want = 1000 / period;
  if (d.length < 2) return rRateDraw(el, null, '', 'Images shown per second by this page: not measured yet.');
  const stale = now - d[d.length - 1] > 3 * (d[d.length - 1] - d[0]) / (d.length - 1);   // no new image for a while: counted up to now
  const shown = stale ? 1000 * (d.length - 1) / (now - d[0]) : mean(d), done = mean(RATE.c);
  RATE.want = want; RATE.shown = shown; RATE.done = done; rRateDetail();
  const full = RATE.c.length >= 5 && now - RATE.c[0] >= 0.6 * win, late = RATE.isLate = full && done < 0.87 * want;
  const took = RATE.t.length ? Math.round(RATE.t.reduce((a, t) => a + tmTotal(t), 0) / RATE.t.length) : 0;
  // the mark before the number: held (90 % of what is asked or more), at the limit (60 %), not held. A live view
  // cannot show more new images than the camera makes: asked faster than that, it is held at the rate of the camera.
  const cap = !play && R.info && R.info.live && R.info.fps ? Math.min(want, R.info.fps) : want;
  const held = Math.min(shown / cap, done / want), lvl = !full ? '' : held >= 0.9 ? 'ok' : held >= 0.6 ? 'warn' : 'bad';
  const asks = `${play ? 'the playback' : 'the refresh'} asks ${fpsTxt(want).replace(' fps', '')} per second`, click = ' Click: where the time of a refresh goes, step by step.';
  if (!late) {
    RATE.late = 0;
    return rRateDraw(el, shown, lvl, lvl === 'warn' || lvl === 'bad' ? `This page shows ${fpsTxt(shown).replace(' fps', '')} new images per second (${asks}): ${lvl === 'bad' ? 'far from the rate asked' : 'at the limit of the rate asked'}. The refreshes come in time, not all of them bring a new image.` + click
      : `Images shown per second by this page, over the last seconds (${asks}).` + (lvl ? ' The rate asked is held.' : '') + click);
  }
  const tips = ['a slower refresh'].concat(+$('#r_scale').value < 4 ? ['a smaller Resolution (Image ▾)'] : [], packSel() ? [] : ['a Transfer compress (Image ▾)'], play ? ['a slower Speed'] : []);
  const why = (play ? `The playback asks ${fpsTxt(want).replace(' fps', '')} images per second and this page shows ${fpsTxt(shown).replace(' fps', '')}: the images come too slowly, frames are skipped to keep the speed of the night.`
    : `The refresh asked (${fpsTxt(want).replace(' fps', '')} per second) is not held: an image takes about ${took} ms to come (${LIVE_PIPE} on their way at once at most), this page shows ${fpsTxt(shown).replace(' fps', '')} per second.`) + ` Choose ${tips.join(tips.length > 2 ? ', ' : ' or ').replace(/, ([^,]*)$/, ' or $1')}. Click the number beside the refresh: where the time goes, step by step.`;
  rRateDraw(el, shown, lvl === 'bad' ? 'bad' : 'warn', why);
  RATE.late = RATE.late || now;
  if (RATE.told !== key && now - RATE.late >= 2000) { RATE.told = key; notify('warn', why, 12000); }   // said once per choice, when it lasts
}
// The button of the rate: a mark (RATE_IC), then the number in a place of constant width (999.9 at most, one decimal),
// so that nothing moves around it when the number or the mark changes. fps '': hidden; null: not measured yet.
const RATE_IC = {ok: 'check', warn: 'triangle-alert', bad: 'circle-alert', '': 'circle-dot'};
function rRateDraw(el, fps, lvl, title) {
  const txt = fps === '' ? '' : fps === null ? '–' : Math.min(999.9, fps).toFixed(1);
  const k = txt + '|' + lvl + '|' + title; if (k === RATE.txt) return;
  if (!txt) rRatePop(false);
  RATE.txt = k; el.hidden = !txt; el.className = 'btn rfps' + (lvl ? ' ' + lvl : ''); el.title = title;
  el.innerHTML = `<ui-icon name="${RATE_IC[lvl]}" size="sm"></ui-icon><span class="rfpsn">${txt}</span>fps`;
}

// The bubble of that number: where the time of one refresh goes, each step on average over the last refreshes. The
// machine says its own steps with each image (meta.srv), the browser when the request left and when its answer began
// (netAsk): the network is what is left of that, and the rest of the wait was spent in the browser (a request kept
// until a connection is free, an answer the page was too busy to take at once). A browser that says nothing of its
// requests: the whole wait less the machine is counted as the network.
export function rRatePop(open) {
  const p = $('#r_fpsPop'); if (p.hidden === !open) return;
  p.hidden = !open; $('#r_fps').setAttribute('aria-expanded', String(open));
  if (open) { rRateDetail(); placePop(p, $('#r_fps')); }
}
function rRateDetail() {
  const p = $('#r_fpsPop'), T = RATE.t; if (p.hidden) return;
  if (!T.length) { p.innerHTML = '<p class="note">no image yet</p>'; return; }
  const avg = f => { const v = T.map(f).filter(x => x != null && isFinite(x)); return v.length ? v.reduce((a, b) => a + b, 0) / v.length : null; };
  const last = T[T.length - 1], srv = k => avg(t => t.srv ? t.srv[k] : null), comp = srv('compress'), packed = srv('pack'), read = srv('read'), disk = srv('disk'), which = RATE.play ? 'frame' : 'newest frame';
  const zip = last.pack === 'png' ? '' : last.pack.split(' ')[0];   // deflate, zstd
  const mach = t => t.srv ? ['read', 'zero', 'image', 'pack'].reduce((a, k) => a + (t.srv[k] || 0), 0) : null, onSrv = avg(mach);
  // the wait for the answer: the network (and the machine, when it does not say its steps), and what the browser kept
  const timed = T.filter(t => t.net && t.net.ms != null).length * 2 >= T.length, out = t => timed ? (t.net.ms == null ? null : Math.min(t.wait, t.net.ms)) : t.wait;
  // the network: the size of an image, the speed it came at (its bytes over the time of its download, when that is long
  // enough to be measured), and what the images take of the network over time (their size, as often as they are asked)
  const kb = avg(t => t.kb), down = avg(t => t.down), link = down >= 1 ? 8 * kb / down : 0, used = 8 * kb * (RATE.done || 0) / 1000;   // Mbit/s
  const kB = v => (v < 10 ? v.toFixed(1) : Math.round(v)) + ' kB', mbit = v => (v < 10 ? v.toFixed(1) : Math.round(v)) + ' Mbit/s';
  const rows = [
    ['machine', disk == null ? 'read the ' + which : `read the ${which} on the disk`, disk == null ? read : disk],
    ['machine', 'decompress it, check it (CRC)', disk == null ? null : Math.max(0, read - disk)], ['machine', 'count its pixels at 0', srv('zero')], ['machine', 'image: pixels, levels, scale', srv('image')],
    ['machine', comp == null ? 'make the PNG (deflate inside)' : 'bit planes', packed == null ? null : packed - (comp || 0)],
    ['machine', `compress (${zip})`, comp],
    ['network', onSrv == null ? 'latency and machine (request out, first byte back)' : 'latency (request out, first byte back)', avg(t => out(t) == null ? null : Math.max(0, out(t) - (mach(t) || 0)))],
    ['network', `download (${kB(kb)}${link ? ' at ' + mbit(link) : ''})`, down],
    ['this page', 'wait in the browser (request, answer)', timed ? avg(t => out(t) == null ? null : t.wait - out(t)) : null],
    ['this page', `decompress (${last.pack})`, avg(t => t.unzip)], ['this page', 'image from the bit planes', avg(t => t.build)], ['this page', 'decode the PNG', avg(t => t.png)],
    ['this page', 'draw', avg(t => t.draw)],
  ].filter(r => r[2] != null);
  const total = rows.reduce((a, r) => a + r[2], 0), ms = v => v < 99.95 ? v.toFixed(1) : String(Math.round(v)), period = RATE.want ? 1000 / RATE.want : 0, busy = link ? Math.min(100, Math.round(100 * used / link)) : 0;
  let grp = '';
  p.innerHTML = `<table><colgroup><col class="cg"><col><col class="cn"><col class="cb"></colgroup><tr><th colspan="2">one ${RATE.play ? 'image' : 'refresh'}, on average over the last ${T.length}</th><th class="n">ms</th><th></th></tr>` + rows.map(r => {
    const g = r[0] === grp ? '' : r[0]; grp = r[0]; const sh = total ? 100 * r[2] / total : 0;
    return `<tr class="${g ? 'first' : ''}"><td class="g">${g}</td><td>${esc(r[1])}</td><td class="n">${ms(r[2])}</td><td class="b"><i style="width:${sh.toFixed(1)}%"></i></td></tr>`; }).join('') +
    `<tr class="first tot"><td class="g">total</td><td></td><td class="n">${ms(total)}</td><td></td></tr></table>` +
    `<p class="note">network: <b>${mbit(used)}</b> on average (${kB(kb)} an image, ${fpsTxt(RATE.done || 0).replace(' fps', '')} asked per second)${link ? ` · ${mbit(link)} while an image downloads (link busy ${busy} % of the time)` : ''}</p>` +
    `<p class="note${RATE.isLate ? ' warn' : ''}">asked: one image every ${ms(period)} ms (${fpsTxt(RATE.want)}) · shown: ${fpsTxt(RATE.shown)}${RATE.isLate ? ' · not held' : ''}` +
    ` · the images are asked ahead, up to ${RATE.play ? PIPE : LIVE_PIPE} at once: one may take longer than the period</p>`;
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  netWatch();
  $('#r_ovhide').onclick = () => ovHide(!OV.hide);
  new ResizeObserver(rFitCanvas).observe($('#r_imgBox'));
  new ResizeObserver(() => rDrawTimeline()).observe($('#r_tl'));   // drawn again whenever its size changes, whatever the reason
  // the frame of the image takes the room left by the panels beside it and by the height of the row (see dockLayout)
  (() => {   // the image in full screen, and back. In full screen only the frame of the image is shown: the tools of
    // the playback and of the display are moved into a bar of one line at its bottom (#r_fsBar), which a button
    // hides, and put back where they were on the way out. A browser that cannot put an element in full screen (a
    // phone of Apple) is given the frame over the whole page instead.
    const d = document, box = $('#r_imgBox'), b = $('#r_imgFs'), bar = $('#r_fsBar'), tg = $('#r_fsBarBtn');
    const can = !!(box.requestFullscreen || box.webkitRequestFullscreen);
    const fsEl = () => d.fullscreenElement || d.webkitFullscreenElement;
    let page = false, back = [];   // page: over the whole page, without the browser; back: [tool, its parent, what followed it]
    const tools = () => [$('#r_play').closest('.tgrp'), $('#r_pvgrp'), $('#r_speed').closest('label'), $('#r_live'), $('#r_periodL'), $('#r_fps'), $('#r_fpsPop'),
                         $('#r_imgSetBtn').closest('.setw'), $('#r_camW'), $('#r_drawBtn').closest('.setw'), $('#r_ovhide')].filter(Boolean);
    const pops = () => { imgPop(false); drawPop(false); rRatePop(false); if ($('#r_camPop')) { $('#r_camPop').hidden = true; $('#r_camBtn').classList.remove('primary'); } };
    const barSet = on => { bar.hidden = !on; tg.textContent = on ? '▾' : '▴ toolbar'; tg.title = on ? 'Hide the toolbar' : 'Show the toolbar: playback, speed, Image, Draw...'; };
    const upd = () => {
      const on = page || fsEl() === box;
      if (on && !back.length) {
        pops();
        tools().forEach(e => { back.push([e, e.parentNode, e.nextSibling]); bar.appendChild(e); });
      } else if (!on && back.length) {
        pops();
        back.reverse().forEach(([e, p, n]) => p.insertBefore(e, n)); back = [];
      }
      box.classList.toggle('fs', on); box.classList.toggle('fspage', page); tg.hidden = !on;
      barSet(on && store('r_fsbar') !== '0');
      b.textContent = on ? '⛶ exit' : '⛶'; b.classList.toggle('primary', on); setTimeout(rFitCanvas, 50);
    };
    b.onclick = ev => {
      ev.stopPropagation();
      if (!can) { page = !page; return upd(); }
      if (fsEl() === box) (d.exitFullscreen || d.webkitExitFullscreen).call(d);
      else { const r = (box.requestFullscreen || box.webkitRequestFullscreen).call(box); if (r && r.catch) r.catch(e => notify('error', 'Full screen refused: ' + e.message)); }
    };
    tg.onclick = ev => { ev.stopPropagation(); pops(); store('r_fsbar', bar.hidden ? '1' : '0'); barSet(bar.hidden); };
    // (Esc leaves the full screen first, as the browser does: before the handlers that unselect; a bubble open closes first)
    d.addEventListener('keydown', e => { if (e.key === 'Escape' && page && !box.querySelector('.pop:not([hidden])')) { e.stopPropagation(); page = false; upd(); } }, true);
    d.addEventListener('fullscreenchange', upd); d.addEventListener('webkitfullscreenchange', upd);
  })();
  (() => {   // the refresh: one choice for the live image, one for the playback, each remembered by this browser
    const ok = v => v && [...$('#r_period').options].some(o => o.value === v);
    if (ok(store('r_period'))) PER.live = store('r_period');
    if (ok(store('r_period_play'))) PER.play = store('r_period_play');
    $('#r_period').addEventListener('change', () => { const m = PER.mode || perMode(); PER[m] = $('#r_period').value; store(m === 'live' ? 'r_period' : 'r_period_play', PER[m]); });
    rPeriod(); })();
  $('#r_fps').onclick = e => { e.stopPropagation(); rRatePop($('#r_fpsPop').hidden); };
  document.addEventListener('click', e => { if (!$('#r_fpsPop').hidden && !e.target.closest('#r_fpsPop') && !e.target.closest('#r_fps')) rRatePop(false); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#r_fpsPop').hidden) { e.stopPropagation(); rRatePop(false); } }, true);
  ['resize', 'scroll'].forEach(ev => window.addEventListener(ev, () => placePop($('#r_fpsPop'), $('#r_fps')), {passive: true}));
  $('#r_keysBtn').onclick = keysHelp;
  OVTV = (() => { try { const v = JSON.parse(store('ov_types') || 'null'); return v && typeof v === 'object' ? v : {}; } catch (e) { return {}; } })();
  // global: every type to it. The same scale as the sliders of the types (0 to 100), but it stops at 5 %: 0 would hide everything
  $('#r_ovalpha').addEventListener('input', () => { const a = $('#r_ovalpha'); if (+a.value < 5) a.value = 5; store('ov_r_ovalpha', a.value); ovAllGlobal(); });
  $('#r_ovSame').onclick = ovAllGlobal;
  try { DRAW.pos = JSON.parse(store('draw_pos') || 'null'); DRAW.size = JSON.parse(store('draw_size') || 'null'); } catch (e) {}
  window.addEventListener('resize', placeDraw, {passive: true});
  window.addEventListener('scroll', () => { if (!DRAW.pos) placeDraw(); }, {passive: true});   // moved by hand: stays where it is
  (() => {   // move by the title bar, resize by the bottom-right corner (both kept)
    const p = $('#r_drawPop'), h = $('#r_drawHead'); let mv = null, rs = null;
    h.addEventListener('mousedown', e => { if (e.target.closest('button')) return; e.preventDefault();
      const r = p.getBoundingClientRect(); mv = [e.clientX - r.left, e.clientY - r.top]; });
    p.addEventListener('mousedown', e => { const r = p.getBoundingClientRect(); rs = e.clientX > r.right - 20 && e.clientY > r.bottom - 20 ? [r.width, r.height] : null; });
    window.addEventListener('mousemove', e => { if (!mv) return;
      DRAW.pos = [e.clientX - mv[0], e.clientY - mv[1]]; placeDraw(); });
    window.addEventListener('mouseup', () => {
      if (mv || rs) DRAW.justDragged = true;   // the click that ends a drag must not close the panel
      if (mv) { mv = null; const r = p.getBoundingClientRect(); DRAW.pos = [Math.round(r.left), Math.round(r.top)]; store('draw_pos', JSON.stringify(DRAW.pos)); }
      if (rs) { const r = p.getBoundingClientRect(); if (Math.abs(r.width - rs[0]) > 2 || Math.abs(r.height - rs[1]) > 2) {
        DRAW.size = [Math.round(r.width), Math.round(r.height)]; store('draw_size', JSON.stringify(DRAW.size)); } rs = null; }
    });
    $('#r_drawReset').onclick = e => { e.stopPropagation(); DRAW.pos = DRAW.size = null; store('draw_pos', 'null'); store('draw_size', 'null'); placeDraw(); };
  })();
  $('#r_imgSetBtn').onclick = e => { e.stopPropagation(); drawPop(false); imgPop($('#r_imgPop').hidden); };
  document.addEventListener('click', e => { if (!$('#r_imgPop').hidden && !e.target.closest('#r_imgPop') && !e.target.closest('#r_imgSetBtn')) imgPop(false); });
  // Esc closes the panel and nothing else (capture, not passed on): the object selected stays selected
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#r_imgPop').hidden) { e.stopPropagation(); imgPop(false); } }, true);
  ['resize', 'scroll'].forEach(ev => window.addEventListener(ev, () => placePop($('#r_imgPop'), $('#r_imgSetBtn')), {passive: true}));
  $('#r_drawBtn').onclick = e => { e.stopPropagation(); imgPop(false); drawPop($('#r_drawPop').hidden); };
  document.addEventListener('click', e => {
    if (DRAW.justDragged) { DRAW.justDragged = false; return; }
    if (!$('#r_drawPop').hidden && !e.target.closest('#r_drawPop') && !e.target.closest('#r_drawBtn')) drawPop(false);
  });
  document.addEventListener('mousedown', () => { DRAW.justDragged = false; }, true);
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#r_drawPop').hidden) { e.stopPropagation(); drawPop(false); } }, true);
  ['r_tracks', 'r_ovgt', 'r_ovtxt', 'r_ovstyle', 'r_ovalpha'].forEach(id => { const el = $('#' + id), cb = el.type === 'checkbox', v = store('ov_' + id);
    if (v != null) { if (cb) el.checked = v === '1'; else el.value = v; }
    el.addEventListener('change', () => { store('ov_' + id, cb ? (el.checked ? '1' : '0') : el.value); if (OV.hide) ovHide(false); else rDrawImage(); }); });
  ovAlphaLbl();
  // text size: redrawn while the slider moves
  // (kept under another name than the former size, in pixels of the image: that one would be far too large now)
  (() => { const el = $('#r_ovtxtsz'), v = store('ov_txt_px'), lbl = () => { $('#r_ovtxtszV').textContent = el.value + ' px'; };
    if (v != null) el.value = v;
    lbl();
    el.addEventListener('input', () => { lbl(); store('ov_txt_px', el.value); rDrawImage(); }); })();
  $('#r_play').onclick = () => {
    if (R.playing) return rPause();
    if (!rTotal()) return;
    if (R.g >= rTotal() - 1) R.g = 0;
    R.follow = false; $('#r_live').className = 'btn';
    R.playing = true; R.t0 = performance.now(); R.g0 = R.g; $('#r_play').textContent = '⏸ Pause'; $('#r_play').className = 'btn pausebtn rnav'; rPlayLoop();
  };
  // Transfer compress: zstd decoded in WebAssembly by default (the fastest, measured on the Wi-Fi of the machine), else
  // deflate where the browser can inflate; the choice is remembered by this browser (r_pack; r_compact = 0, the former
  // check box switched off: none)
  const cp = $('#r_pack'), saved = store('r_pack');
  if (typeof DecompressionStream !== 'function') cp.querySelector('option[value=deflate]').disabled = true;
  if (typeof WebAssembly !== 'object') cp.querySelector('option[value=zstd-wasm]').disabled = true;
  const best = typeof WebAssembly === 'object' ? 'zstd-wasm' : 'deflate';
  cp.value = ['', 'deflate', 'zstd', 'zstd-wasm'].includes(saved) ? saved : store('r_compact') === '0' ? '' : best;
  if (cp.selectedOptions[0] && cp.selectedOptions[0].disabled) cp.value = cp.querySelector('option[value=deflate]').disabled ? '' : 'deflate';
  cp.addEventListener('change', () => { store('r_pack', cp.value); });
  // another speed while playing: it goes on from the frame shown (the clock of the playback starts again there)
  const speeds = () => {   // Standard: three of them
    const s = $('#r_speed');
    [...s.options].forEach(o => { o.hidden = o.disabled = std() && !o.selected && !['0.5', '1', '2'].includes(o.value); });   // (the one in use stays)
  };
  speeds(); document.addEventListener('ui-level', speeds);
  $('#r_speed').addEventListener('change', () => { if (R.playing) { R.g0 = R.g; rPlayLoop(true); } });   // (from here, with a loop of its own: the frames the other one holds are too far apart)
  $('#r_live').onclick = () => { rPause(); R.follow = true; $('#r_live').className = 'btn danger';
    // (the part shown goes to the end of the night with the zoom it has)
    if (R.v1 < rTotal() - 1) { const s = R.v1 - R.v0; R.v1 = rTotal(); R.v0 = Math.max(0, R.v1 - s); }
    rFetch(-1); };
}
