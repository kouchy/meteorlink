import {$, ask, esc, fmtDur, notify, OV, setNet} from '../core.js';
import {FKC, GTC, PAL, store} from '../shell.js';
import {sleep} from '../start/form.js';
import {R, rDetected, rExpected, rFps, rTotal, utcStr} from './source.js';
import {gtEntries, gtName, gtOf, rActions} from './groundtruth.js';
import {rDrawImage, rDrawTimeline} from './draw.js';
import {rMeteorNav} from './navigate.js';

// what is drawn over the image: kept from one visit to the next
export function ovHide(v) { OV.hide = v; const b = $('#r_ovhide'); b.textContent = v ? 'Show (h)' : 'Hide (h)'; b.classList.toggle('primary', v); rDrawImage(); }
export function rFitCanvas() {   // the image fills its frame, whatever the size of the frame, and keeps its proportions
  const b = $('#r_imgBox'), c = $('#r_img'), ar = c.width / c.height; if (!b.clientWidth || !ar) return;
  const w = Math.floor(Math.min(b.clientWidth, b.clientHeight * ar));
  c.style.maxWidth = c.style.maxHeight = 'none'; c.style.width = w + 'px'; c.style.height = Math.floor(w / ar) + 'px';
}
// The shortcuts of the tab on one sheet (button next to the mission, or the ? key). One list, KEYS, for the sheet:
// a shortcut added to the keydown handler below gets its line here. A line: [keys, what it does, device], device
// 'm' = a gesture of the mouse, 'km' = a key or the mouse, none = keyboard; each gets its icon(s) in front. Keys are split on spaces (\u00a0 inside a name);
// between them, + = pressed together, / = one or the other, … = a range.
const KEYS = [
  ['Playback', [['Space', 'play / pause'], ['← / →', 'one step back / forward (1 frame at ×1, 2 at ×2…)'], ['Shift + ← / →', '25 steps'],
    ['n / p', 'next / previous meteor'], ['b', 'begin: back to the first frame'], ['l', 'back to live (recorded night: last frame)']]],
  ['Timeline', [['↑ / ↓', 'zoom in / out (after a click in the list: row above / below)'], ['Shift + ↑ / ↓', 'zoom, always'],
    ['d / double-click', 'the whole timeline', 'km'], ['wheel', 'zoom at the pointer, unless “Wheel zoom” is off', 'm'],
    ['left\u00a0click', 'go to this frame; on a marker: select the object', 'm'], ['left\u00a0click + drag', 'hold the button and move: travel along the night', 'm']]],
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
  return ask({title: 'Shortcuts · Camera / Replay', yes: 'Close', no: '', html: '<div class="keys">' + KEYS.map(([g, L]) =>
    `<section><h3>${g}</h3><table>${L.map(([k, t, d]) => `<tr><td class="dev">${dv(d)}</td><td>${kb(k)}</td><td>${esc(t)}</td></tr>`).join('')}</table></section>`).join('') + '</div>' +
    '<p class="keysnote">On a Mac, <kbd>Ctrl</kbd> is the <kbd>⌘</kbd> Command key (Ctrl works too).</p>'});
}
// opacity of the drawings: a global slider + one per type of object (the colours of the image / timeline / list)
const OVT = [['fmdt_meteor', 'FMDT meteor, not reviewed', () => FKC.meteor], ['meteor', 'meteor (label)', () => GTC.meteor],
  ['false positive', 'false positive', () => GTC['false positive']], ['plane', 'plane', () => GTC.plane],
  ['satellite', 'satellite', () => GTC.satellite], ['star', 'star', () => FKC.star],
  ['other', 'other', () => GTC.other], ['noise', 'noise', () => FKC.noise],
  ['selected', 'selected object', () => PAL.select]];   // the object being labelled: its own level (10-100 %, 80 % by default)
const OV_SEL_DEF = 80;
let OVTV;   // set in init()
const ovGlobal = () => +$('#r_ovalpha').value || 45;
export const ovTxtSize = () => +$('#r_ovtxtsz').value || 34;   // names on the image, in image pixels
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
      `<span class="dot${sel ? ' ring' : ''}" style="--c:${col()}"></span><span title="${sel ? 'the object selected for labelling, whatever its type: never hidden (10 % at least); not changed by the global slider' : ''}">${esc(lbl)}</span>` +
      `<input type="range" min="0" max="100" step="5" value="${v}" data-ovt="${esc(k)}"><span class="v" data-ovv="${esc(k)}">${v} %</span>`; }).join('');
  $('#r_ovRows').querySelectorAll('[data-ovt]').forEach(r => r.addEventListener('input', () => {
    const k = r.dataset.ovt;
    if (k === 'selected' && +r.value < 10) r.value = 10;   // same scale as the other sliders, but never under 10 %
    OVTV[k] = +r.value; store('ov_types', JSON.stringify(OVTV));
    $('#r_ovRows').querySelector(`[data-ovv="${CSS.escape(k)}"]`).textContent = r.value + ' %'; ovAlphaLbl(); rDrawImage(); }));
}
function ovAllGlobal() {   // every type to the global value; the selected object keeps its own level
  OVTV = OVTV.selected != null ? {selected: OVTV.selected} : {}; store('ov_types', JSON.stringify(OVTV)); ovRows(); ovAlphaLbl(); rDrawImage();
}
// a bubble always entirely on the screen: placed under its button, pushed left / up to fit, scrolls inside if too high
export function placePop(pop, btn, left) {   // left: against the left edge of the screen (keeps the image visible)
  if (pop.hidden) return;
  // visible area WITHOUT the scrollbar (innerWidth counts it: the right edge of the bubble went under it)
  const M = 8, b = btn.getBoundingClientRect(), VW = document.documentElement.clientWidth, VH = document.documentElement.clientHeight;
  Object.assign(pop.style, {position: 'fixed', right: 'auto', left: '0px', top: '0px', maxHeight: '', overflowY: ''});
  const w = pop.offsetWidth, top = b.bottom + 6, room = VH - top - M;
  pop.style.left = (left ? M : Math.max(M, Math.min(b.left, VW - w - M))) + 'px';
  if (pop.offsetHeight > room && b.top - 6 - M > room) {   // more room above the button: open upwards
    const up = Math.min(pop.offsetHeight, b.top - 6 - M);
    pop.style.top = (b.top - 6 - up) + 'px'; pop.style.maxHeight = up + 'px'; pop.style.overflowY = 'auto';
  } else {
    pop.style.top = top + 'px';
    if (pop.offsetHeight > room) { pop.style.maxHeight = Math.max(120, room) + 'px'; pop.style.overflowY = 'auto'; }
  }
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
export async function rFetch(g) {
  const I = R.info; if (!I || !I.total) { $('#r_info').textContent = 'no frame yet'; return; }
  g = g < 0 ? -1 : Math.max(0, Math.min(I.total - 1, Math.round(g)));   // -1: newest frame (live follow)
  const id = ++R.req; R.loading = true;
  const q = new URLSearchParams({g, scale: $('#r_scale').value, gain: $('#r_gain').value, stretch: $('#r_stretch').value, auto: $('#r_auto').checked ? '1' : '0'});
  const url = R.src.kind === 'demo' ? '/api/demo/frame.png?' + q : `/api/replay/frame.png?folder=${encodeURIComponent(R.src.folder)}&` + q;
  const t0 = performance.now();
  try {
    const r = await fetch(url).catch(() => null);
    if (!r) { setNet(true); $('#r_info').textContent = 'no answer from the dashboard'; rPause(); return; }
    if (!r.ok) { $('#r_info').textContent = 'error: ' + ((await r.json().catch(() => ({}))).error || r.status); rPause(); return; }
    const meta = JSON.parse(r.headers.get('X-Frame-Meta') || '{}');
    const bmp = await createImageBitmap(await r.blob());
    if (id !== R.req) return;
    R.img = bmp; R.meta = meta; R.g = meta.g; rMeteorNav();
    if (meta.total && meta.total > I.total) { I.total = meta.total; if (R.follow) R.v1 = Math.max(R.v1, I.total); }
    rDrawImage(); rDrawTimeline();
    if (R.src.kind === 'demo') rActions();
    const here = [...rDetected(), ...rExpected()].filter(t => R.g >= t.gbeg && R.g <= t.gend).map(t => { const e = gtOf(t); return e ? `${e.class} ${gtName(e)} (FMDT ${t.type} #${t.tid})` : `${t.type} #${t.tid}`; })
      .concat(gtEntries().filter(e => R.g >= e.gbeg && R.g <= e.gend).map(e => 'truth: ' + e.class));
    $('#r_info').textContent = `${utcStr(meta.utc)} · ${meta.video || meta.segment}${meta.fmt ? ' · ' + meta.fmt : ''} · frame ${meta.frame + 1}/${meta.frames} · global ${meta.g + 1}/${I.total}` +
      (I.live ? (R.follow ? ' · LIVE' : ` · ${fmtDur((I.total - 1 - meta.g) / rFps())} behind live`) : '') +
      ` · levels ${meta.black}-${meta.white}` + (here.length ? ' · ' + here.join(', ') : '') + ` · ${Math.round(performance.now() - t0)} ms`;
  } finally { if (id === R.req) R.loading = false; }
}
export function rSeek(g) {
  rPause(); R.follow = false; $('#r_live').className = 'btn';
  R.g = Math.max(0, Math.min(rTotal() - 1, g));
  rMeteorNav();   // at once (the timeline is redrawn at the next screen refresh only)
  if (R.g < R.v0 || R.g > R.v1) { const s = R.v1 - R.v0; R.v0 = Math.max(0, R.g - s / 2); R.v1 = R.v0 + s; }
  rDrawTimeline(); rFetch(R.g);
}
export function rPause() { R.playing = false; $('#r_play').textContent = '▶ Play'; $('#r_play').className = 'btn primary rnav'; }
async function rPlayLoop() {
  while (R.playing && $('#tab-replay').classList.contains('active')) {
    const g = R.g0 + (performance.now() - R.t0) / 1000 * rFps() * parseFloat($('#r_speed').value);
    if (g >= rTotal() - 1) { if (R.info.live) { R.follow = true; $('#r_live').className = 'btn danger'; } rPause(); break; }
    await rFetch(g);
    await sleep(5);
  }
  rPause();
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  $('#r_ovhide').onclick = () => ovHide(!OV.hide);
  new ResizeObserver(rFitCanvas).observe($('#r_imgBox'));
  new ResizeObserver(() => rDrawTimeline()).observe($('#r_tl'));   // drawn again whenever its size changes, whatever the reason
  // the frame of the image takes the room left by the panels beside it and by the height of the row (see dockLayout)
  (() => {   // the image alone in full screen, and back
    const d = document, box = $('#r_imgBox'), b = $('#r_imgFs');
    const fsEl = () => d.fullscreenElement || d.webkitFullscreenElement;
    if (!(box.requestFullscreen || box.webkitRequestFullscreen)) { b.style.display = 'none'; return; }
    b.onclick = ev => {
      ev.stopPropagation();
      if (fsEl() === box) (d.exitFullscreen || d.webkitExitFullscreen).call(d);
      else { const r = (box.requestFullscreen || box.webkitRequestFullscreen).call(box); if (r && r.catch) r.catch(e => notify('error', 'Full screen refused: ' + e.message)); }
    };
    const upd = () => { const on = fsEl() === box; b.textContent = on ? '⛶ exit' : '⛶'; b.classList.toggle('primary', on); setTimeout(rFitCanvas, 50); };
    d.addEventListener('fullscreenchange', upd); d.addEventListener('webkitfullscreenchange', upd);
  })();
  (() => { const v = store('r_period'); if (v && [...$('#r_period').options].some(o => o.value === v)) $('#r_period').value = v;
    $('#r_period').addEventListener('change', () => store('r_period', $('#r_period').value)); })();
  $('#r_keysBtn').onclick = keysHelp;
  OVTV = (() => { try { const v = JSON.parse(store('ov_types') || 'null'); return v && typeof v === 'object' ? v : {}; } catch (e) { return {}; } })();
  $('#r_ovalpha').addEventListener('input', () => { store('ov_r_ovalpha', $('#r_ovalpha').value); ovAllGlobal(); });   // global: every type to it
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
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#r_imgPop').hidden) imgPop(false); });
  ['resize', 'scroll'].forEach(ev => window.addEventListener(ev, () => placePop($('#r_imgPop'), $('#r_imgSetBtn')), {passive: true}));
  $('#r_drawBtn').onclick = e => { e.stopPropagation(); imgPop(false); drawPop($('#r_drawPop').hidden); };
  document.addEventListener('click', e => {
    if (DRAW.justDragged) { DRAW.justDragged = false; return; }
    if (!$('#r_drawPop').hidden && !e.target.closest('#r_drawPop') && !e.target.closest('#r_drawBtn')) drawPop(false);
  });
  document.addEventListener('mousedown', () => { DRAW.justDragged = false; }, true);
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && !$('#r_drawPop').hidden) drawPop(false); });
  ['r_tracks', 'r_ovgt', 'r_ovtxt', 'r_ovstyle', 'r_ovalpha', 'r_ovtxtsz'].forEach(id => { const el = $('#' + id), cb = el.type === 'checkbox', v = store('ov_' + id);
    if (v != null) { if (cb) el.checked = v === '1'; else el.value = v; }
    el.addEventListener('change', () => { store('ov_' + id, cb ? (el.checked ? '1' : '0') : el.value); if (OV.hide) ovHide(false); else rDrawImage(); }); });
  ovAlphaLbl();
  // text size: redrawn while the slider moves
  (() => { const el = $('#r_ovtxtsz'), lbl = () => { $('#r_ovtxtszV').textContent = el.value + ' px'; }; lbl();
    el.addEventListener('input', () => { lbl(); store('ov_r_ovtxtsz', el.value); rDrawImage(); }); })();
  $('#r_play').onclick = () => {
    if (R.playing) return rPause();
    if (!rTotal()) return;
    if (R.g >= rTotal() - 1) R.g = 0;
    R.follow = false; $('#r_live').className = 'btn';
    R.playing = true; R.t0 = performance.now(); R.g0 = R.g; $('#r_play').textContent = '⏸ Pause'; $('#r_play').className = 'btn pausebtn rnav'; rPlayLoop();
  };
  $('#r_live').onclick = () => { rPause(); R.follow = true; $('#r_live').className = 'btn danger'; R.v1 = Math.max(R.v1, rTotal()); rFetch(-1); };
}
