import {$, ageOf, api, esc, OV, setDis, sleep, ST} from '../base/core.js';
import {up} from '../base/hooks.js';
import {every} from '../base/refresh.js';
import {store} from '../base/theme.js';
import {mapWin, rDrawImage, rDrawTimeline, rOthers, tlGeo} from './draw.js';
import {
  GT, gtAdd, gtArm, gtBar, gtDelete, gtEntries, gtHas, gtLabelTrack, gtLoad, gtOf, gtReviewNext, gtSame, gtSave,
  gtPick, gtSelect, gtSelectTrack, gtSetFrame, gtStep, gtToggleLink, rActions, rLoadSources, rRows, rSelect, rSrcValue,
} from './groundtruth.js';
import {rLoadInfo} from './load.js';
import {markAt, markDrag, markSet} from './marks.js';
import {keysHelp, LIVE_PIPE, ovHide, rFetch, rLive, rNote, rPause, rPeriod, rRate, rSeek, rSeekCut} from './overlays.js';
import {
  R, rDetected, rExpected, rFixedRO, rGone, rHoles,
  rLeadOf, rMeteors, rReadOnly, rRowsM, rSpan, rStillOn, rTotal, tlList,
} from './source.js';

// frame by frame follows Speed too: x1 = 1 frame per step, x2 = 2, x10 = 10 (x0.25 / x0.5: 1); Shift = 25 steps
const rStep = sh => Math.max(1, Math.round(parseFloat($('#r_speed').value) || 1)) * (sh ? 25 : 1);
// a step never changes the zoom of the timeline (up / down arrows or the wheel do); it only slides the visible window,
// same width, when the playhead would leave it
function rStepTo(g) {
  const total = Math.max(1, rTotal()), span = R.v1 - R.v0;
  const fwd = g >= R.g;   // (the side asked, before the ends of the night hold it)
  g = Math.max(0, Math.min(total - 1, g));
  // a step never stops in the frames that were not kept: it goes on to the first one kept on that side, when there is one
  let skip = null;
  for (let z = rGone(g), n = 0; z && n < 1000; z = rGone(g), n++) {
    const to = fwd ? z[1] + 1 : z[0] - 1; if (to < 0 || to > total - 1) { skip = null; break; }
    skip = skip ? [Math.min(skip[0], z[0]), Math.max(skip[1], z[1])] : z; g = to;
  }
  if (skip) rNote(`frames ${skip[0] + 1} to ${skip[1] + 1} were not kept: the step goes over them`);
  if (g < R.v0 || g > R.v1) { R.v0 = Math.max(0, Math.min(total - span, g - span / 2)); R.v1 = R.v0 + span; }
  rSeek(g);
}
// zoom of the timeline by a factor f (< 1: in, > 1: out) keeping the frame g at the same place on the screen
function rZoom(g, f) {
  if (!R.info) return;
  const total = Math.max(1, rTotal()), s = Math.min(total, Math.max(50, (R.v1 - R.v0) * f));
  const v0 = Math.max(0, Math.min(total - s, g - (g - R.v0) * s / (R.v1 - R.v0)));
  R.v0 = v0; R.v1 = v0 + s; rDrawTimeline();
}
// keyboard zoom: around the playhead, brought to the middle first when it is outside the visible window
function rZoomKey(f) {
  if (R.g < R.v0 || R.g > R.v1) { const span = R.v1 - R.v0; R.v0 = R.g - span / 2; R.v1 = R.v0 + span; }
  rZoom(R.g, f);
}
// ⏮ ⏭: the meteors only (FMDT meteors + labelled meteors FMDT missed), no wrap-around: a button is greyed when there
// is no meteor before / after the current frame, and comes back by itself when a new one appears (running night)
function rMeteorStops() {
  // false positives hidden on the timeline (Draw): they are not stops either, ⏮ ⏭ / p n go from real object to real object
  const skip = $('#r_hidefp').checked ? t => (gtOf(t) || {}).class === 'false positive' : () => false;
  const T = [...rDetected(), ...rExpected()].filter(t => t.type === 'meteor' && !skip(t));
  return [...T, ...gtEntries().filter(e => e.class === 'meteor' && !gtHas(e, T))].sort((a, b) => a.gbeg - b.gbeg);
}
function rMeteorNext(dir) {
  const ms = rMeteorStops(), cur = R.g + 5;   // (one that starts right after the frame shown is the current one)
  // the selected object, while the timeline is still on it: its neighbour, whatever the frame shown (a click in the
  // list lands before its LABEL, which can start before or after the FMDT track the stops are made of)
  // (one label can hold several FMDT tracks, all selected with it: the neighbour of the whole group)
  const on = m => m === GT.trk || m === GT.sel || (GT.sel && (gtSame(m, GT.sel) || gtSame(gtOf(m), GT.sel)));
  const G = ms.map((m, i) => on(m) ? i : -1).filter(i => i >= 0);
  if (G.length) {
    const all = G.flatMap(i => [ms[i], gtOf(ms[i]) || ms[i]]);
    if (rStillOn(Math.min(...all.map(m => m.gbeg)), Math.max(...all.map(m => m.gend)))) return ms[dir > 0 ? G[G.length - 1] + 1 : G[0] - 1];
  }
  return dir > 0 ? ms.find(m => m.gbeg > cur) : [...ms].reverse().find(m => m.gbeg < cur - 1);
}
export function rMeteorNav() {
  const none = !R.src ? 'pick a source first' : !R.info || !rTotal() ? 'no frame recorded yet' : '';
  setDis('#r_nextm', none || (rMeteorNext(1) ? '' : 'no meteor after this frame (yet)'));
  setDis('#r_prevm', none || (rMeteorNext(-1) ? '' : 'no meteor before this frame'));
}
// Where a jump to an object lands: rLeadOf (source.js). The label of the ground truth says when it really
// starts (often earlier than the FMDT track): it wins over the detection when there is one.
const rLead = t => rLeadOf(t.class === undefined ? gtOf(t) || t : t);
function rJumpMeteor(dir) {   // goes to the next / previous meteor and selects it (its label if it has one)
  const t = rMeteorNext(dir); if (!t) return;
  gtPick(t);
  rSeek(rLead(t));
}
// wheel zoom of the timeline: can be switched off (a trackpad or a touchy wheel zooms it while scrolling the page)
const rWheelOn = () => store('r_wheel') !== '0';
function rWheelShow() { const b = $('#r_wheel'), on = rWheelOn(); b.toggleAttribute('data-changed', !on); b.textContent = 'Wheel zoom: ' + (on ? 'on' : 'off'); b.classList.toggle('primary', on); }   // a switch, not an alarm: lit when on, quiet when off
function rZoomAll() { R.v0 = 0; R.v1 = Math.max(1, rTotal()); rDrawTimeline(); }   // the whole timeline (double-click, d)
// ↑ / ↓ with an object selected in the list: the row above / below in the list, as it is sorted and filtered (same as a click on it).
// Whose the ↑ ↓ keys are, KEY_AT: the place of the last click (or of the focus, with the keyboard). 'list', a row of the
// list of the objects: they walk the list. 'tl', the Timeline block: they zoom it. Elsewhere they are left to the page,
// which scrolls; Shift + ↑ ↓ zooms from everywhere.
let KEY_AT = '';
function keyAt(at) { KEY_AT = at; for (const [id, k] of [['#tl_bar', 'tl'], ['#ol_bar', 'list']]) { const t = $(id); if (t) t.classList.toggle('haskeys', at === k); } }   // (shown by a border: replay.css)
function rListMove(dir) {
  if (KEY_AT !== 'list') return false;
  // several rows are selected together when one label holds several FMDT tracks: the row after the last / before the first
  const S = [...document.querySelectorAll('#r_list tr.selrow')].map(r => +r.dataset.i).sort((a, b) => a - b); if (!S.length) return false;
  // from the row last clicked / reached (the rows of a group are apart when the list is sorted by another column),
  // to the first row beyond it that is not of the same group
  let i = (S.includes(R.listAt) ? R.listAt : dir > 0 ? S[0] : S[S.length - 1]) + dir;
  while (S.includes(i)) i += dir;
  const next = document.querySelector(`#r_list tr[data-i="${i}"]`);
  if (next) { next.click(); if (!$('#ol_bar').classList.contains('side')) next.scrollIntoView({block: 'nearest'}); }
  return true;   // first / last row: nothing moves, and no zoom by surprise
}
function rUnselect() { if (GT.arm) { GT.arm = null; gtBar(); } else { GT.trk = null; gtSelect(null); } }   // cancel the aim, else unselect
// A key pressed lights the button that does the same thing, the way the pointer over it does: the key was taken, and
// one learns which key goes with which button. Only a button that is shown and enabled when the key is pressed (a key
// that can do nothing lights nothing); keys without a button (b, d, the zoom) light nothing.
const KEY_BTN = {' ': '#r_play', ArrowLeft: '#r_back', ArrowRight: '#r_fwd', n: '#r_nextm', p: '#r_prevm', l: '#r_live', h: '#r_ovhide',
  a: '#gt_add', u: '#gt_next', k: '#gt_link', '[': '#gt_f0', ']': '#gt_f1', s: '#gt_p0', e: '#gt_p1', Delete: '#gt_del', Backspace: '#gt_del',
  Escape: '#gt_close', q: '#gt_close', '?': '#r_keysBtn', i: '#tl_ma', o: '#tl_mb'};
function keyFlash(sel, probe) {   // probe: only says whether the button can be lit now; else lights it (after the action: it may have been redrawn)
  const b = sel && $(sel); if (!b || b.disabled || !b.offsetParent) return false;
  if (probe) return true;
  b.classList.add('kflash'); clearTimeout(b._kf); b._kf = setTimeout(() => b.classList.remove('kflash'), 260);
  return true;
}
export function rOnEnter() { rLoadSources(rSrcValue()); }

// What runs once when the page starts: main.js calls the init() of every file, in a fixed order.
// ---- the Source list ----------------------------------------------------------------------------------------------
// The list of the browser shows each source as one long line: hard to read, and unreadable under a thumb. A button
// stands for it, on every screen, and opens a sheet with a card per source: its name, where and when, then what it
// holds (under the button on a computer, over the screen on a phone: static/ui/phone.css). The list itself, never
// shown, stays what the page reads and sets: the cards are drawn from its lines (their parts are separated by
// " · "), whoever filled it.
function srcParts(text) {
  let t = (text || '').trim();
  const live = t.startsWith('●');
  t = t.replace(/^[●◉]\s*/, '');
  const p = t.split(' · ');
  if (p.length === 1) { const m = /^(.*?)\s*\((.*)\)$/.exec(t); return {live, t: m ? m[1] : t, s: m ? [m[2]] : [], c: []}; }
  const s = p.slice(1).filter(x => x.startsWith('on ') || x.includes('→'));
  return {live, t: p[0], s, c: p.slice(1).filter(x => !s.includes(x))};
}
// The list is written again while the sheet is open (a running night: its line changes at each refresh). The sheet is
// drawn again only when it would differ, the card that had the focus has it again, and never under a finger or a
// button of the mouse held on a card: the click would be lost with the card.
const SRC = {html: null, held: false, late: false, timer: 0};
function srcList() {
  if (SRC.held) { SRC.late = true; return; }
  const sel = $('#r_src'), pop = $('#r_srcPop');
  let h = '';
  for (const g of sel.children) {
    const group = g.tagName === 'OPTGROUP';
    if (group) h += `<div class="grp">${esc(g.label)}</div>`;
    for (const o of group ? g.children : [g]) {
      const p = srcParts(o.textContent), on = o.value === sel.value && o.value !== '';
      h += `<button type="button" class="src${on ? ' sel' : ''}${p.live ? ' live' : ''}" role="option" aria-selected="${on}" data-v="${esc(o.value)}"${o.disabled || o.value === '' ? ' disabled' : ''}>` +
        `<span class="t">${esc(p.t)}</span>` + (p.s.length ? `<span class="s">${esc(p.s.join(' · '))}</span>` : '') +
        (p.c.length ? `<span class="chips">${p.c.map(c => `<span>${esc(c)}</span>`).join('')}</span>` : '') + '</button>';
    }
  }
  if (h === SRC.html && pop.childElementCount) return;
  const at = pop.contains(document.activeElement) ? document.activeElement.dataset.v : null;
  pop.innerHTML = h; SRC.html = h;
  if (at != null) ([...pop.querySelectorAll('button.src:not(:disabled)')].find(b => b.dataset.v === at) || $('#r_srcBtn')).focus();
}
export function rSrcDraw() {   // the button says the source chosen; the sheet follows when it is open
  const sel = $('#r_src'), b = $('#r_srcBtn'), o = sel.selectedOptions[0], p = srcParts(o ? o.textContent : '');
  b.querySelector('.srct').textContent = p.t || '—';
  const a = sel.value.startsWith('night:') ? ageOf(sel.value.slice(6)) : null;   // (Campaign: what its start asked of its events)
  b.querySelector('.srcs').textContent = p.s.concat(p.c, a ? [`${a.rule} (${a.state})`] : []).join(' · ');
  b.classList.toggle('live', p.live);
  if (!$('#r_srcPop').hidden) srcList();
}

export let rAim = () => null;   // what is under the mouse in the timeline (init)
export function init() {
  const srcShut = () => { $('#r_srcPop').hidden = true; $('#r_srcBtn').setAttribute('aria-expanded', 'false'); SRC.held = SRC.late = false; };
  $('#r_srcBtn').onclick = e => {   // (the click goes on to the page: the other bubbles of the tab shut on it)
    if (!$('#r_srcPop').hidden) { srcShut(); if (e.detail !== 0) $('#r_srcBtn').blur(); return; }   // (shut with the mouse: the keys go back to the viewer)
    srcList(); $('#r_srcPop').hidden = false; $('#r_srcBtn').setAttribute('aria-expanded', 'true');
    $('#r_srcBtn').focus();   // (a browser that does not give the focus to a button clicked: the keys of the sheet need it)
    const on = $('#r_srcPop').querySelector('.sel'); if (on) on.scrollIntoView({block: 'nearest'});
  };
  $('#r_srcPop').addEventListener('pointerdown', e => { if (e.button === 0) { clearTimeout(SRC.timer); SRC.held = true; } });   // (the menu of the right button may keep its pointerup)
  const srcFree = () => { if (!SRC.held) return; SRC.held = false; if (SRC.late) { SRC.late = false; if (!$('#r_srcPop').hidden) srcList(); } };
  document.addEventListener('pointerup', () => { clearTimeout(SRC.timer); SRC.timer = setTimeout(srcFree, 250); }, true);   // (after the click that follows it)
  document.addEventListener('pointercancel', srcFree, true);
  $('#r_srcWrap').addEventListener('focusout', e => { if (!$('#r_srcPop').hidden && e.relatedTarget && !e.relatedTarget.closest('#r_srcWrap')) srcShut(); });   // (Tab out of the sheet)
  // The keys of the sheet. Shut: Enter, Space or the arrow down on the button open it. Open: the arrows, Home and End
  // go from a card to another, Enter and Space choose the one that has the focus, and no key goes to the viewer.
  $('#r_srcWrap').addEventListener('keydown', e => {
    if (e.key === 'Escape' || e.ctrlKey || e.metaKey || e.altKey) return;
    if (!$('#r_srcPop').hidden || e.key === ' ' || e.key === 'Enter') e.stopPropagation();   // (Space plays in the viewer: here it is the key of a button)
    if (!['ArrowDown', 'ArrowUp', 'Home', 'End'].includes(e.key)) return;
    if ($('#r_srcPop').hidden) { if (e.key !== 'ArrowDown') return; $('#r_srcBtn').click(); }
    const all = [...$('#r_srcPop').querySelectorAll('button.src:not(:disabled)')]; if (!all.length) return;
    const at = all.indexOf(document.activeElement), sel = all.findIndex(b => b.classList.contains('sel'));
    const to = e.key === 'Home' ? 0 : e.key === 'End' ? all.length - 1 : at < 0 ? Math.max(0, sel) : Math.max(0, Math.min(all.length - 1, at + (e.key === 'ArrowDown' ? 1 : -1)));
    e.preventDefault(); e.stopPropagation(); all[to].focus();
  });
  $('#r_srcPop').onclick = e => {
    const b = e.target.closest('button.src'); if (!b) return;
    const sel = $('#r_src'); srcShut();
    // chosen with the keyboard: the focus goes back to the button; with the mouse, the keys go back to the viewer
    if (e.detail === 0) $('#r_srcBtn').focus(); else if (document.activeElement && document.activeElement.closest('#r_srcWrap')) document.activeElement.blur();
    if (sel.value !== b.dataset.v) { sel.value = b.dataset.v; sel.dispatchEvent(new Event('change', {bubbles: true})); }
  };
  // (at the capture: the buttons of the other bubbles stop their click before it reaches the page)
  document.addEventListener('click', e => { if (!$('#r_srcPop').hidden && !e.target.closest('#r_srcWrap')) srcShut(); }, true);
  document.addEventListener('keydown', e => {
    if (e.key !== 'Escape' || $('#r_srcPop').hidden) return;
    const inside = $('#r_srcPop').contains(document.activeElement);
    e.stopPropagation(); srcShut(); if (inside) $('#r_srcBtn').focus();
  }, true);
  new MutationObserver(rSrcDraw).observe($('#r_src'), {childList: true, subtree: true, characterData: true});
  $('#r_src').addEventListener('change', rSrcDraw);
  $('#r_back').onclick = e => rStepTo(R.g - rStep(e.shiftKey));
  $('#r_fwd').onclick = e => rStepTo(R.g + rStep(e.shiftKey));
  $('#r_nextm').onclick = () => rJumpMeteor(1);
  $('#r_prevm').onclick = () => rJumpMeteor(-1);
  $('#r_src').onchange = () => rSelect($('#r_src').value);
  $('#r_refresh').onclick = () => rLoadSources(rSrcValue());
  // A list of the tab (source, speed, resolution…) gives the keyboard back once a choice is made in it with the mouse:
  // it kept the focus, and space, n or the arrows went to the list instead of the viewer. A choice made with the keys
  // of the list itself (Tab to it, then the arrows) leaves the focus there, to go on choosing.
  let keyed = false;
  $('#tab-replay').addEventListener('pointerdown', () => { keyed = false; }, true);
  $('#tab-replay').addEventListener('keydown', e => { if (e.target.tagName === 'SELECT') keyed = true; }, true);
  $('#tab-replay').addEventListener('change', e => { if (e.target.tagName === 'SELECT' && !keyed) e.target.blur(); });
  (() => {   // Draw: how many frames before an object a jump lands. Let go with an object selected, still before it or on it: there at once
    const el = $('#r_before'), v = store('r_before'), say = () => { $('#r_beforeV').textContent = el.value; };
    if (v != null && v !== '') el.value = v;
    say();
    el.addEventListener('pointerup', () => el.blur());   // (the keys go back to the viewer: n, p; a slider reached with Tab keeps them)
    el.addEventListener('input', () => { say(); store('r_before', el.value); });
    el.addEventListener('change', () => {
      const t = GT.sel || GT.trk; rMeteorNav();
      if (t && !R.playing && R.info && R.g <= t.gend && R.g >= t.gbeg - +el.max - 1) rSeek(rLead(t));
    });
  })();
  ['#r_scale', '#r_gain', '#r_stretch', '#r_auto', '#r_pack'].forEach(k => $(k).onchange = () => R.src && R.src.kind === 'preview' ? up.fetchPreview() : rFetch(R.g));
  (() => { const el = $('#r_hidefp'); el.checked = store('ov_r_hidefp') === '1';
    el.onchange = () => { store('ov_r_hidefp', el.checked ? '1' : '0'); rDrawTimeline(); rMeteorNav(); }; })();
  $('#r_stars').onchange = () => {   // at once on the image shown (the tracks may already be loaded), then again once loaded
    rActions(); rDrawImage(); rDrawTimeline(); rLoadInfo(false);
  };
  (() => {   // timeline: click/drag = move, wheel = zoom, double-click = everything
    const c = $('#r_tl'); let drag = false, downX = null;   // downX: where the button was pressed, until the mouse really moves (a click that trembles stays where it went)
    const at = e => { const r = c.getBoundingClientRect(); return R.v0 + (e.clientX - r.left) / r.width * (R.v1 - R.v0); };
    let flag = null, held = 0;   // the mark being dragged, and how far from its line it was caught (px)
    let edge = null;   // 'beg' / 'end' of the selected ground truth label being dragged
    // What a press at this place takes: {kind, o}, null for the bare timeline. The same answer lights it under the
    // pointer (draw.js, R.hover) and is obeyed by the click, so that what is lit is what one gets. kind:
    //   mark   a mark of the passage to download (which: 'a' or 'b'), by its flag: dragged
    //   cut    a moment with no frame (o: the hole), 4 px on each side: the first frame after it. An object right under
    //          the pointer comes first, but on the arrow at the top of the cut
    //   edge   an end of the selected label (which: 'beg' or 'end'), to resize it
    //   gt, dm, sn    a label, a meteor of FMDT, a star or noise, in their lanes
    //   near   outside of the lanes, the shortest object under the pointer (a long satellite label over a short meteor:
    //          the meteor, the one really aimed at)
    const aim = ev => {
      if (!R.info) return null;
      const e = {clientX: Math.floor(ev.clientX), clientY: Math.floor(ev.clientY)};   // (a press is told in whole pixels, a move is not)
      const box = c.getBoundingClientRect();
      const flag = markAt(e.clientX - box.left, e.clientY - box.top, box.height, g => (g - R.v0) / (R.v1 - R.v0) * box.width);
      if (flag) return {kind: 'mark', o: null, which: flag};
      const g = at(e), y = e.clientY - box.top, {L, sn, snY, snH} = tlGeo(c), fpp = (R.v1 - R.v0) / Math.max(1, c.clientWidth);
      const lane = y < 4 + L ? 'dm' : y < 4 + 2 * L ? 'gt' : sn && y >= snY - 2 && y < snY + snH ? 'sn' : '';
      const ly = lane === 'sn' ? Math.max(0, Math.min(0.999, (y - snY) / snH)) : (y - 4 - (lane === 'dm' ? 0 : L)) / L;   // 0..1 inside the lane
      const lst = lane === 'gt' ? tlList('gt') : lane === 'sn' ? rOthers() : lane ? tlList('dm') : [];
      const row = lane === 'gt' ? rRows(lst) : lane ? rRowsM(lst) : null, inRow = t => { const [r, n] = row(t); return Math.floor(ly * n) === r; };
      const near = lst.filter(t => g >= t.gbeg - 4 * fpp && g <= t.gend + 1 + 4 * fpp);
      const o = near.find(inRow) || near[0];   // markers stacked in the lane: the one of the row under the mouse first
      const s = lane === 'gt' && !rReadOnly() ? GT.sel : null;   // (read only: the ends of a label are not dragged)
      const held = s && g >= s.gbeg - 6 * fpp && g <= s.gend + 1 + 6 * fpp;
      const cut = held || (o && GT.arm === 'link') || (y >= 6 && near.some(t => g >= t.gbeg - fpp && g <= t.gend + 1 + fpp)) ? null
        : rHoles().filter(h => Math.abs(h[0] - g) <= 4 * fpp && (h[1] >= 0.05 || h[2])).sort((a, b) => Math.abs(a[0] - g) - Math.abs(b[0] - g))[0];
      if (cut) return {kind: 'cut', o: cut};
      if (held && (row(s)[1] === 1 || inRow(s))) return {kind: 'edge', o: s, which: g < (s.gbeg + s.gend + 1) / 2 ? 'beg' : 'end'};
      if (o) return {kind: lane, o};
      const hid = $('#r_hidefp').checked;   // (the false positives are not drawn: not aimed at)
      const m = rMeteors().filter(t => !(hid && (t.class || (gtOf(t) || {}).class) === 'false positive') && g >= t.gbeg - 4 * fpp && g <= t.gend + 4 * fpp).sort((a, b) => (a.gend - a.gbeg) - (b.gend - b.gbeg))[0];
      return m ? {kind: 'near', o: m} : null;
    };
    // over: where the mouse is, null when it is elsewhere or a button is held. Each drawing asks again what is there
    // (rAim): the view or the lists may have changed under a mouse that did not move.
    let over = null;
    rAim = () => { const h = over && !R.playing ? aim(over) : null; c.style.cursor = h && (h.kind === 'edge' || h.kind === 'mark') ? 'ew-resize' : 'pointer'; return h; };
    const light = e => {   // drawn again only when it changes
      over = e && {clientX: e.clientX, clientY: e.clientY};
      const h = rAim(), was = R.hover; if (h ? was && was.o === h.o && was.kind === h.kind && was.which === h.which : !was) return;
      R.hover = h; rDrawTimeline();
    };
    c.addEventListener('pointermove', e => { if (e.pointerType === 'mouse') light(e.buttons ? null : e); });   // (a finger has no pointer to show)
    c.addEventListener('pointerup', e => { if (e.pointerType === 'mouse') light(e); });
    c.addEventListener('pointerleave', () => light(null));
    c.onmousedown = e => {
      if (!R.info) return;
      downX = e.clientX;
      const g = at(e), a = aim(e), k = a && a.kind, o = a && a.o;
      light(null);
      if (k === 'mark') { const b = c.getBoundingClientRect(); flag = a.which; held = e.clientX - b.left - (R.marks[flag] + (flag === 'b' ? 1 : 0) - R.v0) / (R.v1 - R.v0) * b.width; rPause(); R.follow = false; $('#r_live').className = 'btn'; e.preventDefault(); return; }
      if (k === 'edge') { edge = a.which; rPause(); R.follow = false; e.preventDefault(); return; }
      if (k === 'gt') { const arm = GT.arm === 'link' && gtSame(o, GT.sel); gtSelect(o, true); if (arm) { GT.arm = 'link'; gtBar(); } return; }
      if ((k === 'dm' || k === 'sn') && GT.arm === 'link' && GT.sel && !rReadOnly()) { gtToggleLink(o); return; }
      drag = true;
      if (k === 'cut') return rSeekCut(o);
      if (k === 'dm' || k === 'sn') gtSelectTrack(o);
      rSeek(k === 'sn' ? Math.max(o.gbeg, Math.min(o.gend, Math.round(g))) : k === 'dm' ? rLead(o) : k === 'near' ? rLeadOf(o) : g);   // (a few frames before the start of an object)
    };
    window.addEventListener('mousemove', e => {
      if (!edge && downX != null && Math.abs(e.clientX - downX) < 3) return;
      downX = null;
      if (flag) {   // the frame under the mark is shown, as for the end of a label (the last frame of the passage is the one before its line)
        if (!R.info || !R.marks || R.marks[flag] == null) { flag = null; return; }   // (the night was numbered again meanwhile)
        markDrag(flag, Math.round(at({clientX: e.clientX - held})) - (flag === 'b' ? 1 : 0)); R.g = R.marks[flag]; rDrawTimeline(); if (!R.loading) rFetch(R.g);
        return;
      }
      if (edge && GT.sel) {
        const s = GT.sel, g = Math.max(0, Math.min(rTotal() - 1, Math.round(at(e))));
        if (edge === 'beg') s.gbeg = Math.min(g, s.gend); else s.gend = Math.max(g, s.gbeg);
        R.g = edge === 'beg' ? s.gbeg : s.gend; rDrawTimeline(); if (!R.loading) rFetch(R.g);
        return;
      }
      if (drag) { R.g = Math.max(0, Math.min(rTotal() - 1, Math.round(at(e)))); rDrawTimeline(); if (!R.loading) rFetch(R.g); }
    });
    window.addEventListener('mouseup', () => {
      downX = null;
      if (flag) { const g = R.marks && R.marks[flag]; flag = null; if (R.info && g != null) { R.g = g; rFetch(g); } return; }
      if (edge) {   // (always let go: with no label selected any more, the next move of the mouse would change another one)
        edge = null;
        if (GT.sel) { const near = GT.sel.gbeg; rFetch(R.g); gtSave({...GT.sel}, near); }
        return;
      }
      if (drag) { drag = false; rFetch(R.g); }
    });
    c.addEventListener('wheel', e => {
      if (!R.info || !rWheelOn()) return;   // wheel zoom off: the page scrolls as usual
      e.preventDefault();
      rZoom(at(e), e.deltaY > 0 ? 1.4 : 1 / 1.4);
    }, {passive: false});
    c.ondblclick = rZoomAll;
    c.onmousemove = e => {
      if (!R.info) return;
      const g = Math.round(at(e)), hl = R.hover && R.hover.kind === 'cut' ? R.hover.o : null;
      c.title = `frame ${g}` + (rGone(g) ? ' · not kept' : '') +
        (hl ? ` · before frame ${hl[0]}: ` + (hl[1] >= 0.05 ? `nothing recorded for ${rSpan(hl[1])}` : 'no time missing') + (hl[2] ? ', the recording was started again' : '') + ' (click: this frame, the first after it)' : '');
    };
    window.addEventListener('resize', rDrawTimeline);
    // the strip of the whole night, under a timeline that is zoomed: its frame is dragged (mouse or finger) to move
    // the part shown; a press outside the frame first brings the part shown there. The playhead does not move.
    const m = $('#r_map'); let pan = null;
    // (s: how many frames are shown, the same during a whole drag: a night that grows meanwhile does not change the zoom)
    const panTo = (v0, s) => { const total = Math.max(1, rTotal()); s = Math.min(total, s); R.v0 = Math.max(0, Math.min(total - s, v0)); R.v1 = R.v0 + s; rDrawTimeline(); };
    m.addEventListener('pointerdown', e => {
      if (!R.info || pan || (e.pointerType === 'mouse' && e.button !== 0)) return;   // (one finger at a time)
      const r = m.getBoundingClientRect(), total = Math.max(1, rTotal()), px = e.clientX - r.left, [x0, ww] = mapWin(r.width, total), s = R.v1 - R.v0;
      panTo(px < x0 || px > x0 + ww ? px / r.width * total - s / 2 : R.v0, s);   // (outside the frame: there first; always inside the night)
      pan = {id: e.pointerId, x: e.clientX, v0: R.v0, s, k: total / r.width}; m.classList.add('on'); e.preventDefault();
      if (e.pointerType === 'touch') e.stopPropagation();   // (no bubble of explanation after a long press: this is a drag)
      try { m.setPointerCapture(e.pointerId); } catch (_) { /* (the pointer is gone already) */ }
    });
    const panEnd = e => { if (!pan || e.pointerId !== pan.id) return; pan = null; m.classList.remove('on'); };
    m.addEventListener('pointermove', e => {
      if (!pan || e.pointerId !== pan.id) return;
      if (e.pointerType === 'mouse' && !(e.buttons & 1)) return panEnd(e);   // (the button was let go where no event told it)
      panTo(pan.v0 + (e.clientX - pan.x) * pan.k, pan.s);
    });
    ['pointerup', 'pointercancel', 'lostpointercapture'].forEach(ev => m.addEventListener(ev, panEnd));
  })();
  $('#r_wheel').onclick = () => { store('r_wheel', rWheelOn() ? '0' : '1'); rWheelShow(); rDrawTimeline(); };
  rWheelShow();
  document.addEventListener('pointerdown', e => keyAt(e.target.closest('#r_list tr[data-i]') ? 'list' : e.target.closest('#tl_bar') ? 'tl' : ''), true);
  // (the keyboard: Tab into the Timeline block gives it the keys, Tab out of it takes them back)
  document.addEventListener('focusin', e => { const t = e.target.closest ? e.target : null; if (t && !(t.closest('#r_list') && KEY_AT === 'list')) keyAt(t.closest('#tl_bar') ? 'tl' : ''); });
  document.addEventListener('keydown', e => {
    // a field, a list or a slider keeps its keys; a box just ticked (auto-advance, Auto levels) keeps Space and Enter only
    const ae = document.activeElement, box = ae.tagName === 'INPUT' && ae.type === 'checkbox' && e.key !== ' ' && e.key !== 'Enter';
    if (!$('#tab-replay').classList.contains('active') || (/INPUT|SELECT|TEXTAREA/.test(ae.tagName) && !box)) return;
    // (a timeline that is not shown, folded or in a camera preview, takes no key; nor does a list with no row selected)
    const tlOn = KEY_AT === 'tl' && !$('#tl_bar').matches('.folded, .notl'), listOn = KEY_AT === 'list' && !!document.querySelector('#r_list tr.selrow');
    const arrow = (dir, f) => e.shiftKey || tlOn ? () => rZoomKey(f) : listOn ? () => rListMove(dir) : null;
    const k = {ArrowLeft: () => rStepTo(R.g - rStep(e.shiftKey)), ArrowRight: () => rStepTo(R.g + rStep(e.shiftKey)),
      // with Shift, or in the Timeline block: zoom of the timeline; after a click on a row of the list: the row above /
      // below; elsewhere the key is not taken (the page scrolls)
      ArrowUp: arrow(-1, 1 / 1.4), ArrowDown: arrow(1, 1.4),
      ' ': () => $('#r_play').click(), n: () => rJumpMeteor(1), p: () => rJumpMeteor(-1), l: () => R.info && (R.info.live ? $('#r_live').click() : rSeek(rTotal() - 1)),   // no running night: the last frame
   
      h: () => ovHide(!OV.hide), k: () => GT.sel && gtArm('link'), a: gtAdd, '[': () => gtSetFrame('beg'), ']': () => gtSetFrame('end'), s: () => GT.sel && gtArm('start'), e: () => GT.sel && gtArm('end'),
      // q = Esc: in full screen the browser keeps Esc to leave the full screen, q works everywhere
      Escape: () => rUnselect(), q: () => rUnselect(), d: () => rZoomAll(), i: () => markSet('a'), o: () => markSet('b'), b: () => R.info && rTotal() && rSeek(0),   // b = begin: the first frame
      u: () => gtReviewNext(1), U: () => gtReviewNext(-1), '?': () => keysHelp(),
      Delete: gtDelete, Backspace: gtDelete}[e.key] || (() => {
        const cl = GT.data && GT.data.classes[+e.key - 1];   // 1-6: class of the selected label, or verdict on the selected detection
        return cl && (GT.sel ? () => gtSave({...GT.sel, class: cl}) : GT.trk ? () => gtLabelTrack(cl) : null);
      })();
    if ((e.metaKey || e.ctrlKey) && !e.altKey && ['z', 'y'].includes(e.key.toLowerCase())) {   // Ctrl / Cmd + Z: undo; + Shift (or Ctrl+Y): redo
      e.preventDefault(); if (!e.repeat) { const redo = e.shiftKey || e.key.toLowerCase() === 'y'; const b = redo ? '#gt_redo' : '#gt_undo'; if (keyFlash(b, true)) keyFlash(b); gtStep(redo); } return;
    }
    if (e.metaKey || e.ctrlKey || e.altKey) return;
    if (k) { e.preventDefault(); const sel = KEY_BTN[e.key] || (/^[1-9]$/.test(e.key) ? `#gt_edit .gtclasses .gtcls:nth-child(${e.key})` : ''), was = keyFlash(sel, true);
      k(); if (was) keyFlash(sel); }
  });
  let gtAsked = 0;   // when the labels of a recorded night were last asked: the whole list comes each time, not at a fast refresh
  every(() => {   // running night: the timeline grows, new detections appear
    if ($('#tab-replay').classList.contains('active') && R.info && R.info.live) {
      // one request at a time: a slow answer must not pile up requests and take all the browser connections
      // (6 per host), which would leave none for the frames (Play stuck)
      if (!R.infoBusy) { R.infoBusy = true; rLoadInfo(false).finally(() => { R.infoBusy = false; }); }
    }
    // labels made from another screen (a published one does not change): every 2 s at most, the machine reads the whole
    // file again for each answer and no image leaves it meanwhile
    else if ($('#tab-replay').classList.contains('active') && R.info && (GT.data || GT.lost) && !rFixedRO() && performance.now() - gtAsked > 1900) { gtAsked = performance.now(); gtLoad(); }
  });
  (async function rLiveLoop() {   // following the running night or a camera preview: the newest frame every "refresh"
    let due = 0;   // when the next frame is asked: a fixed pace, whether the one before has come or not (a timer that wakes late is caught up)
    const flying = new Set();   // the images on their way: LIVE_PIPE at most, the next one waits for one of them
    const fire = p => { p = Promise.resolve(p).catch(() => {}); flying.add(p); p.then(() => flying.delete(p)); };
    for (;;) {
      const period = rPeriod(), tab = $('#tab-replay').classList.contains('active');
      const night = tab && R.info && R.info.live && R.follow && !R.playing;
      const pv = tab && !night && R.src && R.src.kind === 'preview' && ST && ST.preview && ST.preview.running;
      let asked = false;
      if (night) { if (!R.loading) { fire(rLive()); asked = true; } }
      else if (pv) { fire(up.fetchPreview()); asked = true; }
      if (flying.size >= LIVE_PIPE) await Promise.race(flying);   // the images come slower than asked: the pace is theirs
      if (!R.playing) rRate(!!(night || pv), asked, period);   // (a playback counts its own images: overlays.js)
      const now = performance.now();
      // late (the images come slower than asked): the next one at once, nothing to catch up; nothing live: looked at again soon
      due = Math.max(due + (night || pv ? period : Math.min(period, 250)), now);
      await sleep(Math.max(1, due - now));
    }
  })();
}
