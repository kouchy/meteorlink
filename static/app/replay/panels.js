import {$, esc, placePop} from '../base/core.js';
import {store, US} from '../base/theme.js';
import {rDrawImage, rDrawTimeline} from './draw.js';
import {rList} from './list.js';
import {rFitCanvas, rPause} from './overlays.js';

// ---------------- Ground truth and object list panels: where they go (drag the grip, or the three small buttons) ----------------
// Each panel is under the timeline (its home; the timeline itself under the preview), or left / right of the preview; the panels at the same side are stacked.
// A page may add panels of its own (dockAdd: MeteorLink Catalog, its thumbnail and FMDT panels), with the same grip
// (.gt-grip) and the same three buttons (.gt-docks [data-dock]).
const DOCK = {gt: {bar: '#gt_bar', home: '#gt_dockB', key: 'gt_dock', size: 'gt_size', w: 340},
  ol: {bar: '#ol_bar', home: '#ol_dockB', key: 'ol_dock', size: 'ol_size', w: 460}, tb: {bar: '#tl_bar', home: '#tl_dockB', key: 'tl_dock', w: 340}};
// Under the preview, the blocks are one above the other (#r_below): each in its place (.below, data-b), in the order chosen by dragging
// one (r_below: their keys), with a bar under it to drag: the height of what it holds (LAY.b; double-click: the usual one).
const BELOW = ['tb', 'dl', 'gt', 'ol'];
const places = () => [...$('#r_below').children], placeOf = k => places().find(u => u.dataset.b === k);
const TALL = {tb: '#r_tl', dl: '.dl-body', gt: '.gt-body', ol: '#r_listBox'};   // what the bar makes higher or lower
function orderSet(keys) {   // those not named (a block that is new) go after the one they follow by default
  const have = places().map(u => u.dataset.b), K = keys.filter((k, i) => have.includes(k) && keys.indexOf(k) === i);
  const first = [...BELOW, ...have.filter(k => !BELOW.includes(k))];
  first.forEach((k, i) => { if (have.includes(k) && !K.includes(k)) K.splice(K.indexOf(first.slice(0, i).reverse().find(x => K.includes(x))) + 1, 0, k); });
  if (K.join() === have.join()) return;
  const box = $('#r_listBox'), at = box.scrollTop;
  K.forEach(k => $('#r_below').append(placeOf(k)));
  box.scrollTop = at;   // (moved in the document, the list would begin again at its top)
}
const orderKept = () => (store('r_below') || '').split(',').filter(Boolean);
// the places that hold nothing take no room; the heights chosen, on a wide screen
function belowLayout() {
  for (const u of places()) {
    const k = u.dataset.b, bar = DOCK[k] && $(DOCK[k].bar), here = bar && u.contains(bar) && bar.style.display !== 'none' && !bar.hidden;
    u.classList.toggle('empty', !here); if (!bar) continue;
    const h = !small() && here && (LAY.b || {})[k]; bar.classList.toggle('sized', !!h);
    if (h) bar.style.setProperty('--below-h', h + 'px'); else bar.style.removeProperty('--below-h');
    u.querySelector(':scope > .bsplit').classList.toggle('idle', folded(k) || !TALL[k] || bar.classList.contains('notl') || (k === 'tb' && folded('tl')));
  }
}
function belowDrag(k) {
  splitDrag(placeOf(k).querySelector(':scope > .bsplit'), () => $(DOCK[k].bar).querySelector(TALL[k]).offsetHeight,
    (h, dx, dy) => { LAY.b = {...LAY.b, [k]: Math.round(Math.max(US(k === 'tb' ? 44 : 80), Math.min(4000, h + dy)))}; },
    () => { LAY.b = {...LAY.b}; delete LAY.b[k]; });
}
// Layout of the view (this browser): one row, [panels at the left] | preview | [panels at the right], resized by bars
// to drag, never by a corner: a vertical bar between the preview and a column of panels (width of the column: its
// panels always have the same width), a horizontal bar between two stacked panels (share of the height; three
// or more: a bar between each two, each panel its own share), and a horizontal bar under the row (its height: the
// preview and the panels follow). Double-click on a bar: default.
let LAY;   // set in init()
const laySave = () => store('r_layout', JSON.stringify(LAY));
const SIDES = {left: {dock: '#gt_dockL', split: '#r_splitL', w: 'wl', f: 'fl'}, right: {dock: '#gt_dockR', split: '#r_splitR', w: 'wr', f: 'fr'}};
const PV_MIN = 320, COL_MIN = 220, PAN_MIN = 0.15, PAN_PX = 60;   // px left to the preview, px of a column, least share of two stacked panels, least height of one of three or more
const dockIds = side => Object.keys(DOCK).filter(k => { const b = $(DOCK[k].bar); return b.parentElement === $(SIDES[side].dock) && b.style.display !== 'none' && !b.hidden; });
const dockTop = ids => ids.includes(LAY.top) ? LAY.top : ids[0];   // the panel shown above the others
const colWidth = (side, ids) => LAY[SIDES[side].w] || Math.max(...ids.map(k => US(DOCK[k].w)));
// A phone (static/ui/phone.css, which says so with --one-column on the view) has one place for each thing: the panels
// under the timeline, the playback bar under the image, the height of the view its own. The places and the height chosen
// on a wide screen are kept as they are, and taken again when the screen is wide again.
const small = () => getComputedStyle($('#r_view')).getPropertyValue('--one-column').trim() === '1';
let wasSmall = false;
function smallFit() {
  if (small() === wasSmall) return;
  wasSmall = !wasSmall;
  Object.keys(DOCK).forEach(id => dockSet(id, store(DOCK[id].key)));
  tpSet(store('r_tp'), true); dockLayout(); rFitCanvas(); detSet();
}
// Each block (timeline, ground truth, list; on a phone the preview too) folds to one line, to leave the screen to the others: a click on
// its head, or the chevron at the end of it (.foldbtn). What it holds is then said in a few words (.fold-sum).
// The timeline can also be made lower (its lanes thinner). Kept in this browser (r_fold_<block>).
const FOLD = {pv: '#r_pvBox', gt: '#gt_bar', ol: '#ol_bar', tb: '#tl_bar', tl: '#r_tl'};   // tb: the block of the timeline; tl: the timeline made lower
const foldBtn = k => $(`[data-fold="${k}"]`);
const folded = k => !!FOLD[k] && $(FOLD[k]).classList.contains('folded');
// What the line of a folded block says: taken from what the block itself shows
const SUMS = {tb: ['#r_info', t => /^\d{4}-\d\d-\d\d \d\d:/.test(t) ? t.slice(11, 19) + ' UTC' : ''], gt: ['#gt_review .rvline', t => t], ol: ['#r_list', () => {
  const n = document.querySelectorAll('#r_list tr[data-i]').length; return n ? `${n.toLocaleString('en')} object${n === 1 ? '' : 's'}` : ''; }]};
function foldSum(k) {
  const to = $(`[data-sum="${k}"]`), from = SUMS[k] && $(SUMS[k][0]); if (!to) return;
  const t = folded(k) && from ? SUMS[k][1](from.textContent.replace(/\s+/g, ' ').trim()) : '';
  if (to.textContent !== t) to.textContent = t;
}
// The head of a block: a click folds it, unless it is on what the head holds (its buttons, its menus, the grip)
const IN_HEAD = 'button, a, input, select, label, summary, .pop, .gt-grip, .tl-marks, #r_transport, #r_srcbar';
function foldWire(k) {
  const b = foldBtn(k), turn = () => foldSet(k, !folded(k));
  b.onclick = turn;   // (the head leaves it alone: it is a button)
  if (k === 'tl') return;
  const head = b.parentElement; head.classList.add('foldhead');
  let from = null;   // (a drag begun on the grip ends with a click on the head)
  head.addEventListener('pointerdown', e => { from = e.target; });
  head.addEventListener('click', e => { if ((k !== 'pv' || small()) && ![e.target, from].some(x => x && x.closest && x.closest(IN_HEAD))) turn(); });
  if (SUMS[k]) new MutationObserver(() => foldSum(k)).observe($({tb: '#r_info', gt: '#gt_review', ol: '#r_list'}[k]), {childList: true, subtree: true, characterData: true});
}
// The details under the timeline (its legend, the line that says which frame is shown): shown or not with the button of
// the block, kept in this browser. Never chosen: shown under the image on a wide screen, neither beside it nor on a phone (the style sheets do it, from data-det).
const detShown = () => { const v = store('r_tl_det'); return v === '1' || (v !== '0' && !small() && !$('#tl_bar').classList.contains('side')); };
function detSet(v) {
  if (v != null) store('r_tl_det', v);
  $('#tl_bar').dataset.det = store('r_tl_det') || '';
  const b = $('#tl_det'), on = detShown(); b.classList.toggle('primary', on); b.setAttribute('aria-pressed', String(on));
}
// A block of the page that folds too, on every screen: folded until it is unfolded. Call it once, after init()
export function foldAdd(k, box) {
  FOLD[k] = box; foldSet(k, store('r_fold_' + k) !== '0', true);
  foldWire(k); dockLayout();
}
export function foldSet(k, on, init) {
  const box = $(FOLD[k]), b = foldBtn(k);
  box.classList.toggle('folded', on);
  if (k === 'tl') { b.classList.toggle('primary', on); b.setAttribute('aria-pressed', String(on)); b.toggleAttribute('data-changed', on); }   // (the timeline draws itself again when its size changes)
  else b.setAttribute('aria-expanded', String(!on));
  foldSum(k);
  if (init) return;
  store('r_fold_' + k, on ? '1' : '0');
  if (k === 'pv' && on) rPause();   // (a playback nobody sees, its buttons folded with it)
  dockLayout(); rFitCanvas();
  if (k === 'pv' && !on) rDrawImage();   // (an image drawn while folded had no size: its names and lines are drawn again)
}
function dockSet(id, where, init) {
  where = ['left', 'right'].includes(where) ? where : 'below';
  const kept = where;
  const P = DOCK[id], bar = $(P.bar), stays = small() || bar.classList.contains('notl');   // (a phone; the block of the timeline for a camera, which has none)
  if (stays) where = 'below';
  const to = where === 'below' ? $(P.home) : $(SIDES[where].dock), moved = bar.parentElement !== to;
  if (moved) to.appendChild(bar);   // not moved when it only changes of rank in its column: the list keeps its scroll
  bar.classList.toggle('side', where !== 'below'); bar.dataset.dock = where;
  bar.querySelectorAll('.gt-docks [data-dock]').forEach(b => b.classList.toggle('primary', b.dataset.dock === where));
  if (id === 'tb') detSet();
  if (!stays) store(P.key, kept);
  dockLayout(); rFitCanvas();
  if (id === 'ol' && !init && moved) rList();   // the columns shown depend on the place of the list
}
// a panel that has the height of what it shows, at a side: one folded, the timeline (the others share what is left)
const asHigh = k => folded(k) || k === 'tb';
const gtDock = where => dockSet('gt', where);
export function dockLayout() {
  belowLayout();
  const view = $('#r_view'); view.style.height = LAY.h && !small() ? LAY.h + 'px' : '';
  const W = {}, shown = [];
  Object.keys(SIDES).forEach(side => { const S = SIDES[side], d = $(S.dock), ids = dockIds(side), top = dockTop(ids);
    d.style.display = $(S.split).style.display = ids.length ? '' : 'none';
    // the order is a matter of style, the panels are never moved in the document for it (the list would lose its scroll)
    const bars = hsplits(side, ids.length - 1);
    if (ids.length <= 2) {   // two panels: one share (LAY.fl / LAY.fr), the bar of the page between them
      bars.forEach((h, j) => { h.style.display = j === 0 && ids.length === 2 ? '' : 'none'; h.style.order = ''; });
      ids.filter(k => k !== top).forEach((k, i) => { $(DOCK[k].bar).style.order = String(2 + i); });
      ids.forEach(k => { const b = $(DOCK[k].bar), f = k === top ? LAY[S.f] : 1 - LAY[S.f];
        Object.assign(b.style, {flex: asHigh(k) ? '0 0 auto' : ids.length !== 2 || ids.some(asHigh) ? '1 1 0' : `${f} 1 0`, width: '', height: ''}); if (k === top) b.style.order = '0'; });
    } else {   // three or more: panel, bar, panel, bar, panel...; each panel its weight (LAY.sw[side][panel], 1 by default)
      const seq = stack(side, ids), sw = LAY.sw[side] || {}, w = k => sw[k] > 0 ? sw[k] : 1, open = seq.reduce((a, k) => a + (asHigh(k) ? 0 : w(k)), 0);   // (shares of 1: those open fill the column)
      bars.forEach((h, j) => { h.style.display = j < seq.length - 1 ? '' : 'none'; h.style.order = String(2 * j + 1); });
      seq.forEach((k, j) => Object.assign($(DOCK[k].bar).style, {order: String(2 * j), flex: asHigh(k) ? '0 0 auto' : `${w(k) / (open || 1)} 1 0`, width: '', height: ''}));
    }
    const line = stack(side, ids);   // (a bar is between the panels around it that share the height)
    bars.forEach((h, j) => h.classList.toggle('idle', !openAt(line, j, -1) || !openAt(line, j + 1, 1)));
    if (ids.length) { W[side] = colWidth(side, ids); shown.push(side); } });
  Object.keys(DOCK).forEach(k => { const b = $(DOCK[k].bar); if (!b.classList.contains('side')) Object.assign(b.style, {order: '', flex: '', width: '', height: ''}); });
  // the columns never take the room of the preview: both narrowed, in proportion, down to their least width
  const room = view.clientWidth - PV_MIN - shown.length * 12, sum = shown.reduce((a, k) => a + W[k], 0);
  shown.forEach(side => { $(SIDES[side].dock).style.width = Math.round(view.clientWidth && sum > room ? Math.max(COL_MIN, W[side] * room / sum) : W[side]) + 'px'; });
}
// the panels of a side from the top, as shown
const stack = (side, ids) => { const top = dockTop(ids); return [top, ...ids.filter(k => k !== top)]; };
// the first panel that shares the height from that one, up (-1) or down (1)
const openAt = (L, j, d) => { while (L[j] && asHigh(L[j])) j += d; return L[j]; };
// the horizontal bars of a side: the one of the page, and as many more as three panels or more need (made here)
function hsplits(side, n) {
  const d = $(SIDES[side].dock), bars = [...d.querySelectorAll(':scope > .hsplit')];
  while (bars.length < n) {
    const h = document.createElement('div');
    h.className = 'hsplit'; h.dataset.j = String(bars.length);
    h.title = 'Drag: share of the height between these two panels (double-click: equal shares)';
    d.appendChild(h); bars.push(h); stackDrag(side, h);
  }
  return bars;
}
// a bar between two panels of a side: two panels, the share of the first (as always); three or more, the heights of the
// two panels around it, their sum kept (the others do not move)
function stackDrag(side, h) {
  const S = SIDES[side], d = $(S.dock);
  splitDrag(h, () => {
    const ids = dockIds(side);
    if (ids.length === 2) return {two: true, top: $(DOCK[dockTop(ids)].bar).offsetHeight, all: d.clientHeight - h.offsetHeight};
    const seq = stack(side, ids), j = +(h.dataset.j || 0), a = openAt(seq, j, -1), b = openAt(seq, j + 1, 1), sw = LAY.sw[side] || {};
    if (!a || !b) return null;
    const w = k => sw[k] > 0 ? sw[k] : 1;
    return {a, b, ha: $(DOCK[a].bar).offsetHeight, hb: $(DOCK[b].bar).offsetHeight, wa: w(a), wb: w(b)};
  }, (s, dx, dy) => {
    if (!s) return;
    if (s.two) { LAY[S.f] = Math.max(PAN_MIN, Math.min(1 - PAN_MIN, (s.top + dy) / (s.all || 1))); return; }
    const all = s.ha + s.hb, min = Math.min(US(PAN_PX), all / 2), ha = Math.max(min, Math.min(all - min, s.ha + dy));
    const sw = LAY.sw[side] = Object.assign({}, LAY.sw[side]);
    sw[s.a] = (s.wa + s.wb) * ha / (all || 1); sw[s.b] = s.wa + s.wb - sw[s.a];
  }, () => { if (dockIds(side).length === 2) LAY[S.f] = 0.5; else LAY.sw[side] = {}; });
}
function splitDrag(el, start, move, reset) {   // a bar to drag: start() -> state at the press, move(state, dx, dy), reset() on a double-click
  let d0 = null;
  el.addEventListener('pointerdown', e => { d0 = {x: e.clientX, y: e.clientY, s: start()}; el.setPointerCapture(e.pointerId); el.classList.add('on'); e.preventDefault(); });
  el.addEventListener('pointermove', e => { if (!d0) return; move(d0.s, e.clientX - d0.x, e.clientY - d0.y); dockLayout(); rFitCanvas(); });
  const end = () => { if (!d0) return; d0 = null; el.classList.remove('on'); laySave(); rFitCanvas(); rDrawTimeline(); };
  el.addEventListener('pointerup', end); el.addEventListener('pointercancel', end);
  el.addEventListener('dblclick', () => { reset(); laySave(); dockLayout(); rFitCanvas(); });
}
// While something is dragged by its grip: every place it can be dropped, faint, and the one it would go to now,
// brighter. zones: rectangles of #r_view (CSS left / top / width / height...), on: index of the bright one.
function dropShow(zones, on) {
  const h = $('#gt_dropHint'), key = JSON.stringify([zones, on]); if (h.dataset.key === key) return;
  h.dataset.key = key; h.style.cssText = 'display:block';
  h.innerHTML = zones.map((z, i) => `<div class="dropzone${i === on ? ' on' : ''}">${z.label ? `<span>${esc(z.label)}</span>` : ''}</div>`).join('');
  zones.forEach(({label, ...st}, i) => Object.assign(h.children[i].style, st));
}
function dropHide() { const h = $('#gt_dropHint'); h.style.cssText = ''; h.innerHTML = ''; delete h.dataset.key; }
// The playback bar: under the image, or compact at the right of the toolbar above it (more height for the image).
// Moved by its grip: dropped over the upper half of the image = above, lower half = under. Kept in localStorage r_tp.
function tpSet(pos, init) {
  const t = $('#r_transport'), top = pos === 'top' && !small(), box = $('#r_pvBox');
  if (top) box.querySelector('.pvhead').insertBefore(t, $('#r_srcbar')); else box.appendChild(t);
  t.classList.toggle('top', top);
  if (!init) { store('r_tp', pos === 'top' ? 'top' : 'bottom'); dockLayout(); rFitCanvas(); }
}
// the three menus of the object list (Show, Columns, Stats): one open at a time
const OLP = [['#ol_showBtn', '#ol_showPop'], ['#ol_colsBtn', '#ol_colsPop'], ['#ol_statsBtn', '#ol_statsPop']];
function olPop(i, open) { OLP.forEach(([b, p], j) => { const on = j === i && open; $(p).hidden = !on; $(b).classList.toggle('primary', on); if (on) placePop($(p), $(b)); }); }

// the grip and the three buttons of one panel
function wire(id) {
  const bar = $(DOCK[id].bar);
  bar.querySelectorAll('.gt-docks [data-dock]').forEach(b => b.onclick = () => dockSet(id, b.dataset.dock));
  // drag the grip of the title: left half of the view = left, right half = right, lower than the view (over the
  // timeline and under it) = back under the timeline;
  // at a side that already holds other panels, the upper / lower half says whether it goes above them or under
  let drag = null;
  // the other blocks under the preview, from the top
  const under = () => places().map(u => u.dataset.b).filter(k => k !== id && DOCK[k] && !placeOf(k).classList.contains('empty') && placeOf(k).contains($(DOCK[k].bar)));
  const others = z => z === 'below' ? [] : dockIds(z).filter(k => k !== id);
  const zone = e => { const r = $('#r_view').getBoundingClientRect();
    if (e.clientY > r.bottom) {   // under the preview: before the first block whose upper part is under the pointer
      const L = under(), at = L.findIndex(k => { const b = $(DOCK[k].bar).getBoundingClientRect(); return e.clientY < b.top + Math.min(b.height / 2, US(70)); });
      return {z: 'below', at: at < 0 ? L.length : at};
    }
    const z = e.clientX < r.left + r.width / 2 ? 'left' : 'right';
    return {z, two: others(z).length > 0, up: e.clientY < r.top + r.height / 2}; };
  const rect = t => { const v = $('#r_view'), ids = t.z === 'below' ? [] : dockIds(t.z);
    const w = t.z === 'below' ? 0 : ids.length ? $(SIDES[t.z].dock).offsetWidth : colWidth(t.z, [id]);
    if (t.z === 'below' && placeOf(id) && under().length) {   // a line between two blocks, where it would go
      const L = under(), vr = v.getBoundingClientRect(), b = k => $(DOCK[k].bar).getBoundingClientRect(), at = t.at ?? L.length;
      const y = at < L.length ? b(L[at]).top - US(6) : b(L[L.length - 1]).bottom + US(6);
      return {top: y - vr.top - US(3) + 'px', height: US(6) + 'px', left: '0', width: '100%'};
    }
    if (t.z === 'below') {   // where the panel lands, under the timeline and its legend; kept in the window when that is lower than its bottom edge
      const vr = v.getBoundingClientRect(), hr = (bar.dataset.dock === 'below' ? bar : $(DOCK[id].home)).getBoundingClientRect(), H = Math.max(US(72), Math.min(hr.height, US(160)));
      return {top: Math.max(vr.height + US(8), Math.min(hr.top, innerHeight - H - US(8)) - vr.top) + 'px', height: H + 'px', left: '0', width: '100%', label: id === 'tb' ? 'under the image' : 'under the timeline'};
    }
    return {top: t.two && !t.up ? '50%' : '0', bottom: t.two && t.up ? '50%' : '0', left: t.z === 'right' ? (v.clientWidth - w) + 'px' : '0', width: w + 'px'}; };
  // every place the panel can go to (faint), the one under the pointer brighter
  const hint = t => { const all = ['left', 'right'].flatMap(z => others(z).length ? [{z, two: true, up: true}, {z, two: true, up: false}] : [{z, two: false}]).concat({z: 'below', at: t.at});
    dropShow(all.map(rect), all.findIndex(a => a.z === t.z && (!a.two || a.up === t.up))); };
  bar.querySelector('.gt-grip').addEventListener('mousedown', e => { e.preventDefault(); drag = zone(e); hint(drag); document.body.style.cursor = 'grabbing'; });
  // (near the top or the bottom of the window, the page scrolls: the blocks are often higher than it)
  let last = null, roll = 0;
  const rolling = () => { const d = !drag || !last ? 0 : last.clientY > innerHeight - US(50) ? 1 : last.clientY < US(90) ? -1 : 0; if (d) { scrollBy(0, d * US(14)); drag = zone(last); hint(drag); } };
  window.addEventListener('mousemove', e => { if (!drag) return; last = e; drag = zone(e); hint(drag); if (!roll) roll = setInterval(rolling, 30); });
  window.addEventListener('mouseup', () => { clearInterval(roll); roll = 0; last = null; if (!drag) return; const t = drag; drag = null;
    dropHide(); document.body.style.cursor = '';
    if (t.z === 'below' && placeOf(id)) {
      const L = under(), K = places().map(u => u.dataset.b).filter(k => k !== id);
      if (L.length) K.splice(t.at < L.length ? K.indexOf(L[t.at]) : K.indexOf(L[L.length - 1]) + 1, 0, id); else K.push(id);
      orderSet(K); store('r_below', K.join());
    }
    if (t.two) { LAY.top = t.up ? id : others(t.z).includes(LAY.top) ? LAY.top : others(t.z)[0]; laySave(); }
    dockSet(id, t.z); });
  // a panel shown / hidden (no ground truth yet, camera preview): the side docks and the shares of height follow
  const state = () => `${bar.style.display}|${bar.hidden}|${bar.classList.contains('notl')}`;
  let shown = state();
  new MutationObserver(() => {
    if (state() === shown) return;
    shown = state(); if (id === 'tb') dockSet(id, store(DOCK[id].key)); else dockLayout();   // (no timeline for a camera: its block goes back under the image meanwhile)
  }).observe(bar, {attributes: true, attributeFilter: ['style', 'hidden', 'class']});
}

// A panel of the page (MeteorLink Catalog): spec {bar, home, key, w}: its element (with a .gt-grip and .gt-docks),
// the element it goes back to under the timeline, the key of its place in this browser, its width at a side (px).
// Call it once, after init().
export function dockAdd(id, spec) {
  if (DOCK[id]) return;
  DOCK[id] = spec;
  if (spec.stack && !placeOf(id)) {   // (a page with a block of its own under the preview)
    const u = Object.assign(document.createElement('div'), {className: 'below', innerHTML: '<div class="hsplit bsplit idle"></div>'});
    u.dataset.b = id; u.prepend($(spec.home)); $('#r_below').append(u);
  }
  if (placeOf(id)) { orderSet(orderKept()); if (TALL[id]) belowDrag(id); }
  wire(id);
  dockSet(id, store(spec.key), true);
}

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
export function init() {
  LAY = (() => { let v = null; try { v = JSON.parse(store('r_layout') || 'null'); } catch (e) {}
    v = Object.assign({h: null, wl: null, wr: null, fl: 0.5, fr: 0.5, top: 'gt'}, v && typeof v === 'object' ? v : {});
    const sw = v.sw && typeof v.sw === 'object' ? v.sw : {};   // the weights of three panels or more, per side
    v.sw = Object.fromEntries(['left', 'right'].map(z => [z, Object.fromEntries(Object.entries(sw[z] && typeof sw[z] === 'object' ? sw[z] : {})
      .filter(([k, x]) => typeof x === 'number' && x > 0 && x < 1e3))]));
    v.b = Object.fromEntries(Object.entries(v.b && typeof v.b === 'object' ? v.b : {}).filter(([k, x]) => TALL[k] && typeof x === 'number' && x >= 20 && x <= 4000));   // the heights under the preview
    return v; })();
  ['gt_size', 'ol_size', 'r_box'].forEach(k => { try { localStorage.removeItem(k); } catch (e) {} });   // sizes of the former corner handles
  Object.keys(SIDES).forEach(side => { const S = SIDES[side], d = $(S.dock), other = SIDES[side === 'left' ? 'right' : 'left'], sx = side === 'left' ? 1 : -1;
    splitDrag($(S.split), () => ({w: d.offsetWidth, max: $('#r_view').clientWidth - PV_MIN - 24 - ($(other.dock).style.display === 'none' ? 0 : $(other.dock).offsetWidth)}),
      (s, dx) => { LAY[S.w] = Math.round(Math.max(COL_MIN, Math.min(s.max, s.w + sx * dx))); }, () => { LAY[S.w] = null; });
    stackDrag(side, d.querySelector('.hsplit'));
  });
  splitDrag($('#r_splitH'), () => $('#r_view').offsetHeight, (s, dx, dy) => { LAY.h = Math.round(Math.max(280, s + dy)); }, () => { LAY.h = null; });
  (() => {
    let drag = null;
    const zone = e => { const r = $('#r_imgBox').getBoundingClientRect(); return e.clientY < r.top + r.height / 2 ? 'top' : 'bottom'; };
    // the two places of the bar, as rectangles of #r_view: where it is now (its own frame), and the other one
    const zones = () => { const v = $('#r_view').getBoundingClientRect(), b = $('#r_pvBox').getBoundingClientRect(), c = $('#r_transport').getBoundingClientRect(),
        hd = $('#r_pvBox .pvhead').getBoundingClientRect(), top = $('#r_transport').classList.contains('top'), H = US(40), W = Math.min(b.width * .6, US($('#r_live').style.display === 'none' ? 290 : 430));   // compact width, with / without Live
      const px = (l, t, w, h) => ({left: l - v.left + 'px', top: t - v.top + 'px', width: w + 'px', height: h + 'px'});
      return {top: top ? px(c.left, c.top, c.width, c.height) : px(b.right - W, hd.top + (hd.height - H) / 2, W, H),
        bottom: top ? px(b.left, b.bottom - H, b.width, H) : px(c.left, c.top, c.width, c.height)}; };
    const hint = z => { const Z = zones(); dropShow([Z.top, Z.bottom], z === 'top' ? 0 : 1); };
    $('#r_tpGrip').addEventListener('mousedown', e => { e.preventDefault(); drag = zone(e); hint(drag); document.body.style.cursor = 'grabbing'; });
    window.addEventListener('mousemove', e => { if (drag) { drag = zone(e); hint(drag); } });
    window.addEventListener('mouseup', () => { if (!drag) return; const z = drag; drag = null;
      dropHide(); document.body.style.cursor = ''; tpSet(z); });
  })();
  window.addEventListener('resize', dockLayout);
  new ResizeObserver(dockLayout).observe($('#r_view'));   // its width changes without a resize of the window too (tab shown, scroll bar)
  orderSet(orderKept()); Object.keys(DOCK).forEach(belowDrag);
  Object.keys(DOCK).forEach(wire);
  Object.keys(DOCK).forEach(id => dockSet(id, store(DOCK[id].key), true));
  if (store('r_tp') === 'top') tpSet('top', true);
  wasSmall = small(); addEventListener('resize', smallFit);
  Object.keys(FOLD).forEach(k => { foldSet(k, store('r_fold_' + k) === '1', true); foldWire(k); });
  dockLayout();
  // A phone on its side (phone.css alone shows these two): the width of the image, dragged with the grip between the two
  // columns (30 to 75 % of the tab; two taps: the usual width), and one column instead of two. Kept in this browser.
  (() => {
    const tab = $('#tab-replay'), grip = $('#r_lsGrip'), cols = $('#r_lsCols');
    const width = v => { if (v == null) tab.style.removeProperty('--ls-w'); else tab.style.setProperty('--ls-w', v + '%'); };
    const one = (on, init) => { tab.classList.toggle('ls-one', on); cols.querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String((b.dataset.cols === '1') === on)));
      if (!init) { store('r_ls_one', on ? '1' : '0'); dockLayout(); rFitCanvas(); } };
    const w0 = parseFloat(store('r_ls_w')); if (w0 >= 30 && w0 <= 75) width(w0);
    one(store('r_ls_one') === '1', true);
    cols.onclick = e => { e.stopPropagation(); const b = e.target.closest('button'); if (b) one(b.dataset.cols === '1'); };
    let drag = null, tap = 0;
    grip.addEventListener('pointerdown', e => { e.preventDefault(); try { grip.setPointerCapture(e.pointerId); } catch (x) {} grip.classList.add('on'); drag = {x: e.clientX, v: null}; });
    grip.addEventListener('pointermove', e => { if (!drag || (drag.v == null && Math.abs(e.clientX - drag.x) < 4)) return;
      const r = tab.getBoundingClientRect(), cs = getComputedStyle(tab), l = parseFloat(cs.borderLeftWidth) + parseFloat(cs.paddingLeft);   // (the columns share what is inside the padding)
      const w = r.width - l - parseFloat(cs.borderRightWidth) - parseFloat(cs.paddingRight);
      drag.v = Math.round(Math.max(30, Math.min(75, (e.clientX - r.left - l) / w * 100)) * 10) / 10; width(drag.v); });
    const up = e => { if (!drag) return; const d = drag; drag = null; grip.classList.remove('on');
      if (d.v != null) { store('r_ls_w', String(d.v)); tap = 0; }
      else if (e.type === 'pointerup' && e.timeStamp - tap < 450) { width(null); store('r_ls_w', ''); tap = 0; }
      else tap = e.type === 'pointerup' ? e.timeStamp : 0;
      rFitCanvas(); };
    grip.addEventListener('pointerup', up); grip.addEventListener('pointercancel', up);
  })();
  detSet(); $('#tl_det').onclick = e => { e.stopPropagation(); detSet(detShown() ? '0' : '1'); };
  OLP.forEach(([b, p], i) => $(b).onclick = e => { e.stopPropagation(); olPop(i, $(p).hidden); });
  // (the path of the click, not where its target is now: "all", "default" and "meteors only" write their panel again)
  document.addEventListener('click', e => { if (OLP.some(([b, p]) => !$(p).hidden) && !e.composedPath().some(x => x.matches && x.matches('#ol_bar .pop, #ol_bar .setw > .btn'))) olPop(-1, false); });
  document.addEventListener('keydown', e => { if (e.key === 'Escape' && OLP.some(([b, p]) => !$(p).hidden)) { e.stopPropagation(); olPop(-1, false); } }, true);   // the list only: the selection stays
  ['resize', 'scroll'].forEach(ev => window.addEventListener(ev, () => OLP.forEach(([b, p]) => placePop($(p), $(b))), {passive: true}));
}
